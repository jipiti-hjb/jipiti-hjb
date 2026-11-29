"""Serve Laya behind the `/v1/systemone` contract.

The backend speaks to decision models over HTTP, never through a vendor SDK, so this shim is the
only Laya-specific code in the repository: `/v1/systemone` in, `laya.Router.predict` out.

    pip install "laya[serve]"
    python scripts/serve_laya.py            # http://127.0.0.1:8100/v1/systemone

The checkpoint is forced to `multilingual`: Laya's router chooses by script, so Czech (Latin)
would otherwise be sent to the English ModernBERT, which scores 0.306 against 0.451 for the
multilingual checkpoint on non-English intent classification and stays confident while wrong.
"""

from __future__ import annotations

import argparse
import importlib
import os
from collections.abc import Callable
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

DEFAULT_CHECKPOINT = "multilingual"
DEFAULT_MAX_LEN = 8192
Predictor = Callable[[Any, dict[str, Any]], dict[str, Any]]


class Question(BaseModel):
    type: Literal["choice", "score", "noul"]
    instructions: str = Field(min_length=1)
    criteria: dict[str, str] | list[str] | None = None


class DecisionRequest(BaseModel):
    model: str | None = None
    state: str | dict[str, Any] | list[Any]
    questions: dict[str, Question] = Field(min_length=1)


def _laya_predictor(checkpoint: str, max_len: int) -> Predictor:
    """Build the Laya predictor lazily, so importing this module never needs the dependency."""
    router: Any = None

    def predict(state: Any, questions: dict[str, Any]) -> dict[str, Any]:
        nonlocal router
        if router is None:
            try:
                module = importlib.import_module("laya")
            except ModuleNotFoundError as error:
                raise RuntimeError("Chybí závislost rozhodovacího modelu: pip install laya") from error
            router = module.Router(preload=True)
        return router.predict(state, questions, model=checkpoint, max_len=max_len)

    return predict


def create_app(
    *,
    predict: Predictor | None = None,
    checkpoint: str = DEFAULT_CHECKPOINT,
    max_len: int = DEFAULT_MAX_LEN,
) -> FastAPI:
    predictor = predict or _laya_predictor(checkpoint, max_len)
    application = FastAPI(
        title="Laya /v1/systemone shim",
        version="0.1.0",
        description="Typed decisions with calibrated probabilities; no generated text.",
    )

    @application.post("/v1/systemone")
    def systemone(request: DecisionRequest) -> dict[str, Any]:
        questions = {
            name: question.model_dump(exclude_none=True) for name, question in request.questions.items()
        }
        try:
            result = predictor(request.state, questions)
        except Exception as error:
            # Never leak provider text or a traceback into an API response.
            raise HTTPException(status_code=502, detail="Decision model failed.") from error
        answers = result.get("answers") if isinstance(result, dict) else None
        if not isinstance(answers, dict):
            raise HTTPException(status_code=502, detail="Decision model returned no answers.")
        return {
            "model": request.model or checkpoint,
            "answers": answers,
            "routing": result.get("routing", {}),
        }

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "checkpoint": checkpoint}

    return application


def main() -> int:
    import uvicorn

    parser = argparse.ArgumentParser(description="Serve Laya behind /v1/systemone.")
    parser.add_argument("--host", default=os.getenv("JIPITI_DECISION_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("JIPITI_DECISION_PORT", "8100")))
    parser.add_argument("--checkpoint", default=os.getenv("JIPITI_LAYA_CHECKPOINT", DEFAULT_CHECKPOINT))
    parser.add_argument("--max-len", type=int, default=int(os.getenv("JIPITI_LAYA_MAX_LEN", DEFAULT_MAX_LEN)))
    args = parser.parse_args()
    uvicorn.run(
        create_app(checkpoint=args.checkpoint, max_len=args.max_len),
        host=args.host,
        port=args.port,
        log_level="warning",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
