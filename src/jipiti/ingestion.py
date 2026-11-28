"""Deterministic Czech NIS XML parser for patient surgical cases.

Extracts structured cases and document envelopes from `PatientDocuments` XML.
Safely handles:
- bytes, str, Path inputs with pure stdlib xml.etree.ElementTree (no external network resolution).
- Relative timestamp formats (e.g. `D+10 06:29:00`, `D+10T10:22:00`, `D+7-09:39`, `D-3 08:41:00`, `D-1`).
- Deterministic document identity hashing via SHA-1.
- `CisloPripadu` stay stitching across multiple hospital notes for true admission/discharge/LOS.
- `PAC.Anamneza` duplicate detection.
- Exact content preservation including Czech accents and NBSP.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

# Regex matching relative NIS timestamp strings:
# e.g., 'D+10 06:29:00', 'D+10T10:22:00', 'D+7-09:39', 'D-3 08:41:00', 'D-1', 'D+0'
TS_RE = re.compile(r"^\s*D\s*([+-]?\d{1,3})(?:[ T-]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?\s*$")

ANAMNEZA_HEADER_RE = re.compile(
    r"^\s*(z[áa]kladn[íi]\s+anamn[ée]za|anamn[ée]za|pacientsk[áa]\s+anamn[ée]za)\s*:?\s*$",
    re.IGNORECASE,
)

SEX_AGE_RE = re.compile(r"\[\s*(žena|muž|zena|muz)\s*,\s*(\d{1,3})\s*let", re.IGNORECASE)
DG_PATIENT_RE = re.compile(r"DG:\s*([A-Z]\d{2,3}(?:\.\d+)?)", re.IGNORECASE)
POBYT_RE = re.compile(r"Pobyt:\s*([^\.\n;]+)", re.IGNORECASE)
OPERATION_TITLE_RE = re.compile(r"Název operace\s*:\s*\n?\s*([^\n]+)", re.IGNORECASE)

WARD_CANON = {
    "jip": "JIP",
    "orim": "ORIM",
    "cos": "COS",
    "standardni oddeleni": "STANDARD",
    "standardni": "STANDARD",
    "standard": "STANDARD",
    " intermediat": "IMC",
    "imc": "IMC",
    "arom": "AROM",
}


def strip_accents(value: str) -> str:
    """Return ASCII-folded lowercase text for robust Czech keyword matching."""
    decomposed = unicodedata.normalize("NFKD", value or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def parse_relative_timestamp(raw: str | None) -> tuple[int, float] | None:
    """Normalize a relative NIS timestamp into `(day_label, hour_offset)`.

    `hour_offset` is hours since D+0 00:00, `day_label` is the signed D-number.
    Returns None when the value is empty or unrecognised.
    """
    if not raw:
        return None
    match = TS_RE.match(raw)
    if not match:
        return None
    day = int(match.group(1))
    hour = int(match.group(2) or 0)
    minute = int(match.group(3) or 0)
    second = int(match.group(4) or 0)
    return day, day * 24.0 + hour + minute / 60.0 + second / 3600.0


def normalize_anamneza(content: str) -> str:
    """Strip header variants so duplicated PAC.Anamneza content collapses to canonical text."""
    lines = [line for line in (content or "").splitlines() if line.strip()]
    while lines and ANAMNEZA_HEADER_RE.match(lines[0]):
        lines.pop(0)
    return re.sub(r"\s+", " ", " ".join(lines)).strip().lower()


def doc_content_hash(content: str, typ: str) -> str:
    """Generate stable content hash for document deduplication."""
    body = normalize_anamneza(content) if typ == "PAC.Anamneza" else (content or "").strip()
    payload = f"{typ}|{body}".encode()
    return hashlib.sha1(payload).hexdigest()[:10]


def make_doc_id(case_id: str, index: int, typ: str, content: str, date_start: str) -> str:
    """Deterministic document id based on case id, position index, type, start time, and content."""
    digest = hashlib.sha1(f"{typ}|{date_start}|{(content or '').strip()}".encode()).hexdigest()[:8]
    prefix = case_id[:48].rstrip("-.")
    return f"{prefix}-D{index:03d}-{digest}"


@dataclass
class ParsedDocument:
    """One `<Document>` element with normalized timing and stable identity."""

    doc_id: str
    index: int
    typ_dokumentu: str
    reason: str = ""
    date_start_raw: str = ""
    date_end_raw: str = ""
    day_label: int = 0
    hour_offset: float = 0.0
    day_offset: int = 0
    note: str = ""
    content: str = ""
    metadata: dict[str, str] = field(default_factory=dict)
    retrieve_failed: bool = False
    is_duplicate: bool = False
    delta_content: str = ""

    @property
    def has_content(self) -> bool:
        return bool((self.content or "").strip())


@dataclass
class WardSegment:
    """Ward stay interval."""

    ward: str
    start_day: int
    end_day: int


@dataclass
class ParsedCase:
    """A single surgical episode / patient case parsed from PatientDocuments XML.

    Export/audit fields such as `source_path`, `split`, raw timestamps, LOS, and ward segments
    are retained by the parser for traceability. The assessment/FHIR path does not read them.
    """

    case_id: str
    source_path: str = ""
    split: str = "UNKNOWN"
    sex: str = "UNKNOWN"
    age: int | None = None
    diagnosis_code: str = "UNKNOWN"
    redcap: dict[str, str] = field(default_factory=dict)
    op_start_raw: str = ""
    op_end_raw: str = ""
    op_start_hour: float = 0.0
    op_end_hour: float = 0.0
    admit_day: int = 0
    discharge_day: int = 0
    true_los_days: int = 0
    documents: list[ParsedDocument] = field(default_factory=list)
    ward_segments: list[WardSegment] = field(default_factory=list)
    operation_titles: list[str] = field(default_factory=list)

    @property
    def episode_id(self) -> str:
        """Alias for case_id."""
        return self.case_id

    def docs_of(self, *types: str) -> list[ParsedDocument]:
        """Return documents matching any of the specified document types (case-insensitive)."""
        wanted = {t.upper() for t in types}
        return [d for d in self.documents if d.typ_dokumentu.upper() in wanted]

    def content_of(self, *types: str) -> str:
        """Return concatenated non-empty content of documents matching any of the given types."""
        return "\n".join(d.content for d in self.docs_of(*types) if d.has_content)

    def full_text(self) -> str:
        """Return concatenated non-empty content of all documents in the case."""
        return "\n".join(d.content for d in self.documents if d.has_content)

    def primary_operation_doc(self) -> ParsedDocument | None:
        """Return the primary operation protocol document (day_offset <= 0 preferred)."""
        ops = [d for d in self.docs_of("OPE.Protokol") if d.day_offset <= 0]
        if ops:
            return min(ops, key=lambda d: (d.day_offset, d.hour_offset))
        all_ops = self.docs_of("OPE.Protokol")
        return min(all_ops, key=lambda d: (d.day_offset, d.hour_offset)) if all_ops else None

    def reoperation_docs(self) -> list[ParsedDocument]:
        """Return any re-operation protocol documents occurring after initial surgery (day_offset > 0)."""
        return [d for d in self.docs_of("OPE.Protokol") if d.day_offset > 0]


# Backwards compatibility / alias
ParsedEpisode = ParsedCase


def _canonical_ward(raw: str) -> str | None:
    folded = strip_accents(raw)
    for key, canon in WARD_CANON.items():
        if key.strip() and key.strip() in folded:
            return canon
    return None


def _extract_sex_age(root: ET.Element) -> tuple[str, int | None]:
    for doc_el in root.iter("Document"):
        content = doc_el.findtext("Content") or ""
        match = SEX_AGE_RE.search(content)
        if match:
            sex_raw = strip_accents(match.group(1))
            return ("žena" if sex_raw.startswith("zen") else "muž"), int(match.group(2))
    return "UNKNOWN", None


def _extract_operation_title(root: ET.Element, operation: ET.Element) -> list[str]:
    titles: list[str] = []
    # Operation labels and split metadata are separate clinical/export dimensions.
    for attr in ("nazev", "title", "name"):
        val = operation.attrib.get(attr)
        if val and val.strip() and val.strip() not in titles:
            titles.append(val.strip())

    for doc_el in root.iter("Document"):
        if doc_el.attrib.get("TypDokumentu") != "OPE.Protokol":
            continue
        content = doc_el.findtext("Content") or ""
        match = OPERATION_TITLE_RE.search(content)
        if match:
            title = match.group(1).strip()
            if title and title not in titles:
                titles.append(title)
    return titles


def _extract_metadata(doc_el: ET.Element) -> dict[str, str]:
    meta: dict[str, str] = {}
    meta_el = doc_el.find("Metadata")
    if meta_el is not None:
        for item in meta_el.findall("Item"):
            key = item.attrib.get("Key", "")
            if key:
                meta[key] = (item.text or "").strip()
    return meta


def _resolve_stay_bounds(
    operation: ET.Element,
    documents: Sequence[ParsedDocument],
) -> tuple[int, int]:
    """Compute admission and discharge D-day offsets across stitched stay records."""
    admit_candidates: list[int] = []
    discharge_candidates: list[int] = []

    op_admit = parse_relative_timestamp(operation.attrib.get("DTPrijeti"))
    op_discharge = parse_relative_timestamp(operation.attrib.get("DTPropusteni"))
    if op_admit:
        admit_candidates.append(op_admit[0])
    if op_discharge:
        discharge_candidates.append(op_discharge[0])

    for doc in documents:
        if doc.typ_dokumentu not in ("INP.HospZprava", "INP.ZaverecnaZprava", "INP.PrijmaciZprava"):
            continue
        admit_raw = doc.metadata.get("DTPrijeti")
        discharge_raw = doc.metadata.get("DTPropusteni")
        admit_ts = parse_relative_timestamp(admit_raw)
        discharge_ts = parse_relative_timestamp(discharge_raw)
        if admit_ts:
            admit_candidates.append(admit_ts[0])
        if discharge_ts:
            discharge_candidates.append(discharge_ts[0])

    admit_day = min(admit_candidates) if admit_candidates else 0
    discharge_day = (
        max(discharge_candidates)
        if discharge_candidates
        else max((d.day_offset for d in documents), default=0)
    )
    return admit_day, discharge_day


def _build_ward_segments(documents: Sequence[ParsedDocument]) -> list[WardSegment]:
    """Build ordered ward segments from daily Pobyt lines with ORIM fallback."""
    day_wards: dict[int, str] = {}
    for doc in sorted(
        (d for d in documents if d.typ_dokumentu == "INP.Epikriza"),
        key=lambda d: (d.day_offset, d.hour_offset, d.index),
    ):
        if not doc.has_content:
            continue
        match = POBYT_RE.search(doc.content)
        ward = _canonical_ward(match.group(1)) if match else None
        if ward is None and re.search(r"\bORIM\b", doc.content):
            ward = "ORIM"
        if ward:
            day_wards[doc.day_offset] = ward

    if not day_wards:
        return []

    segments: list[WardSegment] = []
    ordered_days = sorted(day_wards)
    for day in ordered_days:
        ward = day_wards[day]
        if segments and segments[-1].ward == ward and day <= segments[-1].end_day + 1:
            segments[-1].end_day = max(segments[-1].end_day, day)
        else:
            segments.append(WardSegment(ward=ward, start_day=day, end_day=day))

    if not any(seg.ward == "ORIM" for seg in segments):
        for doc in sorted(documents, key=lambda d: (d.day_offset, d.hour_offset, d.index)):
            if doc.has_content and re.search(r"\bORIM\b", doc.content):
                orim_seg = WardSegment(ward="ORIM", start_day=doc.day_offset, end_day=doc.day_offset)
                insert_idx = next(
                    (i for i, s in enumerate(segments) if s.start_day >= doc.day_offset),
                    len(segments),
                )
                segments.insert(insert_idx, orim_seg)
                break
    return segments


def _guess_case_id(root: ET.Element) -> str:
    for doc_el in root.iter("Document"):
        content = doc_el.findtext("Content") or ""
        match = re.search(r"SYN-\d{4}", content)
        if match:
            return match.group(0)
    raise ValueError("Unable to determine case id from XML payload; please pass case_id explicitly")


def parse_case_xml(
    xml_source: bytes | str | Path,
    *,
    case_id: str | None = None,
    episode_id: str | None = None,
    source_path: str = "",
) -> ParsedCase:
    """Parse a `PatientDocuments` XML payload into a normalized `ParsedCase`.

    Safely handles `bytes`, `str`, or `Path` without external entity network resolution.
    Rejects unexpected root elements or missing Operation tags with `ValueError`.
    """
    resolved_id = case_id or episode_id

    # Safe XML parsing: standard ElementTree without external DTD/entity resolution
    if isinstance(xml_source, (bytes, bytearray)):
        root = ET.fromstring(xml_source)
    elif isinstance(xml_source, Path):
        with open(xml_source, "rb") as f:
            root = ET.fromstring(f.read())
    elif isinstance(xml_source, str):
        # Could be file path or XML string
        if xml_source.strip().startswith("<"):
            root = ET.fromstring(xml_source.encode("utf-8"))
        else:
            path_obj = Path(xml_source)
            if path_obj.exists() and path_obj.is_file():
                with open(path_obj, "rb") as f:
                    root = ET.fromstring(f.read())
                if not source_path:
                    source_path = str(path_obj)
            else:
                root = ET.fromstring(xml_source.encode("utf-8"))
    else:
        raise TypeError(f"Expected bytes, str, or Path for xml_source, got {type(xml_source).__name__}")

    if root.tag != "PatientDocuments":
        raise ValueError(f"Unexpected root element {root.tag!r}; expected 'PatientDocuments'")

    operations = list(root.iter("Operation"))
    if not operations:
        raise ValueError("Missing <Operation> element in PatientDocuments XML")

    operation = operations[0]
    redcap_el = operation.find("REDCap")
    redcap = dict(redcap_el.attrib) if redcap_el is not None else {}

    op_start_raw = operation.attrib.get("op_start", "")
    op_end_raw = operation.attrib.get("op_end", "")
    start_ts = parse_relative_timestamp(op_start_raw) or (0, 0.0)
    end_ts = parse_relative_timestamp(op_end_raw) or start_ts
    op_start_hour = start_ts[1]
    op_end_hour = end_ts[1]

    sex, age = _extract_sex_age(root)

    diagnosis_code = (redcap.get("dg") or "").strip()
    if not diagnosis_code:
        for doc_el in root.iter("Document"):
            content = doc_el.findtext("Content") or ""
            match = DG_PATIENT_RE.search(content)
            if match:
                diagnosis_code = match.group(1)
                break
    if not diagnosis_code:
        diagnosis_code = "UNKNOWN"

    if not resolved_id:
        resolved_id = _guess_case_id(root)

    documents: list[ParsedDocument] = []
    seen_anamneza_hashes: set[str] = set()

    for index, doc_el in enumerate(operation.findall("Document")):
        typ = doc_el.attrib.get("TypDokumentu", "").strip()
        date_start_raw = doc_el.attrib.get("DateStart", "").strip()
        date_end_raw = doc_el.attrib.get("DateEnd", "").strip()
        note = (doc_el.findtext("Note") or "").strip()
        content = doc_el.findtext("Content") or ""
        metadata = _extract_metadata(doc_el)

        start = parse_relative_timestamp(date_start_raw)
        end = parse_relative_timestamp(date_end_raw) or start
        if start is None:
            start = end or (0, op_start_hour)
        day_label, abs_hour = start
        hour_offset = abs_hour - op_start_hour
        day_offset = day_label

        retrieve_failed = "retrieve failed" in note.lower()
        is_duplicate = False
        if typ == "PAC.Anamneza" and content.strip():
            content_hash = doc_content_hash(content, typ)
            if content_hash in seen_anamneza_hashes:
                is_duplicate = True
            else:
                seen_anamneza_hashes.add(content_hash)

        documents.append(
            ParsedDocument(
                doc_id=make_doc_id(resolved_id, index, typ, content, date_start_raw),
                index=index,
                typ_dokumentu=typ,
                reason=doc_el.attrib.get("Reason", "").strip(),
                date_start_raw=date_start_raw,
                date_end_raw=date_end_raw,
                day_label=day_label,
                hour_offset=hour_offset,
                day_offset=day_offset,
                note=note,
                content=content,
                metadata=metadata,
                retrieve_failed=retrieve_failed,
                is_duplicate=is_duplicate,
            )
        )

    admit_day, discharge_day = _resolve_stay_bounds(operation, documents)
    true_los_days = max(0, discharge_day - admit_day + 1) if discharge_day >= admit_day else 0
    ward_segments = _build_ward_segments(documents)
    op_titles = _extract_operation_title(root, operation)

    return ParsedCase(
        case_id=resolved_id,
        source_path=source_path,
        split=operation.attrib.get("Split", "UNKNOWN"),
        sex=sex,
        age=age,
        diagnosis_code=diagnosis_code,
        redcap=redcap,
        op_start_raw=op_start_raw,
        op_end_raw=op_end_raw,
        op_start_hour=op_start_hour,
        op_end_hour=op_end_hour,
        admit_day=admit_day,
        discharge_day=discharge_day,
        true_los_days=true_los_days,
        documents=documents,
        ward_segments=ward_segments,
        operation_titles=op_titles,
    )


def parse_case_file(path: Path | str) -> ParsedCase:
    """Parse a case XML file from disk, inferring case_id if possible."""
    file_path = Path(path)
    file_name = file_path.name
    case_id = file_name.split("_")[0] if "_" in file_name else file_name.split(".")[0]
    return parse_case_xml(file_path, case_id=case_id, source_path=str(file_path))
