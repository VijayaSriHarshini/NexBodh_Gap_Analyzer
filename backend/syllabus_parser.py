"""Pure-Python syllabus PDF and text parser for Nexbodh (v2).

Handles real-world Indian engineering university syllabus PDFs including:
- JNTUH / JNTUK / JNTUA / OU / Anna Univ / VTU / autonomous college PDFs
- Layout-aware table extraction (`pypdf` extraction_mode="layout")
- Multi-line headings (course code on line N, subject title on line N+1)
- Serial-numbered / pipe-separated course structure rows (`1. CS401PC Operating Systems`)
- Labeled headers (`Course Code: ...`, `Course Title: ...`, `Subject Name: ...`)
- Multi-semester booklets filtered to the student's selected Year & Semester
- Scheme/overview tables even without UNIT-I..V sections
"""

from __future__ import annotations

import io
import re
from typing import Any, Dict, List, Optional, Tuple

from pypdf import PdfReader

MAX_SUBJECTS = 14
MAX_TOPICS_PER_SUBJECT = 20

# Matches common Indian engineering course codes:
# CS401PC, 22CS401, R22CS301, 21CS51, BCS401, MA201BS, EC302, A60501, 18CS32, HS3151, etc.
COURSE_CODE_TOKEN = r"(?:R\d{2}[-_]?)?(?:[A-Z]{2,5}\s?-?\d{3,4}[A-Z]{0,3}|\d{2}[A-Z]{2,4}\d{2,3}[A-Z]{0,2}|[A-Z]\d{4,5})"
COURSE_CODE_RE = re.compile(rf"\b({COURSE_CODE_TOKEN})\b")
CODE_ONLY_LINE_RE = re.compile(rf"^\s*(?:\d+[.)]\s*|\|\s*)?({COURSE_CODE_TOKEN})\s*(?:\|.*)?$")
SERIAL_CODE_TITLE_RE = re.compile(
    rf"^\s*(?:\d+[.)]\s+|[IVX]+[.)]\s+|\|\s*)?({COURSE_CODE_TOKEN})\s*(?:[-–—:|]|\s{{2,}}|\s+)(.+)$"
)
LABELED_CODE_RE = re.compile(rf"^\s*(?:course|subject|paper)\s*code\s*[:=-]\s*({COURSE_CODE_TOKEN})\b", re.IGNORECASE)
LABELED_TITLE_RE = re.compile(r"^\s*(?:course|subject|paper)\s*(?:title|name)\s*[:=-]\s*(.+)$", re.IGNORECASE)

# Unit / Module headings: e.g., "UNIT - I", "UNIT-II:", "Unit 3", "MODULE 1 - Introduction"
UNIT_HEADING_RE = re.compile(
    r"^\s*(?:UNIT|MODULE|CHAPTER)\s*[-–—:]?\s*([IVX]{1,4}|\d{1,2})\s*[-–—:.]?\s*(.*)$",
    re.IGNORECASE,
)

# Noise lines that should NOT become subject names or topics
NOISE_LINE_RE = re.compile(
    r"^(?:text\s*books?|reference\s*books?|references|course\s*objectives?|course\s*outcomes?|"
    r"prerequisites?|co-?po|bloom|ltpc|l\s+t\s+p\s+c|l-t-p-c|credits?|page\s+\d+|"
    r"note\s*:|total\s*:|university|regulation|department\s+of|b\.?\s*tech|b\.?\s*e\.?|"
    r"scheme\s+of|syllabus|effective\s+from|academic\s+year|internal|external|mid\s+exam|"
    r"end\s+exam|suggested\s+readings?|web\s+references?|e-?resources?|nptel|swayam|mooc|"
    r"s\.?\s*no\.?|sl\.?\s*no\.?|teaching\s+scheme|examination\s+scheme|professional\s+elective|"
    r"open\s+elective|mandatory\s+course|audit\s+course|summer\s+internship|project\s+work|"
    r"seminar|induction|library|sports|nss|ncc)\b",
    re.IGNORECASE,
)

SHORT_STOP = {
    "AND", "OR", "OF", "IN", "TO", "THE", "FOR", "WITH", "ON", "AT", "BY",
    "AN", "A", "II", "III", "IV", "VI", "VII", "VIII", "UNIT", "MODULE",
    "LAB", "L", "T", "P", "C", "CO", "PO", "PSO", "R",
}

FALSE_CODE_PREFIXES = {
    "UNIT", "MOD", "SEM", "PAGE", "FIG", "TABLE", "REF", "ISBN", "HTTP",
    "CO", "PO", "PSO", "YEAR", "PART", "SEC", "ROOM", "CODE", "DATE",
    "NO", "SL", "SR", "MAX", "MIN", "CIE", "SEE", "MID", "END", "AUG",
    "SEP", "OCT", "NOV", "DEC", "JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL",
}

ROMAN_MAP = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII"}


def _clean_text(s: str) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    s = s.strip(" -–—:;,•·|*")
    return s


def _strip_ltpc_tail(name: str) -> str:
    """Strip trailing table credit columns like `3 1 0 4` or `(3-1-0-4)` or `30 70 100`."""
    cleaned = re.sub(r"\s*\([^)]*(?:credits?|l\s*[- ]\s*t\s*[- ]\s*p|ltpc)[^)]*\)\s*", " ", name, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+(?:\d+(?:\.\d+)?\s+){2,}\d+(?:\.\d+)?\s*$", "", cleaned)
    cleaned = re.sub(r"\s*\|\s*.*$", "", cleaned)
    cleaned = re.sub(r"\s+\d{1,2}\s*$", "", cleaned) if len(cleaned) > 12 else cleaned
    return _clean_text(cleaned)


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
    compact = re.sub(r"[\s\-_]", "", candidate or "").upper()
    if len(compact) < 5 or len(compact) > 12:
        return False
    if compact.isdigit() or not any(ch.isdigit() for ch in compact) or not any(ch.isalpha() for ch in compact):
        return False
    # Reject bare regulation tags like R22, R20, R2021
    if re.match(r"^R(?:16|17|18|19|20|21|22|23|24|25|20\d{2})$", compact):
        return False
    # Reject plain dates/years like 2024, MAR2026
    if re.match(r"^[A-Z]{3}20\d{2}$", compact) or re.match(r"^20\d{2}[A-Z]{0,2}$", compact):
        return False
    for pref in FALSE_CODE_PREFIXES:
        if compact.startswith(pref) and len(compact) <= len(pref) + 3:
            return False
    # Must contain at least 2 digits to avoid words like "UNIT1" or "CS1"
    if sum(ch.isdigit() for ch in compact) < 2:
        return False
    return True


def _looks_like_subject_title(line: str) -> bool:
    ln = _clean_text(line)
    if len(ln) < 4 or len(ln) > 95:
        return False
    if not any(ch.isalpha() for ch in ln):
        return False
    if NOISE_LINE_RE.match(ln) or UNIT_HEADING_RE.match(ln):
        return False
    if re.match(r"^[\d\s./\-|%]+$", ln):
        return False
    # Avoid long prose sentences with periods
    if ln.count(".") >= 2 or len(ln.split()) > 12:
        return False
    if re.search(r"^(?:to\s+(?:understand|learn|study|introduce|develop)|students\s+will|upon\s+completion)", ln, re.IGNORECASE):
        return False
    return True


def extract_text_from_pdf(pdf_bytes: bytes, max_pages: int = 80) -> Tuple[str, int, bool]:
    """Extract readable text from PDF bytes using layout mode when available."""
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
        page = reader.pages[idx]
        txt = ""
        try:
            txt = page.extract_text(extraction_mode="layout") or ""
        except Exception:
            try:
                txt = page.extract_text() or ""
            except Exception:
                txt = ""
        if not txt.strip():
            try:
                txt = page.extract_text() or ""
            except Exception:
                txt = ""
        if txt.strip():
            chunks.append(txt)

    full_text = "\n".join(chunks)
    is_scanned = len(full_text.strip()) < 60
    return full_text, total_pages, is_scanned


def _slice_for_year_sem(text: str, year: Optional[int], sem: Optional[int]) -> Tuple[str, bool]:
    """When a PDF is a multi-semester booklet, try isolating the requested Year & Sem section."""
    if not year or not sem or len(text) < 2500:
        return text, False

    overall_sem = (year - 1) * 2 + sem
    yr_rom = ROMAN_MAP.get(year, str(year))
    sem_rom = ROMAN_MAP.get(sem, str(sem))
    ov_rom = ROMAN_MAP.get(overall_sem, str(overall_sem))

    target_patterns = [
        rf"(?:year\s*[-:]?\s*(?:{year}|{yr_rom})\b|\b{year}(?:st|nd|rd|th)\s*year|\b{yr_rom}\s*year)[^\n]{{0,24}}(?:sem(?:ester)?\s*[-:]?\s*(?:{sem}|{sem_rom})\b|\b{sem}(?:st|nd)\s*sem|\b{sem_rom}\s*sem\b)",
        rf"\b(?:{year}|{yr_rom})\s*[-/]\s*(?:{sem}|{sem_rom})\b(?:\s*(?:sem|b\.?\s*tech|semester|course\s+structure))?",
        rf"\b(?:sem(?:ester)?\s*[-:]?\s*(?:{overall_sem}|{ov_rom})\b|\b(?:{overall_sem})(?:st|nd|rd|th)\s*sem(?:ester)?\b)",
    ]
    any_sem_re = re.compile(
        r"(?:^\s*(?:[IVX]{1,3}|[1-4])\s*(?:year|yr|st\s*year|nd\s*year|rd\s*year|th\s*year)[^\n]{0,30}(?:sem|semester)\b|"
        r"^\s*(?:[1-4]-[12]|I{1,3}V?\s*-\s*I{1,2})\s*(?:semester|sem|b\.?\s*tech|course\s+structure)?\s*$|"
        r"^\s*(?:sem(?:ester)?\s*[-:]?\s*(?:[IVX]{1,4}|[1-8]))\s*[-–—:.]?\s*$)",
        re.IGNORECASE | re.MULTILINE,
    )

    lines = text.splitlines()
    start_idx: Optional[int] = None
    target_res = [re.compile(p, re.IGNORECASE) for p in target_patterns]
    for i, ln in enumerate(lines):
        if any(r.search(ln) for r in target_res):
            if len(ln.strip()) <= 100:
                start_idx = i
                break

    if start_idx is None:
        return text, False

    end_idx = len(lines)
    for j in range(start_idx + 3, len(lines)):
        if any_sem_re.match(lines[j]) and not any(r.search(lines[j]) for r in target_res):
            end_idx = j
            break

    sliced = "\n".join(lines[start_idx:end_idx])
    if len(sliced.strip()) >= 80:
        return sliced, True
    return text, False


def _split_topic_phrases(text: str) -> List[str]:
    """Split a unit body into clean concise topic names."""
    cleaned = re.sub(r"[\u2022\u2023\u25e6\u2043\u2219•·●▪◦]", ";", text)
    cleaned = re.sub(r"\n+", " ", cleaned)
    parts = re.split(r"[;:\n]+", cleaned)
    topics: List[str] = []
    for part in parts:
        p = _clean_text(part)
        if not p or len(p) < 4:
            continue
        if NOISE_LINE_RE.match(p):
            break
        if len(p) > 75 and p.count(",") >= 2:
            for sp in p.split(","):
                sp_c = _clean_text(sp)
                if 4 <= len(sp_c) <= 72 and not NOISE_LINE_RE.match(sp_c):
                    topics.append(sp_c)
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
    head = "\n".join(text.splitlines()[:50])
    reg_match = re.search(
        r"\b(R[- ]?(?:16|18|19|20|21|22|23|24|25|2017|2021|2022|2023|2024)|CBCS|NEP[- ]?2020)\b",
        head,
        re.IGNORECASE,
    )
    regulation = reg_match.group(1).upper().replace(" ", "") if reg_match else ""
    college_hint = ""
    for line in head.splitlines():
        ln = _clean_text(line)
        if re.search(
            r"(university|institute\s+of\s+technology|college\s+of\s+engineering|"
            r"institute\s+of\s+mathematics|aimscs|nit\s+|iit\s+|iiit\s+)",
            ln,
            re.IGNORECASE,
        ):
            if 8 <= len(ln) <= 110:
                college_hint = ln
                break
    return {"regulation_hint": regulation, "college_hint": college_hint}


def parse_syllabus_text(
    text: str,
    default_subject_name: str = "Course Syllabus",
    year_of_study: Optional[int] = None,
    semester: Optional[int] = None,
) -> Dict[str, Any]:
    """Parse raw syllabus text into structured subjects -> topics."""
    meta = _detect_metadata(text)
    scoped_text, used_section_slice = _slice_for_year_sem(text, year_of_study, semester)

    def _run_parse(src_text: str) -> List[Dict[str, Any]]:
        raw_lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in (src_text or "").splitlines()]
        lines = [ln for ln in raw_lines if ln]

        subjects: List[Dict[str, Any]] = []
        current_subj: Optional[Dict[str, Any]] = None
        in_ignored_section = False
        unit_buffer: List[str] = []
        current_unit_title: Optional[str] = None
        pending_code: Optional[str] = None
        last_non_noise_title: Optional[str] = None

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
            nonlocal current_subj, in_ignored_section, pending_code
            flush_unit()
            in_ignored_section = False
            pending_code = None
            code_clean = re.sub(r"[^A-Za-z0-9]", "", code or "").upper() or f"SUB{len(subjects) + 1}"
            name_clean = _strip_ltpc_tail(name or "")
            if len(name_clean) < 3:
                return
            if re.match(r"^(?:unit|module|chapter|l\s*t\s*p|credits?|hours?|marks?|total)\b", name_clean, re.IGNORECASE):
                return
            for existing in subjects:
                if existing["code"] == code_clean or existing["name"].lower() == name_clean.lower():
                    current_subj = existing
                    return
            if len(subjects) >= MAX_SUBJECTS:
                return
            current_subj = {
                "code": code_clean[:16],
                "short_name": _make_short_name(code_clean, name_clean),
                "name": name_clean[:95],
                "credits": 3 if "LAB" in name_clean.upper() else 4,
                "description": "",
                "_raw_topics": [],
            }
            subjects.append(current_subj)

        i = 0
        while i < len(lines):
            ln = lines[i]
            i += 1

            # 1. Labeled Course Code / Title
            lbl_code = LABELED_CODE_RE.match(ln)
            if lbl_code and _looks_like_course_code(lbl_code.group(1)):
                pending_code = lbl_code.group(1)
                rest = _clean_text(ln[lbl_code.end():])
                if _looks_like_subject_title(rest):
                    start_subject(pending_code, rest)
                continue

            lbl_title = LABELED_TITLE_RE.match(ln)
            if lbl_title:
                title_val = _strip_ltpc_tail(lbl_title.group(1))
                if _looks_like_subject_title(title_val):
                    start_subject(pending_code or f"SUB{len(subjects) + 1:02d}", title_val)
                    continue

            # 2. If previous line was a standalone course code, pair it with this title line!
            if pending_code and _looks_like_subject_title(ln):
                start_subject(pending_code, ln)
                continue

            # 3. Line containing only a course code (wait for next line title)
            code_only = CODE_ONLY_LINE_RE.match(ln)
            if code_only and _looks_like_course_code(code_only.group(1)):
                pending_code = code_only.group(1)
                continue

            # 4. Serial / table / inline "CODE TITLE" line
            m_sct = SERIAL_CODE_TITLE_RE.match(ln)
            if m_sct and _looks_like_course_code(m_sct.group(1)):
                cand_title = _strip_ltpc_tail(m_sct.group(2))
                if _looks_like_subject_title(cand_title):
                    start_subject(m_sct.group(1), cand_title)
                    continue

            # 5. Embedded code anywhere in a pipe-delimited table row
            if "|" in ln:
                cells = [_clean_text(c) for c in ln.split("|") if _clean_text(c)]
                for ci, cell in enumerate(cells):
                    if _looks_like_course_code(cell) and ci + 1 < len(cells):
                        next_cell = _strip_ltpc_tail(cells[ci + 1])
                        if _looks_like_subject_title(next_cell):
                            start_subject(cell, next_cell)
                            break

            # 6. UNIT / MODULE headings
            unit_match = UNIT_HEADING_RE.match(ln)
            if unit_match:
                in_ignored_section = False
                if current_subj is None:
                    title_fallback = last_non_noise_title or default_subject_name
                    start_subject(f"SUB{len(subjects) + 1:02d}", title_fallback)
                flush_unit()
                unit_num = unit_match.group(1).upper()
                unit_rest = _clean_text(unit_match.group(2))
                if unit_rest and len(unit_rest) <= 70:
                    current_unit_title = f"Unit {unit_num}: {unit_rest}"
                elif unit_rest:
                    parts = re.split(r"[:;]", unit_rest, maxsplit=1)
                    current_unit_title = f"Unit {unit_num}: {_clean_text(parts[0])[:58]}"
                    if len(parts) > 1:
                        unit_buffer.append(parts[1])
                else:
                    current_unit_title = f"Unit {unit_num}"
                continue

            # 7. Track potential standalone title lines right before a UNIT-I block
            if _looks_like_subject_title(ln) and (ln.isupper() or len(ln.split()) <= 7):
                last_non_noise_title = _strip_ltpc_tail(ln)

            # 8. Ignore textbook/reference/outcome sections
            if NOISE_LINE_RE.match(ln):
                flush_unit()
                in_ignored_section = True
                continue

            if in_ignored_section:
                continue

            # 9. Accumulate topic lines inside an active unit
            if current_subj and current_unit_title is not None:
                if len(unit_buffer) < 12:
                    unit_buffer.append(ln)
            elif current_subj and len(current_subj["_raw_topics"]) < 10 and not ln.isdigit():
                if any(sep in ln for sep in (";", "•", "·", "—")):
                    current_subj["_raw_topics"].extend(_split_topic_phrases(ln)[:4])

        flush_unit()

        # Keep ALL valid subjects (including scheme/index table subjects!)
        final_subjects: List[Dict[str, Any]] = []
        for s in subjects:
            topics = _dedupe_topics(s.pop("_raw_topics", []))
            if not topics:
                topics = [
                    {"name": f"{s['name'][:50]} Fundamentals", "difficulty_level": 1, "prerequisites": "", "key_concepts": s["name"]},
                    {"name": f"Core Concepts in {s['short_name']}", "difficulty_level": 2, "prerequisites": "", "key_concepts": s["name"]},
                ]
            s["topics"] = topics
            final_subjects.append(s)
        return final_subjects[:MAX_SUBJECTS]

    final_subjects = _run_parse(scoped_text)
    if not final_subjects and used_section_slice:
        final_subjects = _run_parse(text)
        used_section_slice = False

    return {
        "subjects": final_subjects,
        "meta": meta,
        "used_section_slice": used_section_slice,
        "total_subjects": len(final_subjects),
        "total_topics": sum(len(s["topics"]) for s in final_subjects),
    }


def parse_syllabus_pdf(
    pdf_bytes: bytes,
    filename: str = "syllabus.pdf",
    year_of_study: Optional[int] = None,
    semester: Optional[int] = None,
) -> Dict[str, Any]:
    """Full PDF -> structured syllabus extraction with helpful diagnostics."""
    text, page_count, is_scanned = extract_text_from_pdf(pdf_bytes)
    preview = re.sub(r"\s+\n", "\n", (text or "")[:1200]).strip()
    if is_scanned:
        return {
            "subjects": [],
            "meta": {"regulation_hint": "", "college_hint": ""},
            "page_count": page_count,
            "is_scanned": True,
            "total_subjects": 0,
            "total_topics": 0,
            "text_preview": preview,
            "warning": (
                "This PDF appears to be scanned/image-only with almost no selectable text. "
                "Upload a text-based PDF, or paste your syllabus text / add subjects manually below."
            ),
        }

    default_name = (
        re.sub(r"\.pdf$", "", filename or "Uploaded Syllabus", flags=re.IGNORECASE)
        .replace("_", " ")
        .replace("-", " ")
        .strip()
    )
    parsed = parse_syllabus_text(
        text,
        default_subject_name=default_name[:70] or "Course Syllabus",
        year_of_study=year_of_study,
        semester=semester,
    )
    parsed["page_count"] = page_count
    parsed["is_scanned"] = False
    parsed["extracted_chars"] = len(text)
    parsed["text_preview"] = preview
    if not parsed["subjects"]:
        parsed["warning"] = (
            "We read text from the PDF, but could not automatically detect subject headings. "
            "Check the extracted preview or paste/add your subjects manually below."
        )
    return parsed
