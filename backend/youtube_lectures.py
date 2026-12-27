"""Topic lecture & multi-format learning resource generator for Nexbodh uploaded syllabi.

Generates and persists all 5 resource formats matching the Study Plan dropdown for every topic:
  1. Video Lecture      (YouTube)
  2. Interactive Lab    (Interactive simulator / visualizer / hands-on lab)
  3. Study Guide        (Concise web notes & revision guide)
  4. Practice Set       (Solved examples, MCQs & exam questions)
  5. Textbook Chapter   (NPTEL / standard textbook chapter & PDF notes)
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any, Dict, List, Tuple
from urllib.parse import quote_plus

_UNIT_PREFIX_RE = re.compile(
    r"^\s*(?:unit|module|chapter|part)\s*[-–—:.]?\s*(?:[ivx]{1,4}|\d{1,2})\s*[-–—:.]?\s*",
    re.IGNORECASE,
)

FORMAT_SPECS: List[Tuple[str, str, int, str]] = [
    ("Video Lecture", "YouTube", 30, "Watch curated YouTube lectures covering {t} in {s}."),
    ("Interactive Lab", "Interactive Lab", 25, "Hands-on visualizers, simulators, and guided labs for {t}."),
    ("Study Guide", "Study Guide / Notes", 20, "Concise revision notes, key concepts, and examples for {t}."),
    ("Practice Set", "Practice Problems", 25, "MCQs, solved problems, and exam questions on {t}."),
    ("Textbook Chapter", "Textbook / NPTEL", 35, "Reference textbook chapters, NPTEL handouts, and PDFs on {t}."),
]


def clean_topic_query(topic_name: str) -> str:
    """Strip noisy unit/module prefixes and punctuation for sharper search results."""
    t = _UNIT_PREFIX_RE.sub("", str(topic_name or "")).strip()
    t = re.sub(r"[;:|•·]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" -–—,.")
    return t or str(topic_name or "").strip()


def _base_query(topic_name: str, subject_name: str = "", program: str = "") -> str:
    t_clean = clean_topic_query(topic_name)
    s_clean = re.sub(r"\s+", " ", str(subject_name or "")).strip()
    p_clean = str(program or "").strip()
    parts = [t_clean]
    if s_clean and s_clean.lower() not in t_clean.lower():
        parts.append(s_clean)
    if p_clean and p_clean.lower() not in ("admin", "general", "other"):
        parts.append(p_clean)
    return " ".join(p for p in parts if p).strip()


def youtube_lecture_url(topic_name: str, subject_name: str = "", program: str = "") -> str:
    """Build a reliable, always-working YouTube lecture URL for any syllabus topic."""
    q = f"{_base_query(topic_name, subject_name, program)} lecture tutorial".strip()
    return f"https://www.youtube.com/results?search_query={quote_plus(q)}"


def youtube_playlist_url(subject_name: str, program: str = "") -> str:
    """Build a reliable YouTube full-subject playlist search URL."""
    s_clean = re.sub(r"\s+", " ", str(subject_name or "")).strip()
    p_clean = str(program or "").strip()
    parts = [s_clean]
    if p_clean and p_clean.lower() not in ("admin", "general", "other"):
        parts.append(p_clean)
    parts.append("full course playlist lectures")
    return f"https://www.youtube.com/results?search_query={quote_plus(' '.join(p for p in parts if p))}"


def build_topic_format_url(resource_type: str, topic_name: str, subject_name: str = "", program: str = "") -> str:
    """Return a clean, working URL tailored to one of the 5 Study Plan resource formats."""
    base = _base_query(topic_name, subject_name, program)
    rt = (resource_type or "").strip().lower()
    if rt in ("video lecture", "video"):
        return youtube_lecture_url(topic_name, subject_name, program)
    if rt == "interactive lab":
        return f"https://www.google.com/search?q={quote_plus(base + ' interactive simulator visualizer lab online')}"
    if rt == "study guide":
        return f"https://www.google.com/search?q={quote_plus(base + ' study notes summary examples')}"
    if rt == "practice set":
        return f"https://www.google.com/search?q={quote_plus(base + ' practice problems mcq quiz with answers')}"
    if rt == "textbook chapter":
        return f"https://www.google.com/search?q={quote_plus(base + ' textbook chapter pdf nptel')}"
    return youtube_lecture_url(topic_name, subject_name, program)


def attach_youtube_urls_to_subjects(subjects: List[Dict[str, Any]], program: str = "") -> List[Dict[str, Any]]:
    """Attach `youtube_url` to every topic and `youtube_playlist_url` to every subject in-place."""
    for s in subjects or []:
        s_name = str(s.get("name") or s.get("code") or "")
        s["youtube_playlist_url"] = youtube_playlist_url(s_name, program)
        for t in s.get("topics") or []:
            t["youtube_url"] = youtube_lecture_url(str(t.get("name") or ""), s_name, program)
    return subjects


def populate_syllabus_resources(conn: sqlite3.Connection, syllabus_id: int, program: str = "") -> int:
    """Idempotently ensure ALL 5 resource formats exist in SQLite for EVERY topic in a syllabus."""
    # Migrate any legacy 'Video' rows from v4.0 to canonical 'Video Lecture'
    conn.execute(
        """
        UPDATE resources
        SET resource_type = 'Video Lecture'
        WHERE resource_type = 'Video'
          AND subject_id IN (SELECT id FROM subjects WHERE syllabus_id = ?)
        """,
        (syllabus_id,),
    )

    rows = conn.execute(
        """
        SELECT t.id AS topic_id, t.name AS topic_name, t.difficulty_level,
               s.id AS subject_id, s.code AS subject_code, s.short_name AS subject_short,
               s.name AS subject_name
        FROM topics t
        JOIN subjects s ON t.subject_id = s.id
        WHERE s.syllabus_id = ?
        ORDER BY s.code, t.id
        """,
        (syllabus_id,),
    ).fetchall()

    existing_keys = {
        (int(er[0]), int(er[1]), str(er[2]))
        for er in conn.execute(
            """
            SELECT r.subject_id, r.topic_id, r.resource_type
            FROM resources r
            JOIN subjects s ON r.subject_id = s.id
            WHERE s.syllabus_id = ?
            """,
            (syllabus_id,),
        ).fetchall()
    }

    inserted = 0
    for r in rows:
        sub_id = int(r["subject_id"])
        tid = int(r["topic_id"])
        t_name = str(r["topic_name"])
        s_name = str(r["subject_name"])
        s_short = str(r["subject_short"])
        diff_lvl = int(r["difficulty_level"] or 1)
        diff_label = "Foundational" if diff_lvl == 1 else ("Intermediate" if diff_lvl == 2 else "Advanced")

        for rtype, provider, dur, summary_tpl in FORMAT_SPECS:
            if (sub_id, tid, rtype) in existing_keys:
                continue
            url = build_topic_format_url(rtype, t_name, s_name, program)
            title = (
                f"{t_name} — YouTube Lecture"
                if rtype == "Video Lecture"
                else f"{t_name} — {rtype}"
            )
            conn.execute(
                """
                INSERT INTO resources (
                    subject_id, topic_id, title, provider, resource_type,
                    difficulty, duration_mins, url, tags, summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sub_id,
                    tid,
                    title,
                    provider,
                    rtype,
                    diff_label,
                    dur,
                    url,
                    f"{s_short}, {rtype}, {provider}, {t_name}",
                    summary_tpl.format(t=t_name, s=s_name),
                ),
            )
            existing_keys.add((sub_id, tid, rtype))
            inserted += 1
    return inserted
