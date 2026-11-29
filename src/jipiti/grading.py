"""Clavien-Dindo CCI arithmetic.

Grading itself belongs to the decision model. This module only converts the final grades into
the Slankamenac CCI; it never infers a grade from text.
"""

from __future__ import annotations

import math
from collections.abc import Iterable

from .models import GRADE_ORDER, CDGrade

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


GRADE_CRITERIA: dict[CDGrade, str] = {
    CDGrade.NONE: "Bez pooperační komplikace: žádná odchylka od normálního průběhu.",
    CDGrade.I: (
        "Odchylka od normálního průběhu bez jiné než povolené farmakologické léčby a bez výkonu. "
        "Povoleno: antiemetika, antipyretika, analgetika, diuretika, elektrolyty, fyzioterapie, "
        "otevření rány u lůžka."
    ),
    CDGrade.II: (
        "Farmakologická léčba jinými léky, než jsou povolené pro I, nebo transfuze, nebo totální "
        "parenterální výživa. Příklady: antibiotika pro pneumonii nebo infekci močových cest, "
        "terapeutická antikoagulace pro DVT/PE, antihypertenziva, erytrocyty, TPN."
    ),
    CDGrade.IIIA: (
        "Chirurgický, endoskopický nebo radiologický výkon bez celkové anestezie. Příklady: CT nebo "
        "UZ navigovaná perkutánní drenáž abscesu v lokální anestezii, endoskopická hemostáza, stent "
        "žlučovodu v analgosedaci."
    ),
    CDGrade.IIIB: (
        "Výkon v celkové anestezii. Příklady: revize nebo relaparotomie pro dehiscenci, leak nebo krvácení."
    ),
    CDGrade.IVA: (
        "Život ohrožující komplikace s péčí na JIP/ICU a dysfunkcí jednoho orgánu. Zahrnuje CNS "
        "komplikace jako ischemický iktus nebo subarachnoidální krvácení, ne TIA. Příklady: umělá "
        "plicní ventilace pro respirační selhání, hemodialýza nebo CVVHDF pro renální selhání."
    ),
    CDGrade.IVB: (
        "Život ohrožující komplikace s péčí na JIP/ICU a multiorgánovou dysfunkcí. Příklad: septický "
        "šok s vazopresory, umělou plicní ventilací a náhradou ledvin současně."
    ),
    CDGrade.V: "Úmrtí pacienta v souvislosti s komplikací.",
}
"""The therapeutic criterion for each grade, in Czech, from Dindo-Demartines-Clavien 2004."""

GRADE_EXCLUSIONS: tuple[str, ...] = (
    "Sequelae: nevyhnutelný důsledek výkonu samotného, například nemožnost chůze po amputaci.",
    "Failure to cure: zamýšlený výsledek operace nebyl dosažen bez procedurální komplikace, "
    "například reziduum tumoru v okraji resekce.",
    "Peroperační komplikace rozpoznaná a zhojená během primární operace se nehodnotí.",
)
"""Events that are not postoperative complications, so they carry no grade."""


def render_grade_rubric() -> str:
    """One line per grade, in severity order. Every grader prompt is built from this."""
    return "\n".join(f"{grade.value} = {GRADE_CRITERIA[grade]}" for grade in GRADE_ORDER)


def render_grade_exclusions() -> str:
    return "\n".join(f"- {item}" for item in GRADE_EXCLUSIONS)


__all__ = [
    "CCI_WEIGHTS",
    "GRADE_CRITERIA",
    "GRADE_EXCLUSIONS",
    "cci",
    "render_grade_exclusions",
    "render_grade_rubric",
]
