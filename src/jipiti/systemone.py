"""Decision-model boundary: a typed `choice` over the Clavien-Dindo criteria.

The server contract is the `/v1/systemone` interface: a `state`, named `questions` with a
`type`, `instructions` and `criteria`, and typed answers that carry probabilities instead of
generated text. Nothing here writes prose: `Assessment.why` is built from the returned
distribution, so a second grader can never pass generated sentences off as the decision model's
words.

A decision head is optional. When it is configured, the LLM keeps the published grade and the
head only widens the candidate set, so a disagreement surfaces as a clinician choice instead of
an arbitration nothing can validate.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx

from .grading import GRADE_CRITERIA, render_grade_exclusions
from .models import Assessment, CDGrade, DecisionVerdict, grade_rank

DECISION_SYSTEMONE_PATH = "/v1/systemone"
GRADE_OPTIONS: dict[str, str] = {grade.value: text for grade, text in GRADE_CRITERIA.items()}
"""Grade key -> criterion, exactly the text the LLM prompt is rendered from."""


class SystemOneError(RuntimeError):
    """The decision model did not return a usable typed answer."""


class InsecureEndpoint(ValueError):
    """The configured endpoint would send clinical text in plaintext off loopback."""


def require_secure_base(base_url: str, *, allow_plain_http: bool = False) -> str:
    """Validate a provider endpoint, shared by both model boundaries."""
    parsed = urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise InsecureEndpoint("endpoint must be a valid HTTP(S) URL")
    loopback = ("localhost", "127.0.0.1", "::1")
    if parsed.scheme == "http" and parsed.hostname not in loopback and not allow_plain_http:
        raise InsecureEndpoint("plaintext http is refused off loopback")
    return base_url.rstrip("/")


class SystemOneUnavailable(RuntimeError):
    """No decision model is configured; fail closed instead of inventing a grade."""


@dataclass(frozen=True)
class SystemOneAnswer:
    """One typed answer: a distribution over options, plus whatever abstention the server does."""

    choice: str | None = None
    probabilities: dict[str, float] = field(default_factory=dict)
    prediction_set: tuple[str, ...] = ()
    confidence: float = 0.0
    abstained: bool = False


def answer_from_payload(payload: dict[str, Any]) -> SystemOneAnswer:
    """Read the `/v1/systemone` answer shape, tolerating servers that omit optional fields."""
    probabilities: dict[str, float] = {}
    for key, value in (payload.get("probabilities") or {}).items():
        try:
            probabilities[str(key)] = float(value)
        except (TypeError, ValueError):
            continue
    prediction_set = payload.get("prediction_set") or ()
    try:
        confidence = float(payload.get("confidence") or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    return SystemOneAnswer(
        choice=str(payload["choice"]) if payload.get("choice") else None,
        probabilities=probabilities,
        prediction_set=tuple(str(item) for item in prediction_set),
        confidence=confidence,
        abstained=bool(payload.get("abstain") or payload.get("abstained")),
    )


GRADE_INSTRUCTIONS = (
    "Urči stupeň Clavien-Dindo pro tuto jednu komplikační kaskádu. "
    "Vstup obsahuje zjištění typu deviation, intervention a context. "
    "Rozhoduje skutečně provedená léčba komplikace, ne název diagnózy.\n"
    "Co se nehodnotí jako komplikace:\n"
    f"{render_grade_exclusions()}"
)


def grade_question(
    instructions: str = GRADE_INSTRUCTIONS,
) -> dict[str, dict[str, Any]]:
    """The single question the pipeline asks a decision model.

    Criteria and exclusions both come from `grading`, the same source that renders the LLM
    prompt, so neither grader can be told a different rule set.
    """
    return {"grade": {"type": "choice", "instructions": instructions, "criteria": GRADE_OPTIONS}}


def assessment_from_choice(
    answer: SystemOneAnswer,
    *,
    label: str,
    alpha: float = 0.10,
    min_confidence: float = 0.0,
) -> Assessment:
    """Map one typed answer onto the `Assessment` contract, without inventing a rationale.

    Candidate precedence: a server-side `prediction_set` (a conformal set) wins over `alpha`,
    because re-thresholding a calibrated set in the client would silently discard it. `alpha`
    applies only to the raw distribution when no set is returned.
    """
    probabilities = {key: value for key, value in answer.probabilities.items() if key in GRADE_OPTIONS}
    ranked = sorted(probabilities.items(), key=lambda item: item[1], reverse=True)
    candidates = [CDGrade(item) for item in answer.prediction_set if item in GRADE_OPTIONS]
    if not candidates:
        candidates = [CDGrade(key) for key, probability in ranked if probability >= alpha]
    if not candidates and ranked:
        candidates = [CDGrade(ranked[0][0])]
    grade = CDGrade(answer.choice) if answer.choice in GRADE_OPTIONS else None
    if answer.abstained or answer.confidence < min_confidence:
        grade = None
    if grade is not None and grade not in candidates:
        candidates.append(grade)
    if not candidates:
        raise SystemOneError(f"{label}: the answer names no Clavien-Dindo option")
    ordered = sorted(set(candidates), key=grade_rank)
    distribution = ", ".join(f"{key} {probability:.2f}" for key, probability in ranked)
    why = f"Rozhodovací model {label} (choice) vrátil distribuci: {distribution or 'žádná data'}."
    missing: list[str] = []
    if grade is None:
        missing = [
            f"Rozhodovací model {label} se nezavázal ke stupni; kandidáti "
            f"{', '.join(candidate.value for candidate in ordered)} čekají na klinické rozlišení."
        ]
    return Assessment(
        grade=grade,
        candidate_grades=ordered,
        why=why[:8000],
        missing_information=missing,
        decision=DecisionVerdict(
            model_id=label,
            choice=CDGrade(answer.choice) if answer.choice in GRADE_OPTIONS else None,
            candidates=ordered,
            confidence=max(0.0, min(1.0, answer.confidence)),
            probabilities=probabilities,
        ),
    )


def merge_candidate_sets(primary: Assessment, secondary: Assessment) -> Assessment:
    """Keep the primary grade, union the candidates. A disagreement therefore turns Yellow."""
    candidates = sorted({*primary.candidate_grades, *secondary.candidate_grades}, key=grade_rank)
    if primary.grade is not None and primary.grade not in candidates:
        candidates = sorted({*candidates, primary.grade}, key=grade_rank)
    return Assessment(
        grade=primary.grade,
        candidate_grades=candidates,
        why=f"{primary.why}\n{secondary.why}"[:8000],
        missing_information=list(
            dict.fromkeys([*primary.missing_information, *secondary.missing_information])
        ),
        decision=secondary.decision or primary.decision,
    )


def _secured_base(base_url: str, *, allow_plain_http: bool = False) -> str:
    try:
        return require_secure_base(base_url, allow_plain_http=allow_plain_http)
    except InsecureEndpoint as error:
        raise SystemOneUnavailable(
            "JIPITI_DECISION_BASE musí být platná HTTP(S) URL s HTTPS; klinický text nesmí odejít "
            "v plaintextu. Pro důvěryhodnou interní síť lze povolit "
            "JIPITI_DECISION_ALLOW_HTTP=1."
        ) from error


def _env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes"}


class SystemOneClient:
    """Thin `/v1/systemone` client: `state` plus typed questions in, typed answers out."""

    def __init__(
        self,
        *,
        base_url: str,
        model_id: str,
        api_key: str = "",
        timeout: float = 30.0,
        client: httpx.Client | None = None,
        allow_plain_http: bool = False,
    ):
        self.base_url = _secured_base(base_url, allow_plain_http=allow_plain_http)
        self.model_id = model_id
        self.timeout = timeout
        self._client = client
        self._owned = client is None
        self._api_key = api_key

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(base_url=self.base_url, timeout=self.timeout)
        return self._client

    def predict(self, state: str, questions: dict[str, Any]) -> dict[str, SystemOneAnswer]:
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        try:
            response = self._http().post(
                DECISION_SYSTEMONE_PATH,
                json={"model": self.model_id, "state": state, "questions": questions},
                headers=headers,
            )
        except httpx.HTTPError as error:
            # A refused connection or timeout is a head failure too; without this it escapes as a 500.
            raise SystemOneError(
                f"Rozhodovací model {self.model_id} je nedostupný: {type(error).__name__}"
            ) from error
        if response.status_code != 200:
            raise SystemOneError(f"Rozhodovací model {self.model_id} vrátil HTTP {response.status_code}.")
        try:
            payload = response.json()
        except ValueError as error:
            raise SystemOneError(f"Rozhodovací model {self.model_id} nevrátil JSON.") from error
        answers = payload.get("answers")
        if not isinstance(answers, dict):
            raise SystemOneError(f"Rozhodovací model {self.model_id} nevrátil odpovědi.")
        return {
            name: answer_from_payload(answer if isinstance(answer, dict) else {})
            for name, answer in answers.items()
        }

    def close(self) -> None:
        if self._owned and self._client is not None:
            self._client.close()
            self._client = None


@dataclass
class SystemOneDecisionHead:
    """Per-event grader backed by `/v1/systemone`; no text is generated, only probabilities."""

    client: SystemOneClient
    alpha: float = 0.10
    min_confidence: float = 0.0

    @property
    def model_id(self) -> str:
        return self.client.model_id

    def grade(self, payload: str) -> Assessment:
        answers = self.client.predict(payload, grade_question())
        answer = answers.get("grade")
        if answer is None:
            raise SystemOneError(f"Rozhodovací model {self.model_id} nevrátil odpověď 'grade'.")
        return assessment_from_choice(
            answer,
            label=self.model_id,
            alpha=self.alpha,
            min_confidence=self.min_confidence,
        )

    @classmethod
    def from_env(cls) -> SystemOneDecisionHead | None:
        base_url = os.getenv("JIPITI_DECISION_BASE", "").strip()
        if not base_url:
            return None
        return cls(
            client=SystemOneClient(
                base_url=base_url,
                model_id=os.getenv("JIPITI_DECISION_MODEL", "convaiinnovations/laya-multilingual").strip(),
                api_key=os.getenv("JIPITI_DECISION_KEY", "").strip(),
                timeout=float(os.getenv("JIPITI_DECISION_TIMEOUT_SECONDS", "30")),
                allow_plain_http=_env_flag("JIPITI_DECISION_ALLOW_HTTP"),
            ),
            alpha=float(os.getenv("JIPITI_DECISION_ALPHA", "0.10")),
            min_confidence=float(os.getenv("JIPITI_DECISION_MIN_CONFIDENCE", "0")),
        )


__all__ = [
    "DECISION_SYSTEMONE_PATH",
    "GRADE_INSTRUCTIONS",
    "GRADE_OPTIONS",
    "InsecureEndpoint",
    "SystemOneAnswer",
    "SystemOneClient",
    "SystemOneDecisionHead",
    "SystemOneError",
    "SystemOneUnavailable",
    "answer_from_payload",
    "assessment_from_choice",
    "grade_question",
    "merge_candidate_sets",
    "require_secure_base",
]
