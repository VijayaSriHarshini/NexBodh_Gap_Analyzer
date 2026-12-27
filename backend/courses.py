"""Multi-course program & specialization catalog for Nexbodh (B.Tech, BCA, BBA, B.Com, MCA)."""

from __future__ import annotations

from typing import Any, Dict, List

COURSE_CATALOG: List[Dict[str, Any]] = [
    {
        "code": "B.Tech",
        "label": "B.Tech / B.E. (Engineering)",
        "degree_type": "UG",
        "max_years": 4,
        "semesters_per_year": 2,
        "specializations": [
            {"value": "CSE", "label": "CSE"},
            {"value": "IT", "label": "IT"},
            {"value": "ECE", "label": "ECE"},
            {"value": "AI-DS", "label": "AI & Data Science (AI-DS)"},
            {"value": "CSM", "label": "CSE - AI & ML (CSM)"},
            {"value": "CSD", "label": "CSE - Data Science (CSD)"},
            {"value": "CS-CYBER", "label": "CSE - Cyber Security"},
            {"value": "EEE", "label": "EEE"},
            {"value": "MECH", "label": "Mechanical (MECH)"},
            {"value": "CIVIL", "label": "Civil (CIVIL)"},
            {"value": "OTHER", "label": "Other"},
        ],
    },
    {
        "code": "BCA",
        "label": "BCA (Computer Applications)",
        "degree_type": "UG",
        "max_years": 3,
        "semesters_per_year": 2,
        "specializations": [
            {"value": "BCA-GEN", "label": "General"},
            {"value": "BCA-AI", "label": "AI & Machine Learning"},
            {"value": "BCA-DS", "label": "Data Science"},
            {"value": "BCA-CLOUD", "label": "Cloud Computing"},
            {"value": "BCA-CYBER", "label": "Cyber Security"},
        ],
    },
    {
        "code": "BBA",
        "label": "BBA (Business Administration)",
        "degree_type": "UG",
        "max_years": 3,
        "semesters_per_year": 2,
        "specializations": [
            {"value": "BBA-GEN", "label": "General"},
            {"value": "BBA-FIN", "label": "Finance"},
            {"value": "BBA-MKT", "label": "Marketing"},
            {"value": "BBA-HR", "label": "Human Resources (HR)"},
            {"value": "BBA-BA", "label": "Business Analytics"},
            {"value": "BBA-DM", "label": "Digital Marketing"},
        ],
    },
    {
        "code": "B.Com",
        "label": "B.Com (Commerce)",
        "degree_type": "UG",
        "max_years": 3,
        "semesters_per_year": 2,
        "specializations": [
            {"value": "BCOM-GEN", "label": "General"},
            {"value": "BCOM-COMP", "label": "Computer Applications"},
            {"value": "BCOM-AF", "label": "Accounting & Finance"},
            {"value": "BCOM-HONS", "label": "Honors"},
            {"value": "BCOM-BA", "label": "Business Analytics"},
        ],
    },
    {
        "code": "MCA",
        "label": "MCA (Master of Computer Applications)",
        "degree_type": "PG",
        "max_years": 2,
        "semesters_per_year": 2,
        "specializations": [
            {"value": "MCA-GEN", "label": "General"},
            {"value": "MCA-AI", "label": "AI & Machine Learning"},
            {"value": "MCA-DS", "label": "Data Science"},
            {"value": "MCA-CLOUD", "label": "Cloud & DevOps"},
        ],
    },
]

PROGRAM_MAP: Dict[str, Dict[str, Any]] = {p["code"].lower(): p for p in COURSE_CATALOG}

ALIASES: Dict[str, str] = {
    "btech": "B.Tech",
    "b.tech": "B.Tech",
    "b.e": "B.Tech",
    "be": "B.Tech",
    "b.e.": "B.Tech",
    "engineering": "B.Tech",
    "bca": "BCA",
    "bba": "BBA",
    "bcom": "B.Com",
    "b.com": "B.Com",
    "b.com.": "B.Com",
    "mca": "MCA",
}


def normalize_program(raw: str | None) -> str:
    """Normalize user-supplied program string to canonical catalog code."""
    s = (raw or "").strip()
    if not s:
        return "B.Tech"
    low = s.lower()
    if low in ALIASES:
        return ALIASES[low]
    compact = low.replace(" ", "").replace("-", "")
    if compact in ALIASES:
        return ALIASES[compact]
    if low in PROGRAM_MAP:
        return PROGRAM_MAP[low]["code"]
    return "B.Tech"


def get_program_info(program: str | None) -> Dict[str, Any]:
    canon = normalize_program(program)
    return PROGRAM_MAP.get(canon.lower(), COURSE_CATALOG[0])


def get_max_years(program: str | None) -> int:
    return int(get_program_info(program)["max_years"])


def clamp_year(program: str | None, year: int) -> int:
    max_y = get_max_years(program)
    return max(1, min(max_y, int(year or 1)))


def get_catalog_payload() -> Dict[str, Any]:
    return {
        "programs": COURSE_CATALOG,
        "default_program": "B.Tech",
    }
