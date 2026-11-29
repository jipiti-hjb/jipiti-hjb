"""Clavien-Dindo CCI arithmetic.

Grading itself belongs to the decision model. This module only converts the final grades into
the Slankamenac CCI; it never infers a grade from text.
"""

from __future__ import annotations

import math
from collections.abc import Iterable

from .models import CDGrade

CCI_WEIGHTS = {
    CDGrade.I: 300,
    CDGrade.II: 1750,
    CDGrade.IIIA: 2750,
    CDGrade.IIIB: 4550,
    CDGrade.IVA: 7200,
    CDGrade.IVB: 8550,
}


def cci(grades: Iterable[CDGrade | str | None]) -> float:
    normalized = [CDGrade(grade) for grade in grades if grade is not None]
    if CDGrade.V in normalized:
        return 100.0
    total = sum(CCI_WEIGHTS.get(grade, 0) for grade in normalized)
    return round(min(100.0, math.sqrt(total) / 2.0), 1) if total else 0.0


__all__ = ["CCI_WEIGHTS", "cci"]
