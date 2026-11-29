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
) -> dict[str, Any]:
    """Query assessments from API and compare against ground truth."""
    correct = 0
    total = len(case_ids)
    by_grade: dict[str, dict[str, int]] = {g: {"total": 0, "correct": 0} for g in GRADE_ORDER}
    triage_counts: dict[str, int] = {"Green": 0, "Yellow": 0, "Red": 0, "Unknown": 0}
    mismatches: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []

    with httpx.Client(base_url=api_url.rstrip("/"), timeout=timeout) as client:
        for cid in case_ids:
            gt = ground_truth.get(cid)
            if not gt:
                continue
            gt_grade = gt["grade"]
            resp = client.get(f"/api/v1/cases/{cid}")
            if resp.status_code != 200:
                mismatches.append(
                    {
                        "case_id": cid,
                        "expected": gt_grade,
                        "predicted": None,
                        "error": f"HTTP {resp.status_code}",
                    }
                )
                continue

            data = resp.json()
            pred_grade = data.get("grade")
            triage_color = data.get("triage", {}).get("color", "Unknown")
            triage_counts[triage_color] = triage_counts.get(triage_color, 0) + 1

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
                        "triage": triage_color,
                    }
                )

            by_grade[gt_grade]["total"] += 1
            results.append(
                {
                    "case_id": cid,
                    "expected": gt_grade,
                    "predicted": pred_grade,
                    "match": is_match,
                    "triage": triage_color,
                }
            )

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
        "triage_distribution": triage_counts,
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

    print("\nTriage Distribution:")
    for color, count in summary["triage_distribution"].items():
        print(f"  {color:8s}: {count}")

    if summary["mismatches"]:
        print(f"\nMismatches ({len(summary['mismatches'])} cases):")
        for m in summary["mismatches"][:15]:
            print(
                f"  {m['case_id']}: expected={m['expected']}, predicted={m['predicted']} (triage={m.get('triage')})"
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
