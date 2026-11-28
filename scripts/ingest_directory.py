"""Idempotent XML ingestion after Docker/API startup; never sends text to third parties."""

from __future__ import annotations

import argparse
import json
import os
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

import httpx


@dataclass
class IngestSummary:
    ingested: int = 0
    skipped: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)


def request_with_retry(
    client: httpx.Client,
    method: str,
    path: str,
    *,
    content: bytes | None = None,
    retries: int = 3,
    retry_delay: float = 2.0,
    case_id: str | None = None,
) -> httpx.Response:
    last_error = None
    headers = (
        {"Content-Type": "application/xml", "X-Case-ID": case_id}
        if content and case_id
        else {"Content-Type": "application/xml"}
        if content
        else None
    )
    for attempt in range(max(1, retries)):
        try:
            response = client.request(method, path, content=content, headers=headers)
            if method == "GET" and response.status_code == 404:
                return response
            response.raise_for_status()
            return response
        except (httpx.RequestError, httpx.HTTPStatusError) as error:
            last_error = error
            if attempt + 1 < retries:
                time.sleep(retry_delay)
    raise RuntimeError(f"API unavailable or rejected request: {last_error}")


def ingest_directory(
    directory: Path | str,
    *,
    client: httpx.Client,
    force: bool = False,
    retries: int = 3,
    retry_delay: float = 2.0,
) -> IngestSummary:
    root = Path(directory)
    if not root.is_dir():
        raise ValueError(f"XML input directory does not exist: {root}")
    summary = IngestSummary()
    for path in sorted(root.glob("*.xml")):
        case_id = path.name.split("_")[0] if "_" in path.name else path.stem
        try:
            if not force:
                exists = request_with_retry(
                    client, "GET", f"/api/v1/cases/{case_id}", retries=retries, retry_delay=retry_delay
                )
                if exists.status_code == 200:
                    summary.skipped += 1
                    print(f"SKIP {case_id}: already exists (clinician-owned work is preserved)")
                    continue
            payload = path.read_bytes()
            response = request_with_retry(
                client,
                "POST",
                "/api/v1/cases/assess",
                content=payload,
                retries=retries,
                retry_delay=retry_delay,
                case_id=case_id,
            )
            returned = response.json()
            if returned.get("case_id") != case_id:
                raise RuntimeError("API case identity does not match the source filename")
            if returned.get("status") != "preliminary":
                raise RuntimeError(f"Unexpected assessment status: {returned.get('status')}")
            summary.ingested += 1
            print(f"OK {case_id}: preliminary Quality Assessment stored")
        except (httpx.HTTPError, RuntimeError, ValueError, OSError) as error:
            summary.failed += 1
            summary.errors.append(f"{case_id}: {error}")
            print(f"ERROR {case_id}: {error}")
    return summary


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest every *.xml in a mounted case directory.")
    parser.add_argument(
        "directory", type=Path, nargs="?", default=Path(os.getenv("JIPITI_CASES_DIR", "/data/cases"))
    )
    parser.add_argument(
        "--force", action="store_true", help="Explicitly recompute an AI draft; never do this accidentally."
    )
    parser.add_argument("--retries", type=int, default=int(os.getenv("JIPITI_INGEST_RETRIES", "8")))
    args = parser.parse_args(argv)
    url = os.getenv("JIPITI_API_URL", "http://localhost:8050").rstrip("/")
    timeout = float(os.getenv("JIPITI_INGEST_TIMEOUT_SECONDS", "300"))
    with httpx.Client(base_url=url, timeout=timeout) as client:
        summary = ingest_directory(args.directory, client=client, force=args.force, retries=args.retries)
    print(json.dumps(asdict(summary), ensure_ascii=False))
    return 1 if summary.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
