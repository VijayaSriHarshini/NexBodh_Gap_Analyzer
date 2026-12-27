"""YouTube lecture URL generator & resource populator for Nexbodh syllabus topics."""

from __future__ import annotations

import re
import sqlite3
from typing import Any, Dict, List
from urllib.parse import quote_plus

_UNIT_PREFIX_RE = re.compile(
    r"^\s*(?:unit|module|chapter|part)\s*[-–—:.]?\s*(?:[ivx]{1,4}|\d{1,2})\s*[-–—:.]?\s*",
    re.IGNORECASE,
)


def clean_topic_query(topic_name: str) -> str:
    """Strip noisy unit/module prefixes and punctuation for sharper YouTube lecture results."""
    t = _UNIT_PREFIX_RE.sub("", str(topic_name or "")).strip()
    t = re.sub(r"[;:|•·]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" -–—,.")
    return t or str(topic_name or "").strip()


def youtube_lecture_url(topic_name: str, subject_name: str = "", program: str = "") -> str:
    """Build a reliable, always-working YouTube lecture URL for any syllabus topic."""
    t_clean = clean_topic_query(topic_name)
    s_clean = re.sub(r"\s+", " ", str(subject_name or "")).strip()
    p_clean = str(program or "").strip()
    parts = [t_clean]
    if s_clean and s_clean.lower() not in t_clean.lower():
        parts.append(s_clean)
    if p_clean and p_clean.lower() not in ("admin", "general", "other"):
        parts.append(p_clean)
    parts.append("lecture tutorial")
    query = " ".join(p for p in parts if p).strip()
    return f"https://www.youtube.com/results?search_query={quote_plus(query)}"


def youtube_playlist_url(subject_name: str, program: str = "") -> str:
    """Build a reliable YouTube full-subject playlist search URL."""
    s_clean = re.sub(r"\s+", " ", str(subject_name or "")).strip()
    p_clean = str(program or "").strip()
    parts = [s_clean]
    if p_clean and p_clean.lower() not in ("admin", "general", "other"):
        parts.append(p_clean)
    parts.append("full course playlist lectures")
    return f"https://www.youtube.com/results?search_query={quote_plus(' '.join(p for p in parts if p))}"


def attach_youtube_urls_to_subjects(subjects: List[Dict[str, Any]], program: str = "") -> List[Dict[str, Any]]:
    """Attach `youtube_url` to every topic and `youtube_playlist_url` to every subject in-place."""
    for s in subjects or []:
        s_name = str(s.get("name") or s.get("code") or "")
        s["youtube_playlist_url"] = youtube_playlist_url(s_name, program)
        for t in s.get("topics") or []:
            t["youtube_url"] = youtube_lecture_url(str(t.get("name") or ""), s_name, program)
    return subjects


def populate_syllabus_resources(conn: sqlite3.Connection, syllabus_id: int, program: str = "") -> int:
    """Insert idempotent YouTube Lecture resources in SQLite for EVERY topic in a syllabus."""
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

    inserted = 0
    for r in rows:
        exists = conn.execute(
            "SELECT 1 FROM resources WHERE subject_id = ? AND topic_id = ? AND resource_type = 'Video' AND provider = 'YouTube' LIMIT 1",
            (r["subject_id"], r["topic_id"]),
        ).fetchone()
        if exists:
            continue
        diff_lvl = int(r["difficulty_level"] or 1)
        diff_label = "Foundational" if diff_lvl == 1 else ("Intermediate" if diff_lvl == 2 else "Advanced")
        url = youtube_lecture_url(r["topic_name"], r["subject_name"], program)
        conn.execute(
            """
            INSERT INTO resources (
                subject_id, topic_id, title, provider, resource_type,
                difficulty, duration_mins, url, tags, summary
            ) VALUES (?, ?, ?, 'YouTube', 'Video', ?, 30, ?, ?, ?)
            """,
            (
                int(r["subject_id"]),
                int(r["topic_id"]),
                f"{r['topic_name']} — YouTube Lecture",
                diff_label,
                url,
                f"{r['subject_short']}, YouTube, Lecture, {r['topic_name']}",
                f"Curated YouTube lecture videos covering {r['topic_name']} in {r['subject_name']}.",
            ),
        )
        inserted += 1
    return inserted
