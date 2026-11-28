"""Unit tests for jipiti.similarity."""

import math
import os
import unittest
from unittest.mock import MagicMock

from jipiti.similarity import (
    cosine_similarity,
    SimilarityMatch,
    SimilarityIndex,
    LocalE5Embedder,
    HnswSimilarityIndex,
)


class TestCosineSimilarity(unittest.TestCase):
    def test_identical_and_orthogonal_vectors(self):
        v1 = [1.0, 0.0, 0.0]
        v2 = [1.0, 0.0, 0.0]
        v3 = [0.0, 1.0, 0.0]
        v4 = [-1.0, 0.0, 0.0]

        self.assertAlmostEqual(cosine_similarity(v1, v2), 1.0)
        self.assertAlmostEqual(cosine_similarity(v1, v3), 0.0)
        self.assertAlmostEqual(cosine_similarity(v1, v4), -1.0)

    def test_dimension_mismatch(self):
        v1 = [1.0, 2.0]
        v2 = [1.0, 2.0, 3.0]
        with self.assertRaises(ValueError) as ctx:
            cosine_similarity(v1, v2)
        self.assertIn("dimension", str(ctx.exception).lower())

    def test_zero_vector_rejected(self):
        v1 = [0.0, 0.0, 0.0]
        v2 = [1.0, 2.0, 3.0]
        with self.assertRaises(ValueError) as ctx:
            cosine_similarity(v1, v2)
        self.assertIn("zero", str(ctx.exception).lower())

    def test_nan_or_inf_rejected(self):
        v1 = [float("nan"), 1.0]
        v2 = [1.0, 1.0]
        with self.assertRaises(ValueError) as ctx:
            cosine_similarity(v1, v2)
        self.assertIn("finite", str(ctx.exception).lower())

        v3 = [float("inf"), 1.0]
        with self.assertRaises(ValueError) as ctx:
            cosine_similarity(v3, v2)
        self.assertIn("finite", str(ctx.exception).lower())


class TestSimilarityIndex(unittest.TestCase):
    def test_exact_index_search(self):
        index = SimilarityIndex(dim=3)
        index.add("doc-a", [1.0, 0.0, 0.0], metadata={"name": "A"})
        index.add("doc-b", [0.0, 1.0, 0.0], metadata={"name": "B"})
        index.add("doc-c", [0.7071, 0.7071, 0.0], metadata={"name": "C"})

        # Query close to doc-a
        results = index.search([0.9, 0.1, 0.0], top_k=2)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].item_id, "doc-a")
        self.assertEqual(results[1].item_id, "doc-c")
        self.assertGreater(results[0].score, results[1].score)
        self.assertEqual(results[0].metadata["name"], "A")

    def test_dimension_validation_on_add(self):
        index = SimilarityIndex(dim=3)
        with self.assertRaises(ValueError):
            index.add("invalid", [1.0, 2.0])

    def test_upsert_existing_item(self):
        index = SimilarityIndex(dim=2)
        index.add("doc-1", [1.0, 0.0])
        self.assertEqual(len(index), 1)

        # Update vector for doc-1
        index.add("doc-1", [0.0, 1.0])
        self.assertEqual(len(index), 1)

        results = index.search([0.0, 1.0], top_k=1)
        self.assertEqual(results[0].item_id, "doc-1")
        self.assertAlmostEqual(results[0].score, 1.0)


class TestLocalE5Embedder(unittest.TestCase):
    def test_offline_environment_flags_set(self):
        # Should set HF_HUB_OFFLINE and TRANSFORMERS_OFFLINE
        LocalE5Embedder(local_files_only=True)
        self.assertEqual(os.environ.get("HF_HUB_OFFLINE"), "1")
        self.assertEqual(os.environ.get("TRANSFORMERS_OFFLINE"), "1")

    def test_lazy_fastembed_import_error(self):
        # When fastembed is not installed, calling embed without injected model raises ImportError
        embedder = LocalE5Embedder()
        with self.assertRaises(ImportError) as ctx:
            embedder.embed_texts(["test text"])
        self.assertIn("fastembed", str(ctx.exception).lower())

    def test_prefixes_and_dim_check_with_mock_model(self):
        mock_model = MagicMock()
        mock_model.embed.return_value = [[0.1] * 384]

        embedder = LocalE5Embedder(model=mock_model, dim=384)

        # Passage prefix test
        vec = embedder.embed_passage("clinical text")
        self.assertEqual(len(vec), 384)
        mock_model.embed.assert_called_with(["passage: clinical text"])

        # Query prefix test
        embedder.embed_query("fistula complication")
        mock_model.embed.assert_called_with(["query: fistula complication"])

        # Already prefixed
        embedder.embed_texts(["passage: already prefixed"])
        mock_model.embed.assert_called_with(["passage: already prefixed"])

    def test_invalid_dimension_raises(self):
        mock_model = MagicMock()
        # Returns 128 dim when 384 expected
        mock_model.embed.return_value = [[0.1] * 128]

        embedder = LocalE5Embedder(model=mock_model, dim=384)
        with self.assertRaises(ValueError) as ctx:
            embedder.embed_texts(["some text"])
        self.assertIn("384", str(ctx.exception))


class TestHnswSimilarityIndex(unittest.TestCase):
    def test_lazy_import_error_when_hnswlib_missing(self):
        # When hnswlib is not installed, init raises ImportError
        with self.assertRaises(ImportError) as ctx:
            HnswSimilarityIndex(dim=384)
        self.assertIn("hnswlib", str(ctx.exception).lower())

    def test_mocked_hnswlib_workflow(self):
        mock_hnswlib = MagicMock()
        mock_index = MagicMock()
        mock_hnswlib.Index.return_value = mock_index
        mock_index.knn_query.return_value = ([[0]], [[0.05]])  # labels, distances

        hnsw = HnswSimilarityIndex(dim=3, hnswlib_module=mock_hnswlib, m=16, ef_construction=200)
        mock_hnswlib.Index.assert_called_with(space="cosine", dim=3)
        mock_index.init_index.assert_called_with(max_elements=1000, ef_construction=200, M=16)

        hnsw.add("doc-1", [1.0, 0.0, 0.0], metadata={"key": "val"})
        mock_index.add_items.assert_called()

        res = hnsw.search([1.0, 0.0, 0.0], top_k=1)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0].item_id, "doc-1")
        # For cosine distance 0.05, score is 1.0 - 0.05 = 0.95
        self.assertAlmostEqual(res[0].score, 0.95)


if __name__ == "__main__":
    unittest.main()
