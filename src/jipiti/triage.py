"""Calibrated and conformal triage module for Clavien-Dindo grading."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Mapping, Sequence

FEATURE_NAMES: tuple[str, ...] = (
    "dual_perspective_agreement",
    "ungrounded_evidence_count",
    "unknown_anesthesia_count",
    "extracted_event_count",
)

SEVERITY_CLUSTERS: dict[str, tuple[str, ...]] = {
    "{0, I}": ("0", "I"),
    "{II, IIIa, IIIb}": ("II", "IIIa", "IIIb"),
    "{IVa, IVb, V}": ("IVa", "IVb", "V"),
}

_GRADE_TO_CLUSTER: dict[str, str] = {
    grade: cluster_name
    for cluster_name, grades in SEVERITY_CLUSTERS.items()
    for grade in grades
}


def get_severity_cluster(grade: str) -> str:
    if grade not in _GRADE_TO_CLUSTER:
        raise ValueError(
            f"Unknown Clavien-Dindo grade: {grade!r}. Expected one of {list(_GRADE_TO_CLUSTER.keys())}"
        )
    return _GRADE_TO_CLUSTER[grade]


@dataclass(frozen=True)
class TriageFeatures:
    dual_perspective_agreement: float
    ungrounded_evidence_count: int
    unknown_anesthesia_count: int
    extracted_event_count: int

    def __post_init__(self) -> None:
        if not (0.0 <= float(self.dual_perspective_agreement) <= 1.0):
            raise ValueError(
                f"dual_perspective_agreement must be in [0.0, 1.0], got {self.dual_perspective_agreement}"
            )
        if int(self.ungrounded_evidence_count) < 0:
            raise ValueError(
                f"ungrounded_evidence_count must be >= 0, got {self.ungrounded_evidence_count}"
            )
        if int(self.unknown_anesthesia_count) < 0:
            raise ValueError(
                f"unknown_anesthesia_count must be >= 0, got {self.unknown_anesthesia_count}"
            )
        if int(self.extracted_event_count) < 0:
            raise ValueError(
                f"extracted_event_count must be >= 0, got {self.extracted_event_count}"
            )

    def as_vector(self) -> tuple[float, float, float, float]:
        return (
            float(self.dual_perspective_agreement),
            float(self.ungrounded_evidence_count),
            float(self.unknown_anesthesia_count),
            float(self.extracted_event_count),
        )


@dataclass(frozen=True)
class CalibrationRecord:
    case_id: str
    features: TriageFeatures
    is_correct: bool
    predicted_grade: str
    true_grade: str
    grade_probabilities: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.case_id or not isinstance(self.case_id, str):
            raise ValueError("case_id must be a non-empty string")
        # Validate that predicted and true grades are known
        get_severity_cluster(self.predicted_grade)
        get_severity_cluster(self.true_grade)


@dataclass(frozen=True)
class CalibrationArtifact:
    schema_version: str
    calibration_split_size: int
    feature_names: tuple[str, ...]
    intercept: float
    weights: tuple[float, ...]
    green_threshold: float
    yellow_threshold: float
    calibration_case_ids: tuple[str, ...] = ()
    nonconformity_scores_by_cluster: dict[str, tuple[float, ...]] = field(
        default_factory=dict
    )

    def __post_init__(self) -> None:
        if not self.schema_version or not isinstance(self.schema_version, str):
            raise ValueError("schema_version must be a non-empty string")
        if int(self.calibration_split_size) < 1:
            raise ValueError(
                f"calibration_split_size must be >= 1, got {self.calibration_split_size}"
            )
        if tuple(self.feature_names) != FEATURE_NAMES:
            raise ValueError(
                f"feature_names must match {FEATURE_NAMES}, got {self.feature_names}"
            )
        if not math.isfinite(self.intercept):
            raise ValueError(f"intercept must be finite float, got {self.intercept}")
        if len(self.weights) != len(FEATURE_NAMES):
            raise ValueError(
                f"weights must have length {len(FEATURE_NAMES)}, got {len(self.weights)}"
            )
        for idx, w in enumerate(self.weights):
            if not math.isfinite(w):
                raise ValueError(f"weight at index {idx} is not finite: {w}")
        if not (0.0 <= self.yellow_threshold <= self.green_threshold <= 1.0):
            raise ValueError(
                f"Thresholds must satisfy 0 <= yellow_threshold <= green_threshold <= 1, "
                f"got yellow={self.yellow_threshold}, green={self.green_threshold}"
            )

    def predict_probability(self, features: TriageFeatures) -> float:
        vector = features.as_vector()
        z = float(self.intercept)
        for w, x in zip(self.weights, vector):
            z += float(w) * float(x)
        # Numerically stable logistic sigmoid
        if z < -50.0:
            return 0.0
        if z > 50.0:
            return 1.0
        return 1.0 / (1.0 + math.exp(-z))

    def assert_disjoint_test_ids(self, test_ids: Sequence[str] | set[str]) -> None:
        overlap = set(self.calibration_case_ids) & set(test_ids)
        if overlap:
            raise ValueError(
                f"Data leakage detected! Calibration artifact contains test case IDs: {sorted(overlap)}"
            )


def fit_calibration(
    records: Sequence[CalibrationRecord],
    test_ids: Sequence[str] | set[str] | None = None,
    green_threshold: float = 0.85,
    yellow_threshold: float = 0.50,
    schema_version: str = "1.0.0",
    epochs: int = 300,
    learning_rate: float = 0.1,
    l2_reg: float = 1e-4,
) -> CalibrationArtifact:
    if not records:
        raise ValueError("Calibration split size must be >= 1, got 0 records")

    calib_case_ids = tuple(r.case_id for r in records)
    if test_ids is not None:
        test_id_set = set(test_ids)
        leakage = set(calib_case_ids) & test_id_set
        if leakage:
            raise ValueError(
                f"Data leakage detected! Calibration records include test IDs: {sorted(leakage)}"
            )

    X = [r.features.as_vector() for r in records]
    y = [1.0 if r.is_correct else 0.0 for r in records]
    n = float(len(records))

    b = 0.0
    w = [0.0, 0.0, 0.0, 0.0]

    for _ in range(epochs):
        grad_b = 0.0
        grad_w = [0.0, 0.0, 0.0, 0.0]
        for xi, yi in zip(X, y):
            z = b + sum(wj * xij for wj, xij in zip(w, xi))
            if z >= 0:
                p = 1.0 / (1.0 + math.exp(-z))
            else:
                ez = math.exp(z)
                p = ez / (1.0 + ez)
            err = p - yi
            grad_b += err
            for j in range(4):
                grad_w[j] += err * xi[j]

        b -= learning_rate * (grad_b / n)
        for j in range(4):
            w[j] -= learning_rate * (grad_w[j] / n + l2_reg * w[j])

    # Conformal nonconformity scores per cluster
    scores_by_cluster: dict[str, list[float]] = {
        cluster_name: [] for cluster_name in SEVERITY_CLUSTERS
    }
    for r in records:
        cluster = get_severity_cluster(r.true_grade)
        prob_true = float(r.grade_probabilities.get(r.true_grade, 0.0))
        nonconf = max(0.0, min(1.0, 1.0 - prob_true))
        scores_by_cluster[cluster].append(nonconf)

    conformal_dict: dict[str, tuple[float, ...]] = {
        cluster: tuple(scores)
        for cluster, scores in scores_by_cluster.items()
        if scores
    }

    return CalibrationArtifact(
        schema_version=schema_version,
        calibration_split_size=len(records),
        feature_names=FEATURE_NAMES,
        intercept=b,
        weights=tuple(w),
        green_threshold=green_threshold,
        yellow_threshold=yellow_threshold,
        calibration_case_ids=calib_case_ids,
        nonconformity_scores_by_cluster=conformal_dict,
    )


@dataclass(frozen=True)
class TriageDecision:
    traffic_light: str
    correctness_probability: float | None
    candidate_set: tuple[str, ...]
    explanation_cs: str
    conformal_cluster: str | None = None
    conformal_set: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()


class CalibratedTriage:
    def __init__(self, artifact: CalibrationArtifact | None = None) -> None:
        self.artifact = artifact

    def conformal_predict(
        self,
        cluster: str,
        grade_probabilities: dict[str, float],
        alpha: float = 0.10,
    ) -> tuple[str, ...]:
        if cluster not in SEVERITY_CLUSTERS:
            raise ValueError(
                f"Unknown severity cluster: {cluster!r}. Expected one of {list(SEVERITY_CLUSTERS.keys())}"
            )
        cluster_grades = SEVERITY_CLUSTERS[cluster]
        if self.artifact and cluster in self.artifact.nonconformity_scores_by_cluster:
            scores = sorted(self.artifact.nonconformity_scores_by_cluster[cluster])
            if scores:
                n = len(scores)
                rank = math.ceil((n + 1) * (1.0 - alpha))
                idx = min(max(1, rank), n) - 1
                q_hat = scores[idx]
                conformal_set = [
                    g
                    for g in cluster_grades
                    if (1.0 - float(grade_probabilities.get(g, 0.0))) <= q_hat
                ]
                if conformal_set:
                    return tuple(conformal_set)

        sorted_by_prob = sorted(
            cluster_grades,
            key=lambda g: float(grade_probabilities.get(g, 0.0)),
            reverse=True,
        )
        return (sorted_by_prob[0],) if sorted_by_prob else cluster_grades

    def predict(
        self,
        features: TriageFeatures,
        candidate_grade: str | None = None,
        candidate_set: Sequence[str] = (),
        pass_a_grade: str | None = None,
        pass_b_grade: str | None = None,
        safety_net_agrees: bool = True,
        grade_probabilities: dict[str, float] | None = None,
        alpha: float = 0.10,
    ) -> TriageDecision:
        # Determine candidate set and primary grade
        c_set_list = list(candidate_set)
        if not c_set_list and candidate_grade:
            c_set_list = [candidate_grade]

        # Check for pass disagreement 0 vs I
        if pass_a_grade is not None and pass_b_grade is not None:
            if {pass_a_grade, pass_b_grade} == {"0", "I"}:
                c_set_list = ["0", "I"]

        # Check for unknown anesthesia
        if features.unknown_anesthesia_count > 0:
            if any(g in ("IIIa", "IIIb") for g in c_set_list) or not c_set_list:
                c_set_list = ["IIIa", "IIIb"]

        resolved_candidate_set = tuple(sorted(set(c_set_list)))
        primary_grade = candidate_grade or (
            resolved_candidate_set[-1] if resolved_candidate_set else "0"
        )
        cluster = (
            get_severity_cluster(primary_grade)
            if primary_grade in _GRADE_TO_CLUSTER
            else None
        )

        # Fail closed if artifact is missing or unfitted
        if self.artifact is None:
            return TriageDecision(
                traffic_light="Red",
                correctness_probability=None,
                candidate_set=resolved_candidate_set,
                explanation_cs=(
                    "Kalibrační model není k dispozici nebo není natrénován; automatické schválení je "
                    "zablokováno (fail-closed) a vyžaduje manuální revizi lékařem."
                ),
                conformal_cluster=cluster,
                conformal_set=resolved_candidate_set,
                reasons=("fail_closed_unfitted_model",),
            )

        # Conformal prediction set
        if cluster and grade_probabilities:
            conf_set = self.conformal_predict(
                cluster, grade_probabilities, alpha=alpha
            )
        else:
            conf_set = resolved_candidate_set

        prob = self.artifact.predict_probability(features)

        # Severe IVa/IVb/V safety check
        has_severe = any(
            g in ("IVa", "IVb", "V") for g in resolved_candidate_set
        ) or (primary_grade in ("IVa", "IVb", "V"))

        if has_severe:
            passes_agree = features.dual_perspective_agreement == 1.0
            if pass_a_grade is not None and pass_b_grade is not None:
                passes_agree = passes_agree and (pass_a_grade == pass_b_grade)
            all_grounded = features.ungrounded_evidence_count == 0

            if not (passes_agree and all_grounded and safety_net_agrees):
                fail_reasons: list[str] = []
                if not passes_agree:
                    fail_reasons.append("neshody nezávislých průchodů")
                if not all_grounded:
                    fail_reasons.append("neukotvené textové citace")
                if not safety_net_agrees:
                    fail_reasons.append("neshody bezpečnostní sítě")

                explanation = (
                    f"Vážná komplikace (stupeň {primary_grade}) vyžaduje povinnou manuální kontrolu "
                    f"z důvodu {', '.join(fail_reasons)}."
                )
                return TriageDecision(
                    traffic_light="Red",
                    correctness_probability=prob,
                    candidate_set=resolved_candidate_set,
                    conformal_cluster=cluster,
                    conformal_set=conf_set,
                    explanation_cs=explanation,
                    reasons=tuple(fail_reasons),
                )

        # Major pass disagreement outside {0, I}
        if (
            pass_a_grade is not None
            and pass_b_grade is not None
            and pass_a_grade != pass_b_grade
        ):
            if {pass_a_grade, pass_b_grade} != {"0", "I"}:
                explanation = (
                    f"Neshoda mezi průchody A ({pass_a_grade}) a B ({pass_b_grade}); "
                    f"závažná neshoda extrakce vyžaduje manuální revizi (zařazeno do Red)."
                )
                return TriageDecision(
                    traffic_light="Red",
                    correctness_probability=prob,
                    candidate_set=resolved_candidate_set,
                    conformal_cluster=cluster,
                    conformal_set=conf_set,
                    explanation_cs=explanation,
                    reasons=("pass_disagreement_non_0_I",),
                )
            else:
                # 0 vs I pass disagreement
                explanation = (
                    "Neshoda průchodů na stupni 0 vs I (hraniční odchylka bez nutnosti farmakoterapie); "
                    "vygenerována kandidátní množina {0, I}, doporučena kontrola lékařem (Yellow)."
                )
                return TriageDecision(
                    traffic_light="Yellow",
                    correctness_probability=prob,
                    candidate_set=("0", "I"),
                    conformal_cluster=cluster,
                    conformal_set=conf_set,
                    explanation_cs=explanation,
                    reasons=("pass_disagreement_0_I",),
                )

        # Unknown anesthesia override
        if (
            features.unknown_anesthesia_count > 0
            or resolved_candidate_set == ("IIIa", "IIIb")
        ):
            c_set = (
                ("IIIa", "IIIb")
                if not (set(resolved_candidate_set) - {"IIIa", "IIIb"})
                else resolved_candidate_set
            )
            explanation = (
                "Chybí dokumentace anestézie u chirurgického či intervenčního výkonu; "
                "vygenerována kandidátní množina {IIIa, IIIb} vyžadující potvrzení lékařem (Yellow)."
            )
            traffic_light = (
                "Yellow" if prob >= self.artifact.yellow_threshold else "Red"
            )
            return TriageDecision(
                traffic_light=traffic_light,
                correctness_probability=prob,
                candidate_set=c_set,
                conformal_cluster=cluster,
                conformal_set=conf_set,
                explanation_cs=explanation,
                reasons=("unknown_anesthesia",),
            )

        # Standard calibrated thresholds
        if prob >= self.artifact.green_threshold:
            traffic_light = "Green"
            explanation = (
                f"Vysoká kalibrovaná pravděpodobnost správnosti (q̂ = {prob:.1%}): "
                f"plná shoda nezávislých průchodů, ukotvené textové podklady bez nejasností."
            )
        elif prob >= self.artifact.yellow_threshold:
            traffic_light = "Yellow"
            explanation = (
                f"Střední kalibrovaná pravděpodobnost správnosti (q̂ = {prob:.1%}): "
                f"doporučena orientační kontrola klinických záznamů."
            )
        else:
            traffic_light = "Red"
            explanation = (
                f"Nízká kalibrovaná pravděpodobnost správnosti (q̂ = {prob:.1%}): "
                f"případ vyžaduje detailní manuální revizi lékařem."
            )

        return TriageDecision(
            traffic_light=traffic_light,
            correctness_probability=prob,
            candidate_set=resolved_candidate_set,
            conformal_cluster=cluster,
            conformal_set=conf_set,
            explanation_cs=explanation,
            reasons=(),
        )


__all__ = [
    "FEATURE_NAMES",
    "SEVERITY_CLUSTERS",
    "TriageFeatures",
    "CalibrationRecord",
    "CalibrationArtifact",
    "TriageDecision",
    "CalibratedTriage",
    "fit_calibration",
    "get_severity_cluster",
]


