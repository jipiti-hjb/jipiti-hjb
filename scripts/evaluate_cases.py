"""Evaluate assessed cases against labels.csv ground truth."""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
from typing import Any

import httpx

from jipiti.models import GRADE_ORDER as GRADE_ORDER_ENUM

GRADE_ORDER = tuple(grade.value for grade in GRADE_ORDER_ENUM)


def load_ground_truth(labels_path: Path | str) -> dict[str, dict[str, Any]]:
    """Load ground truth annotations from labels.csv."""
    path = Path(labels_path)
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=";")
        return {
            row["pseudonym"].strip(): {
                "grade": row["grade"].strip(),
                "dindo_clavien": int(row["dindo_clavien"]),
                "dindo_clavien_raw": row.get("dindo_clavien_raw", ""),
                "sex": row.get("_sex", ""),
                "age": row.get("_age_at_op", ""),
            }
            for row in reader
        }


def evaluate(
    api_url: str,
    case_ids: list[str],
    ground_truth: dict[str, dict[str, Any]],
    timeout: float = 30.0,
    *,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Query assessments from API and compare against ground truth."""
    requested = list(case_ids)
    targets = [cid for cid in requested if cid in ground_truth]
    total = len(targets)
    correct = 0
    by_grade: dict[str, dict[str, int]] = {g: {"total": 0, "correct": 0} for g in GRADE_ORDER}
    traffic_light_counts: dict[str, int] = {"Green": 0, "Yellow": 0, "Red": 0, "Unknown": 0}
    mismatches: list[dict[str, Any]] = []

    owns_client = client is None
    if client is None:
        client = httpx.Client(base_url=api_url.rstrip("/"), timeout=timeout)

    try:
        for cid in targets:
            gt_grade = ground_truth[cid]["grade"]
            resp = client.get(f"/api/v1/cases/{cid}")
            if resp.status_code != 200:
                mismatches.append(
                    {
                        "case_id": cid,
                        "expected": gt_grade,
                        "predicted": None,
                        "traffic_light": "Unknown",
                        "error": f"HTTP {resp.status_code}",
                    }
                )
                continue

            data = resp.json()
            pred_grade = data.get("grade")
            raw_traffic_light = data.get("traffic_light")
            traffic_light = (
                raw_traffic_light if raw_traffic_light in ("Green", "Yellow", "Red") else "Unknown"
            )
            traffic_light_counts[traffic_light] += 1

            is_match = pred_grade == gt_grade
            if is_match:
                correct += 1
                by_grade[gt_grade]["correct"] += 1
            else:
                mismatches.append(
                    {
                        "case_id": cid,
                        "expected": gt_grade,
                        "predicted": pred_grade,
                        "traffic_light": traffic_light,
                    }
                )

            by_grade[gt_grade]["total"] += 1
    finally:
        if owns_client:
            client.close()

    accuracy = (correct / total * 100) if total > 0 else 0.0

    return {
        "total_cases": total,
        "correct": correct,
        "accuracy_percent": round(accuracy, 2),
        "per_grade": {
            g: {
                "total": by_grade[g]["total"],
                "correct": by_grade[g]["correct"],
                "accuracy_percent": round(by_grade[g]["correct"] / by_grade[g]["total"] * 100, 2)
                if by_grade[g]["total"] > 0
                else 0.0,
            }
            for g in GRADE_ORDER
            if by_grade[g]["total"] > 0
        },
        "unlabeled_cases": len(requested) - total,
        "traffic_light_distribution": traffic_light_counts,
        "mismatches": mismatches,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate ingested cases against ground truth.")
    parser.add_argument("--api-url", default=os.getenv("JIPITI_API_URL", "http://localhost:8060"))
    parser.add_argument("--labels", type=Path, default=Path("data/labels.csv"))
    parser.add_argument("--manifest", type=Path, default=Path("data/split_manifest.json"))
    parser.add_argument(
        "--split",
        choices=["DEV", "CALIBRATION", "BLIND", "ALL"],
        default="BLIND",
    )
    parser.add_argument("--output", type=Path, default=Path("reports/eval_report.json"))
    args = parser.parse_args()

    labels = load_ground_truth(args.labels)
    with args.manifest.open("r", encoding="utf-8") as f:
        manifest = json.load(f)

    if args.split == "ALL":
        target_ids = sorted(manifest["cases"].keys())
    else:
        target_ids = [
            cid for cid, info in sorted(manifest["cases"].items()) if info.get("split") == args.split
        ]

    print(f"=== Evaluating {len(target_ids)} {args.split} cases against {args.api_url} ===")
    summary = evaluate(args.api_url, target_ids, labels)

    print(
        f"\nOverall Accuracy: {summary['correct']}/{summary['total_cases']} ({summary['accuracy_percent']}%)"
    )
    print("\nPer-Grade Breakdown:")
    for grade, stats in summary["per_grade"].items():
        print(
            f"  Grade {grade:4s}: {stats['correct']:2d}/{stats['total']:2d} ({stats['accuracy_percent']:5.1f}%)"
        )

    print("\nTraffic-light Distribution:")
    for color, count in summary["traffic_light_distribution"].items():
        print(f"  {color:8s}: {count}")

    if summary["mismatches"]:
        print(f"\nMismatches ({len(summary['mismatches'])} cases):")
        for m in summary["mismatches"][:15]:
            print(
                f"  {m['case_id']}: expected={m['expected']}, predicted={m['predicted']} "
                f"(traffic_light={m.get('traffic_light')})"
            )
        if len(summary["mismatches"]) > 15:
            print(f"  ... and {len(summary['mismatches']) - 15} more.")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
    print(f"\nDetailed report written to: {args.output}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
