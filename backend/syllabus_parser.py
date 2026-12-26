"""Pure-Python syllabus PDF and text parser for Nexbodh.

Extracts structured subjects, course codes, units, and topics from
text-based university syllabus PDFs without requiring external AI APIs.
"""

from __future__ import annotations

import io
import re
from typing import Any, Dict, List, Optional, Tuple

from pypdf import PdfReader

MAX_SUBJECTS = 14
MAX_TOPICS_PER_SUBJECT = 20

# Common Indian engineering course codes: e.g., CS401PC, 22CS401, EC302, MA201BS, R22CS301, 21CS51, BCS401
COURSE_CODE_RE = re.compile(
    r"\b((?:R\d{2})?(?:[A-Z]{2,5}\s?-?\d{3,4}[A-Z]{0,3}|\d{2}[A-Z]{2,4}\d{2,3}[A-Z]{0,2}))\b"
)

# Unit / Module headings: e.g., "UNIT - I", "UNIT-II:", "Unit 3", "MODULE 1 - Introduction"
UNIT_HEADING_RE = re.compile(
    r"^\s*(?:UNIT|MODULE|CHAPTER)\s*[-–—:]?\s*([IVX]{1,4}|\d{1,2})\s*[-–—:.]?\s*(.*)$",
    re.IGNORECASE,
)

# Stop sections that shouldn't become topics
NOISE_LINE_RE = re.compile(
    r"^(?:text\s*books?|reference\s*books?|references|course\s*objectives?|course\s*outcomes?|"
    r"prerequisites?|co-?po|bloom|ltpc|l\s+t\s+p\s+c|credits?|page\s+\d+|"
    r"note\s*:|total\s*:|university|regulation|semester|department\s+of|b\.?\s*tech|b\.?\s*e\.?|"
    r"scheme\s+of|syllabus|effective\s+from|academic\s+year|internal|external|mid\s+exam|"
    r"end\s+exam|suggested\s+readings?|web\s+references?|e-?resources?|nptel|swayam|mooc)\b",
    re.IGNORECASE,
)

SHORT_STOP = {
    "AND", "OR", "OF", "IN", "TO", "THE", "FOR", "WITH", "ON", "AT", "BY",
    "AN", "A", "II", "III", "IV", "VI", "VII", "VIII", "UNIT", "MODULE",
    "LAB", "L", "T", "P", "C", "CO", "PO", "PSO", "R",
}

FALSE_CODE_PREFIXES = {
    "UNIT", "MOD", "SEM", "PAGE", "FIG", "TABLE", "REF", "ISBN", "HTTP",
    "CO", "PO", "PSO", "YEAR", "PART", "SEC", "R22", "R20", "R18", "R23",
    "R24", "R19", "R16", "ROOM", "CODE", "DATE",
}


def _clean_text(s: str) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    s = s.strip(" -–—:;,•·|*")
    return s


def _make_short_name(code: str, name: str) -> str:
    clean_code = re.sub(r"[^A-Za-z0-9]", "", code or "").upper()
    words = [w for w in re.split(r"[^A-Za-z0-9]+", name or "") if w and w.upper() not in SHORT_STOP]
    if len(words) == 1:
        return words[0][:8].upper()
    if len(words) >= 2:
        acr = "".join(w[0].upper() for w in words[:4])
        if len(acr) >= 2:
            return acr
    return clean_code[:6] or "SUBJ"


def _looks_like_course_code(candidate: str) -> bool:
    compact = re.sub(r"[\s-]", "", candidate).upper()
    if len(compact) < 5 or len(compact) > 10:
        return False
    # Reject pure years or ISBN fragments
    if compact.isdigit():
        return False
    if not any(ch.isdigit() for ch in compact) or not any(ch.isalpha() for ch in compact):
        return False
    for pref in FALSE_CODE_PREFIXES:
        if compact.startswith(pref) and len(compact) <= len(pref) + 2:
            return False
    # Avoid matching dates like "2026" or "MAR2026"
    if re.search(r"20\d{2}$", compact) and len(compact) <= 7:
        return False
    return True


def extract_text_from_pdf(pdf_bytes: bytes, max_pages: int = 60) -> Tuple[str, int, bool]:
    """Extract readable text from PDF bytes. Returns (text, page_count, is_scanned)."""
    if not pdf_bytes or not pdf_bytes.startswith(b"%PDF"):
        raise ValueError("Uploaded file is not a valid PDF document.")
    reader = PdfReader(io.BytesIO(pdf_bytes))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception as exc:
            raise ValueError("This PDF is password-protected. Please upload an unlocked syllabus PDF.") from exc

    total_pages = len(reader.pages)
    pages_to_read = min(total_pages, max_pages)
    chunks: List[str] = []
    for idx in range(pages_to_read):
        try:
            txt = reader.pages[idx].extract_text() or ""
        except Exception:
            txt = ""
        if txt.strip():
            chunks.append(txt)

    full_text = "\n".join(chunks)
    is_scanned = len(full_text.strip()) < 80
    return full_text, total_pages, is_scanned


def _split_topic_phrases(text: str) -> List[str]:
    """Split a unit body into clean concise topic names."""
    # Replace bullets and linebreaks cleanly
    cleaned = re.sub(r"[\u2022\u2023\u25e6\u2043\u2219•·●▪◦]", ";", text)
    cleaned = re.sub(r"\n+", " ", cleaned)
    # Remove trailing parentheses notes that are too long or page numbers
    parts = re.split(r"[;:\n]+", cleaned)
    topics: List[str] = []
    for part in parts:
        p = _clean_text(part)
        if not p or len(p) < 4:
            continue
        if NOISE_LINE_RE.match(p):
            break
        # Further split very long comma-separated sentences into shorter topics
        if len(p) > 75 and p.count(",") >= 2:
            subparts = [_clean_text(sp) for sp in p.split(",")]
            for sp in subparts:
                if 4 <= len(sp) <= 72 and not NOISE_LINE_RE.match(sp):
                    topics.append(sp)
        elif len(p) <= 78:
            topics.append(p)
        else:
            topics.append(p[:72].rsplit(" ", 1)[0].strip() + "…")
    return topics


def _dedupe_topics(raw_topics: List[str], limit: int = MAX_TOPICS_PER_SUBJECT) -> List[Dict[str, Any]]:
    seen = set()
    out: List[Dict[str, Any]] = []
    for idx, t in enumerate(raw_topics):
        name = _clean_text(t)
        if not name or len(name) < 3:
            continue
        key = re.sub(r"[^a-z0-9]", "", name.lower())
        if len(key) < 3 or key in seen:
            continue
        seen.add(key)
        # Progressive difficulty heuristic across syllabus units
        ratio = idx / max(1, min(limit, len(raw_topics)))
        diff = 1 if ratio < 0.34 else (2 if ratio < 0.72 else 3)
        out.append(
            {
                "name": name[:80],
                "difficulty_level": diff,
                "prerequisites": "",
                "key_concepts": name[:120],
            }
        )
        if len(out) >= limit:
            break
    return out


def _detect_metadata(text: str) -> Dict[str, str]:
    """Best-effort detection of college/regulation hints from syllabus text."""
    head = "\n".join(text.splitlines()[:40])
    reg_match = re.search(r"\b(R[- ]?(?:16|18|19|20|21|22|23|24|25)|CBCS|NEP[- ]?2020)\b", head, re.IGNORECASE)
    regulation = reg_match.group(1).upper().replace(" ", "") if reg_match else ""
    college_hint = ""
    for line in head.splitlines():
        ln = _clean_text(line)
        if re.search(r"(university|institute\s+of\s+technology|college\s+of\s+engineering|nit\s+|iit\s+|iiit\s+)", ln, re.IGNORECASE):
            if 8 <= len(ln) <= 95:
                college_hint = ln
                break
    return {"regulation_hint": regulation, "college_hint": college_hint}


def parse_syllabus_text(text: str, default_subject_name: str = "Course Syllabus") -> Dict[str, Any]:
    """Parse raw syllabus text into structured subjects -> topics."""
    raw_lines = [_clean_text(ln) for ln in (text or "").splitlines()]
    lines = [ln for ln in raw_lines if ln]
    meta = _detect_metadata(text)

    subjects: List[Dict[str, Any]] = []
    current_subj: Optional[Dict[str, Any]] = None
    in_ignored_section = False
    unit_buffer: List[str] = []
    current_unit_title: Optional[str] = None

    def flush_unit() -> None:
        nonlocal current_unit_title, unit_buffer
        if not current_subj:
            current_unit_title = None
            unit_buffer = []
            return
        combined = " ".join(unit_buffer)
        if current_unit_title:
            title_clean = _clean_text(current_unit_title)
            if 4 <= len(title_clean) <= 72 and not NOISE_LINE_RE.match(title_clean):
                current_subj["_raw_topics"].append(title_clean)
            if combined:
                current_subj["_raw_topics"].extend(_split_topic_phrases(combined)[:4])
        elif combined:
            current_subj["_raw_topics"].extend(_split_topic_phrases(combined)[:4])
        current_unit_title = None
        unit_buffer = []

    def start_subject(code: str, name: str) -> None:
        nonlocal current_subj, in_ignored_section
        flush_unit()
        in_ignored_section = False
        code_clean = re.sub(r"[^A-Za-z0-9]", "", code or "").upper() or f"SUB{len(subjects) + 1}"
        name_clean = _clean_text(re.sub(r"\(.*?(?:credits?|l\s*-\s*t\s*-\s*p).*?\)", "", name or "", flags=re.IGNORECASE))
        if len(name_clean) < 3:
            name_clean = f"Subject {code_clean}"
        # Skip pure duplicates or labs if already maxed out
        for existing in subjects:
            if existing["code"] == code_clean:
                current_subj = existing
                return
        if len(subjects) >= MAX_SUBJECTS:
            return
        current_subj = {
            "code": code_clean,
            "short_name": _make_short_name(code_clean, name_clean),
            "name": name_clean[:95],
            "credits": 3 if "LAB" in name_clean.upper() else 4,
            "description": "",
            "_raw_topics": [],
        }
        subjects.append(current_subj)

    for ln in lines:
        # Check for new subject heading: line starts with course code
        code_match = COURSE_CODE_RE.match(ln)
        if code_match and _looks_like_course_code(code_match.group(1)):
            rest = _clean_text(ln[code_match.end():])
            # Ignore table-of-contents lines that are just numbers or credits
            if rest and len(rest) >= 4 and not re.match(r"^[\d.\s]+$", rest) and not re.match(r"^unit\b", rest, re.IGNORECASE):
                start_subject(code_match.group(1), rest)
                continue

        # Check for UNIT / MODULE headings
        unit_match = UNIT_HEADING_RE.match(ln)
        if unit_match:
            in_ignored_section = False
            if current_subj is None:
                start_subject("SUB101", default_subject_name)
            flush_unit()
            unit_num = unit_match.group(1).upper()
            unit_rest = _clean_text(unit_match.group(2))
            if unit_rest and len(unit_rest) <= 70:
                current_unit_title = f"Unit {unit_num}: {unit_rest}"
            elif unit_rest:
                # Heading plus inline content
                parts = re.split(r"[:;]", unit_rest, maxsplit=1)
                current_unit_title = f"Unit {unit_num}: {_clean_text(parts[0])[:58]}"
                if len(parts) > 1:
                    unit_buffer.append(parts[1])
            else:
                current_unit_title = f"Unit {unit_num}"
            continue

        # Ignore Textbook / Reference / Outcome sections
        if NOISE_LINE_RE.match(ln):
            flush_unit()
            in_ignored_section = True
            continue

        if in_ignored_section:
            continue

        # Accumulate topic lines inside an active unit
        if current_subj and current_unit_title is not None:
            if len(unit_buffer) < 12:
                unit_buffer.append(ln)
        elif current_subj and len(current_subj["_raw_topics"]) < 10 and not ln.isdigit():
            # Fallback for bulleted syllabus without explicit UNIT headers
            if any(sep in ln for sep in (";", "•", "·", "—")):
                current_subj["_raw_topics"].extend(_split_topic_phrases(ln)[:4])

    flush_unit()

    # Finalize subjects & ensure every subject has at least 1 editable topic
    final_subjects: List[Dict[str, Any]] = []
    for idx, s in enumerate(subjects):
        topics = _dedupe_topics(s.pop("_raw_topics", []))
        if not topics:
            # Skip table-of-contents ghost rows if we already have rich subjects
            if len(subjects) > 6 and idx >= 6:
                continue
            topics = [
                {"name": f"{s['name'][:50]} Fundamentals", "difficulty_level": 1, "prerequisites": "", "key_concepts": s["name"]},
                {"name": f"Core Concepts in {s['short_name']}", "difficulty_level": 2, "prerequisites": "", "key_concepts": s["name"]},
            ]
        s["topics"] = topics
        final_subjects.append(s)

    # Filter out obvious noise subjects if rich subjects exist
    with_real_topics = [s for s in final_subjects if len(s["topics"]) >= 2]
    if with_real_topics:
        final_subjects = with_real_topics[:MAX_SUBJECTS]

    return {
        "subjects": final_subjects,
        "meta": meta,
        "total_subjects": len(final_subjects),
        "total_topics": sum(len(s["topics"]) for s in final_subjects),
    }


def parse_syllabus_pdf(pdf_bytes: bytes, filename: str = "syllabus.pdf") -> Dict[str, Any]:
    """Full PDF -> structured syllabus extraction."""
    text, page_count, is_scanned = extract_text_from_pdf(pdf_bytes)
    if is_scanned:
        return {
            "subjects": [],
            "meta": {"regulation_hint": "", "college_hint": ""},
            "page_count": page_count,
            "is_scanned": True,
            "total_subjects": 0,
            "total_topics": 0,
            "warning": (
                "This PDF appears to be scanned/image-only with almost no selectable text. "
                "Please upload a text-based PDF, or paste your syllabus text below to review and edit."
            ),
        }

    default_name = re.sub(r"\.pdf$", "", filename or "Uploaded Syllabus", flags=re.IGNORECASE).replace("_", " ").replace("-", " ").strip()
    parsed = parse_syllabus_text(text, default_subject_name=default_name[:70] or "Course Syllabus")
    parsed["page_count"] = page_count
    parsed["is_scanned"] = False
    parsed["extracted_chars"] = len(text)
    if not parsed["subjects"]:
        parsed["warning"] = (
            "Could not automatically detect course codes or UNIT headers in this PDF. "
            "You can add your subjects and topics manually or paste the text cleanly below."
        )
    return parsed
