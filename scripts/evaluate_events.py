"""Per-event Clavien-Dindo evaluation against adjudicated complication-event labels.

Case-level labels (`data/labels.csv`) cannot distinguish a mis-graded event from a missed one,
and the model's `event_id` / `finding_id` values are regenerated on every run. A labelled event
is therefore identified by the verbatim document quotes that establish it: they are resolved to
character offsets against the stored case text, and a predicted event matches a labelled one
when their evidence spans overlap in the same document.

Labels are one JSON object per case (`data/event_labels.jsonl`):

    {"pseudonym": "CASE-001", "events": [
        {"event": "leak", "grade": "IIIb",
         "evidence": [{"doc_id": "DOC-3", "quote": "revize v celkové anestezii"}]}
    ]}

An empty `events` list is an adjudicated "no complication" and is still counted; otherwise every
such case would be scored as if it had a missed event.
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from jipiti.extraction import align_span
from jipiti.models import GRADE_ORDER, CDGrade, grade_rank

Span = tuple[str, int, int]
"""`(doc_id, char_start, char_end)` in the stored case text."""

DANGEROUS_UNDER_CALL = grade_rank(CDGrade.IIIA)
"""Gold at or above this rank needs escalation; predicting below it is the safety-critical error."""


class LabelError(ValueError):
    """The label file does not match the case text it claims to cite."""


@dataclass(frozen=True)
class GoldEvent:
    name: str
    grade: CDGrade
    spans: tuple[Span, ...]


@dataclass(frozen=True)
class PredictedEvent:
    event_id: str
    grade: CDGrade | None
    candidates: tuple[CDGrade, ...]
    spans: tuple[Span, ...]


def load_event_truth(path: Path | str) -> dict[str, list[dict[str, Any]]]:
    """Read one JSONL record per adjudicated case. An empty event list is a real label."""
    truth: dict[str, list[dict[str, Any]]] = {}
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as error:
                raise LabelError(f"line {line_number}: invalid JSON: {error}") from error
            case_id = str(record.get("pseudonym") or "").strip()
            if not case_id:
                raise LabelError(f"line {line_number}: missing pseudonym")
            if case_id in truth:
                raise LabelError(f"line {line_number}: duplicate case {case_id}")
            truth[case_id] = record.get("events") or []
    return truth


def resolve_gold(
    case_id: str, events: list[dict[str, Any]], documents: list[dict[str, Any]]
) -> list[GoldEvent]:
    """Resolve labelled quotes to offsets. An unresolvable quote is a broken label, not a miss."""
    content = {str(doc["doc_id"]): doc.get("content") or "" for doc in documents}
    gold: list[GoldEvent] = []
    for index, event in enumerate(events, start=1):
        name = str(event.get("event") or f"gold-{index}").strip()
        try:
            grade = CDGrade(str(event["grade"]))
        except (KeyError, ValueError) as error:
            raise LabelError(f"{case_id} {name}: invalid grade {event.get('grade')!r}") from error
        spans: list[Span] = []
        for item in event.get("evidence") or []:
            doc_id = str(item.get("doc_id") or "")
            if doc_id not in content:
                raise LabelError(f"{case_id} {name}: unknown document id {doc_id!r}")
            quote = str(item.get("quote") or "")
            resolved = align_span(doc_id, content[doc_id], quote)
            if resolved.char_start is None or resolved.char_end is None:
                raise LabelError(f"{case_id} {name}: quote not found in {doc_id!r}: {quote[:80]!r}")
            spans.append((doc_id, resolved.char_start, resolved.char_end))
        if not spans:
            raise LabelError(f"{case_id} {name}: a labelled event needs at least one grounded quote")
        gold.append(GoldEvent(name=name, grade=grade, spans=tuple(spans)))
    return gold


def predicted_events(assessment: dict[str, Any]) -> list[PredictedEvent]:
    """Event evidence from the API payload, keeping only grounded spans."""
    spans_by_finding: dict[str, tuple[Span, ...]] = {}
    for finding in assessment.get("findings") or []:
        spans = []
        for span in finding.get("evidence") or []:
            start, end = span.get("char_start"), span.get("char_end")
            if isinstance(start, int) and isinstance(end, int) and end > start:
                spans.append((str(span.get("doc_id")), start, end))
        spans_by_finding[str(finding.get("finding_id"))] = tuple(spans)
    events: list[PredictedEvent] = []
    for event in assessment.get("events") or []:
        verdict = event.get("assessment") or {}
        raw_grade = verdict.get("grade")
        events.append(
            PredictedEvent(
                event_id=str(event.get("event_id")),
                grade=CDGrade(raw_grade) if raw_grade else None,
                candidates=tuple(CDGrade(g) for g in verdict.get("candidate_grades") or []),
                spans=tuple(
                    span
                    for finding_id in event.get("finding_ids") or []
                    for span in spans_by_finding.get(str(finding_id), ())
                ),
            )
        )
    return events


def _overlap(left: Span, right: Span) -> int:
    if left[0] != right[0]:
        return 0
    return max(0, min(left[2], right[2]) - max(left[1], right[1]))


def match_events(
    gold: list[GoldEvent], predicted: list[PredictedEvent]
) -> list[tuple[GoldEvent, PredictedEvent, int]]:
    """One-to-one by overlapping evidence, largest overlap first, ties by label order."""
    scored = []
    for gold_index, gold_event in enumerate(gold):
        for predicted_index, predicted_event in enumerate(predicted):
            overlap = sum(
                _overlap(gold_span, predicted_span)
                for gold_span in gold_event.spans
                for predicted_span in predicted_event.spans
            )
            if overlap > 0:
                scored.append((-overlap, gold_index, predicted_index))
    scored.sort()
    used_gold: set[int] = set()
    used_predicted: set[int] = set()
    matches: list[tuple[GoldEvent, PredictedEvent, int]] = []
    for negative_overlap, gold_index, predicted_index in scored:
        if gold_index in used_gold or predicted_index in used_predicted:
            continue
        used_gold.add(gold_index)
        used_predicted.add(predicted_index)
        matches.append((gold[gold_index], predicted[predicted_index], -negative_overlap))
    return matches


def _empty_grade_stats() -> dict[str, dict[str, int]]:
    return {grade.value: {"gold": 0, "matched": 0, "correct": 0} for grade in GRADE_ORDER}


def _percent(numerator: int, denominator: int) -> float:
    return round(numerator / denominator * 100, 2) if denominator else 0.0


def evaluate(
    api_url: str,
    case_ids: list[str],
    truth: dict[str, list[dict[str, Any]]],
    *,
    timeout: float = 30.0,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Compare each case's predicted complication events with its adjudicated ones."""
    owned_client = client is None
    if client is None:
        client = httpx.Client(base_url=api_url.rstrip("/"), timeout=timeout)

    totals = {
        "labeled_cases": 0,
        "gold_events": 0,
        "predicted_events": 0,
        "matched_events": 0,
        "graded_events": 0,
        "correct_grades": 0,
        "abstained_events": 0,
        "candidate_coverage": 0,
        "undercalls": 0,
        "overcalls": 0,
        "dangerous_undercalls": 0,
        "grade_distance": 0,
        "case_total": 0,
        "case_correct": 0,
        "case_abstained": 0,
    }
    per_grade = _empty_grade_stats()
    missed: list[dict[str, Any]] = []
    spurious: list[dict[str, Any]] = []
    ungrounded: list[dict[str, Any]] = []
    mismatches: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    try:
        for case_id in case_ids:
            labelled = truth.get(case_id)
            if labelled is None:
                continue
            response = client.get(f"/api/v1/cases/{case_id}")
            if response.status_code != 200:
                errors.append({"case_id": case_id, "error": f"assessment HTTP {response.status_code}"})
                continue
            context = client.get(f"/api/v1/cases/{case_id}/context")
            if context.status_code != 200:
                errors.append({"case_id": case_id, "error": f"context HTTP {context.status_code}"})
                continue

            gold = resolve_gold(case_id, labelled, context.json().get("documents") or [])
            assessment = response.json()
            predicted = predicted_events(assessment)
            matches = match_events(gold, predicted)
            matched_gold = {id(event) for event, _, _ in matches}
            matched_predicted = {id(event) for _, event, _ in matches}

            totals["labeled_cases"] += 1
            totals["gold_events"] += len(gold)
            totals["predicted_events"] += len(predicted)
            totals["matched_events"] += len(matches)
            for event in gold:
                per_grade[event.grade.value]["gold"] += 1

            for gold_event, predicted_event, _ in matches:
                per_grade[gold_event.grade.value]["matched"] += 1
                if not predicted_event.spans:
                    ungrounded.append(
                        {"case_id": case_id, "event": gold_event.name, "event_id": predicted_event.event_id}
                    )
                if predicted_event.grade is None:
                    totals["abstained_events"] += 1
                    if gold_event.grade in predicted_event.candidates:
                        totals["candidate_coverage"] += 1
                    continue
                totals["graded_events"] += 1
                if gold_event.grade in predicted_event.candidates:
                    totals["candidate_coverage"] += 1
                gold_rank = grade_rank(gold_event.grade)
                predicted_rank = grade_rank(predicted_event.grade)
                totals["grade_distance"] += abs(gold_rank - predicted_rank)
                if predicted_rank < gold_rank:
                    totals["undercalls"] += 1
                    if gold_rank >= DANGEROUS_UNDER_CALL and predicted_rank < DANGEROUS_UNDER_CALL:
                        totals["dangerous_undercalls"] += 1
                elif predicted_rank > gold_rank:
                    totals["overcalls"] += 1
                else:
                    totals["correct_grades"] += 1
                    per_grade[gold_event.grade.value]["correct"] += 1
                    continue
                mismatches.append(
                    {
                        "case_id": case_id,
                        "event": gold_event.name,
                        "expected": gold_event.grade.value,
                        "predicted": predicted_event.grade.value,
                    }
                )

            for event in gold:
                if id(event) not in matched_gold:
                    missed.append({"case_id": case_id, "event": event.name, "grade": event.grade.value})
            for event in predicted:
                if id(event) not in matched_predicted:
                    spurious.append(
                        {
                            "case_id": case_id,
                            "event_id": event.event_id,
                            "grade": event.grade.value if event.grade else None,
                        }
                    )

            gold_case_grade = max((event.grade for event in gold), key=grade_rank, default=CDGrade.NONE)
            predicted_case_grade = assessment.get("grade")
            totals["case_total"] += 1
            if predicted_case_grade is None:
                totals["case_abstained"] += 1
            elif predicted_case_grade == gold_case_grade:
                totals["case_correct"] += 1
    finally:
        if owned_client:
            client.close()

    summary: dict[str, Any] = {
        **totals,
        "event_recall_percent": _percent(totals["matched_events"], totals["gold_events"]),
        "event_precision_percent": _percent(totals["matched_events"], totals["predicted_events"]),
        "grade_accuracy_percent": _percent(totals["correct_grades"], totals["graded_events"]),
        "candidate_coverage_percent": _percent(totals["candidate_coverage"], totals["matched_events"]),
        "mean_grade_distance": round(totals["grade_distance"] / totals["graded_events"], 2)
        if totals["graded_events"]
        else 0.0,
        "case_accuracy_percent": _percent(totals["case_correct"], totals["case_total"]),
        "per_grade": {
            grade: {
                **stats,
                "accuracy_percent": _percent(stats["correct"], stats["matched"]),
            }
            for grade, stats in per_grade.items()
            if stats["gold"]
        },
        "missed_events": missed,
        "spurious_events": spurious,
        "ungrounded_matched_events": ungrounded,
        "mismatches": mismatches,
        "errors": errors,
    }
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate per-event grades against event labels.")
    parser.add_argument("--api-url", default=os.getenv("JIPITI_API_URL", "http://localhost:8060"))
    parser.add_argument("--labels", type=Path, default=Path("data/event_labels.jsonl"))
    parser.add_argument("--manifest", type=Path, default=Path("data/split_manifest.json"))
    parser.add_argument("--split", choices=["DEV", "CALIBRATION", "BLIND", "ALL"], default="BLIND")
    parser.add_argument("--output", type=Path, default=Path("reports/event_eval_report.json"))
    args = parser.parse_args()

    truth = load_event_truth(args.labels)
    with args.manifest.open("r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    if args.split == "ALL":
        case_ids = sorted(truth)
    else:
        case_ids = [
            case_id
            for case_id, info in sorted(manifest["cases"].items())
            if info.get("split") == args.split and case_id in truth
        ]

    print(f"=== Evaluating {len(case_ids)} {args.split} cases with event labels ===")
    summary = evaluate(args.api_url, case_ids, truth)

    print(
        f"\nEvents: {summary['matched_events']} matched of {summary['gold_events']} labelled "
        f"(recall {summary['event_recall_percent']}%, "
        f"precision {summary['event_precision_percent']}% of {summary['predicted_events']} predicted)"
    )
    print(
        f"Grades on matched events: {summary['correct_grades']}/{summary['graded_events']} "
        f"({summary['grade_accuracy_percent']}%), abstained {summary['abstained_events']}, "
        f"candidate coverage {summary['candidate_coverage_percent']}%"
    )
    print(
        f"Under-calls {summary['undercalls']} (dangerous {summary['dangerous_undercalls']}), "
        f"over-calls {summary['overcalls']}, mean grade distance "
        f"{summary['mean_grade_distance']}"
    )
    print(
        f"Case grade: {summary['case_correct']}/{summary['case_total']} "
        f"({summary['case_accuracy_percent']}%), abstained {summary['case_abstained']}"
    )
    print(
        f"Missed events {len(summary['missed_events'])}, spurious {len(summary['spurious_events'])}, "
        f"errors {len(summary['errors'])}"
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, ensure_ascii=False)
    print(f"\nDetailed report written to: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
