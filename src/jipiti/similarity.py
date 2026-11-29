"""Vector similarity and local zero-egress embedding adapter.

Provides:
- Pure-Python exact `cosine_similarity` with finite value and dimension checks.
- In-memory `SimilarityIndex` working over arbitrary injected vectors.
- Optional `HnswSimilarityIndex` adapter for rebuildable fast nearest-neighbor search (M=16, efConstruction=200).
- `LocalE5Embedder` for offline execution with intfloat/multilingual-e5-small (lazy fastembed import).
"""

from __future__ import annotations

import math
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

DEFAULT_EMBED_MODEL = "intfloat/multilingual-e5-small"
DEFAULT_EMBED_DIM = 384


def cosine_similarity(v1: Sequence[float], v2: Sequence[float]) -> float:
    """Calculate cosine similarity between two vectors in pure Python.

    Validates:
    - Both vectors have finite values (no NaN or Inf).
    - Dimensions match.
    - Neither vector is zero-magnitude.
    Clamps return value to [-1.0, 1.0].
    """
    if len(v1) != len(v2):
        raise ValueError(f"Vector dimension mismatch: {len(v1)} != {len(v2)}")

    dot = 0.0
    norm1_sq = 0.0
    norm2_sq = 0.0

    for a, b in zip(v1, v2, strict=False):
        fa = float(a)
        fb = float(b)
        if not math.isfinite(fa) or not math.isfinite(fb):
            raise ValueError("Vector contains non-finite values (NaN or Inf)")
        dot += fa * fb
        norm1_sq += fa * fa
        norm2_sq += fb * fb

    if norm1_sq <= 0.0 or norm2_sq <= 0.0:
        raise ValueError("Cannot calculate cosine similarity with zero-norm vector")

    sim = dot / (math.sqrt(norm1_sq) * math.sqrt(norm2_sq))
    return max(-1.0, min(1.0, sim))


@dataclass
class SimilarityMatch:
    """A scored result from a similarity index lookup."""

    item_id: str
    score: float
    metadata: dict[str, Any] = field(default_factory=dict)


class SimilarityIndex:
    """Pure-Python exact in-memory cosine similarity index for arbitrary injected vectors.

    FHIR remains canonical; this index is a derived in-memory projection.
    """

    def __init__(self, dim: int = DEFAULT_EMBED_DIM) -> None:
        self.dim = dim
        self._items: dict[str, tuple[list[float], dict[str, Any]]] = {}

    def __len__(self) -> int:
        return len(self._items)

    def add(
        self,
        item_id: str,
        vector: Sequence[float],
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Add or update an item vector with optional metadata."""
        if len(vector) != self.dim:
            raise ValueError(f"Expected {self.dim}-dim vector, got {len(vector)}")
        vec = [float(x) for x in vector]
        for val in vec:
            if not math.isfinite(val):
                raise ValueError("Vector contains non-finite values (NaN or Inf)")
        self._items[item_id] = (vec, metadata or {})

    def search(
        self,
        query_vector: Sequence[float],
        top_k: int = 5,
    ) -> list[SimilarityMatch]:
        """Search top_k nearest items by cosine similarity."""
        if len(query_vector) != self.dim:
            raise ValueError(f"Expected {self.dim}-dim query vector, got {len(query_vector)}")

        q_vec = [float(x) for x in query_vector]
        matches: list[SimilarityMatch] = []
        for item_id, (vec, meta) in self._items.items():
            try:
                score = cosine_similarity(q_vec, vec)
                matches.append(SimilarityMatch(item_id=item_id, score=score, metadata=meta))
            except ValueError:
                continue

        matches.sort(key=lambda m: m.score, reverse=True)
        return matches[:top_k]


class LocalE5Embedder:
    """Strict offline adapter for local E5 embedding models with lazy fastembed import."""

    def __init__(
        self,
        model_name: str = DEFAULT_EMBED_MODEL,
        cache_dir: str | Path | None = None,
        *,
        local_files_only: bool = True,
        dim: int = DEFAULT_EMBED_DIM,
        model: Any | None = None,
    ) -> None:
        self.model_name = model_name
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.local_files_only = local_files_only
        self.dim = dim
        self._model = model

        if self.local_files_only:
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

    def _get_model(self) -> Any:
        if self._model is not None:
            return self._model
        try:
            from fastembed import TextEmbedding  # type: ignore[import-not-found,import-untyped]
            from fastembed.common.model_description import ModelSource, PoolingType  # type: ignore[import-not-found,import-untyped]
        except ImportError as exc:
            raise ImportError(
                "fastembed is required for LocalE5Embedder inference. "
                "Install fastembed or inject an initialized model."
            ) from exc

        # Register custom model if needed
        supported = {m["model"] for m in TextEmbedding.list_supported_models()}
        if self.model_name not in supported and self.model_name == DEFAULT_EMBED_MODEL:
            TextEmbedding.add_custom_model(
                model=DEFAULT_EMBED_MODEL,
                pooling=PoolingType.MEAN,
                normalization=True,
                sources=ModelSource(hf=DEFAULT_EMBED_MODEL),
                dim=self.dim,
                model_file="onnx/model.onnx",
            )

        self._model = TextEmbedding(
            model_name=self.model_name,
            cache_dir=str(self.cache_dir) if self.cache_dir else None,
            local_files_only=self.local_files_only,
        )
        return self._model

    def embed_texts(
        self,
        texts: Sequence[str],
        *,
        prefix: str = "passage: ",
    ) -> list[list[float]]:
        """Embed a list of text strings into float vectors, validating dimension."""
        if not texts:
            return []
        prefixed = [f"{prefix}{t}" if prefix and not t.startswith(prefix) else t for t in texts]
        model = self._get_model()
        vectors: list[list[float]] = []
        for raw_vec in model.embed(prefixed):
            vec = [float(x) for x in raw_vec]
            if len(vec) != self.dim:
                raise ValueError(f"Expected {self.dim}-dim output, got {len(vec)}")
            vectors.append(vec)
        return vectors

    def embed_passage(self, text: str) -> list[float]:
        """Embed a single passage using E5 passage prefix."""
        return self.embed_texts([text], prefix="passage: ")[0]

    def embed_query(self, text: str) -> list[float]:
        """Embed a search query using E5 query prefix."""
        return self.embed_texts([text], prefix="query: ")[0]


class HnswSimilarityIndex:
    """Derived rebuildable nearest-neighbor index backed by hnswlib.

    Lazy-imports hnswlib. Uses M=16, efConstruction=200 by default.
    No persistence required; index can be rebuilt from canonical FHIR resources.
    """

    def __init__(
        self,
        dim: int = DEFAULT_EMBED_DIM,
        space: Literal["cosine", "l2", "ip"] = "cosine",
        m: int = 16,
        ef_construction: int = 200,
        max_elements: int = 1000,
        hnswlib_module: Any | None = None,
    ) -> None:
        self.dim = dim
        self.space = space
        self.m = m
        self.ef_construction = ef_construction
        self.max_elements = max_elements

        if hnswlib_module is not None:
            self._hnswlib = hnswlib_module
        else:
            try:
                import hnswlib  # type: ignore[import-not-found,import-untyped]

                self._hnswlib = hnswlib
            except ImportError as exc:
                raise ImportError(
                    "hnswlib is required for HnswSimilarityIndex. "
                    "Install hnswlib or use pure-Python SimilarityIndex."
                ) from exc

        self._index = self._hnswlib.Index(space=self.space, dim=self.dim)
        self._index.init_index(
            max_elements=self.max_elements,
            ef_construction=self.ef_construction,
            M=self.m,
        )
        self._id_to_label: dict[str, int] = {}
        self._label_to_id: dict[int, str] = {}
        self._metadata: dict[str, dict[str, Any]] = {}
        self._next_label = 0

    def add(
        self,
        item_id: str,
        vector: Sequence[float],
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Add item vector and metadata to the HNSW index."""
        if len(vector) != self.dim:
            raise ValueError(f"Expected {self.dim}-dim vector, got {len(vector)}")

        vec = [float(x) for x in vector]
        if item_id in self._id_to_label:
            label = self._id_to_label[item_id]
        else:
            label = self._next_label
            self._next_label += 1
            self._id_to_label[item_id] = label
            self._label_to_id[label] = item_id

        self._metadata[item_id] = metadata or {}
        self._index.add_items([vec], [label])

    def search(
        self,
        query_vector: Sequence[float],
        top_k: int = 5,
    ) -> list[SimilarityMatch]:
        """Search nearest items using HNSW index."""
        if len(query_vector) != self.dim:
            raise ValueError(f"Expected {self.dim}-dim query vector, got {len(query_vector)}")

        q_vec = [float(x) for x in query_vector]
        labels, distances = self._index.knn_query([q_vec], k=min(top_k, len(self._id_to_label)))

        results: list[SimilarityMatch] = []
        for label, dist in zip(labels[0], distances[0], strict=False):
            item_id = self._label_to_id[int(label)]
            # Cosine distance in hnswlib is 1.0 - cosine_similarity
            score = 1.0 - float(dist)
            results.append(
                SimilarityMatch(
                    item_id=item_id,
                    score=score,
                    metadata=self._metadata.get(item_id, {}),
                )
            )
        return results
