"""Persistent Google Cloud Firestore backing store for Nexbodh (pure stdlib REST).

Keeps SQLite (/tmp/nexbodh.db on Cloud Run) as a fast local relational engine for
scikit-learn and SQL joins while mirroring every student account, private syllabus,
subject, topic, score, practice log, checklist, and resource status to Firestore
Enterprise (`nexbodh-db`) so nothing is ever lost on Cloud Run redeploys or cold starts.

Disabled cleanly when `NEXBODH_FIRESTORE_PROJECT` is not set (local/offline dev).
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

from .database import db_session

USERS_COLLECTION = "nexbodh_users"
SESSIONS_COLLECTION = "nexbodh_sessions"
COLLEGES_COLLECTION = "nexbodh_colleges"
ADMIN_LOGS_COLLECTION = "nexbodh_admin_logs"
METADATA_TOKEN_URL = (
    "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"
)

_token_lock = threading.Lock()
_cached_token: str = ""
_token_expires_at: float = 0.0
_last_status: Dict[str, Any] = {"enabled": False, "mode": "sqlite_local", "hydrated_users": 0, "last_error": None}


def get_project_id() -> str:
    return os.environ.get("NEXBODH_FIRESTORE_PROJECT", "").strip()


def get_database_id() -> str:
    return os.environ.get("NEXBODH_FIRESTORE_DB", "nexbodh-db").strip() or "nexbodh-db"


def is_enabled() -> bool:
    return bool(get_project_id())


def get_status() -> Dict[str, Any]:
    return {
        "enabled": is_enabled(),
        "mode": "firestore" if is_enabled() else "sqlite_local",
        "database": get_database_id() if is_enabled() else None,
        "hydrated_users": _last_status.get("hydrated_users", 0),
        "last_error": _last_status.get("last_error"),
    }


def _base_docs_url() -> str:
    proj = get_project_id()
    db = get_database_id()
    return f"https://firestore.googleapis.com/v1/projects/{proj}/databases/{db}/documents"


def _doc_hash(value: str) -> str:
    return hashlib.sha256(value.strip().lower().encode("utf-8")).hexdigest()


def _get_access_token() -> str:
    global _cached_token, _token_expires_at
    now = time.time()
    with _token_lock:
        if _cached_token and now < _token_expires_at - 60:
            return _cached_token

        # 1. Explicit env token (optional override for ops/tests)
        env_tok = os.environ.get("NEXBODH_FIRESTORE_TOKEN", "").strip()
        if env_tok:
            _cached_token = env_tok
            _token_expires_at = now + 300
            return env_tok

        # 2. Cloud Run / GCE Metadata Server (default production path)
        try:
            req = urllib.request.Request(
                METADATA_TOKEN_URL,
                headers={"Metadata-Flavor": "Google"},
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                tok = data["access_token"]
                expires_in = int(data.get("expires_in", 1800))
                _cached_token = tok
                _token_expires_at = now + expires_in
                return tok
        except Exception:
            pass

        # 3. Local gcloud CLI fallback (only when running outside GCE/Cloud Run)
        try:
            tok = subprocess.check_output(
                ["gcloud", "auth", "print-access-token", "--quiet"],
                text=True,
                timeout=8,
            ).strip()
            if tok:
                _cached_token = tok
                _token_expires_at = now + 1500
                return tok
        except Exception as exc:
            raise RuntimeError(f"Could not obtain Firestore access token: {exc}") from exc

        raise RuntimeError("No Firestore credentials available.")


def _fs_request(method: str, path: str, body: Optional[Dict[str, Any]] = None, timeout: int = 10) -> Optional[Dict[str, Any]]:
    tok = _get_access_token()
    url = f"{_base_docs_url()}/{path.lstrip('/')}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {tok}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        err_text = e.read().decode("utf-8", errors="ignore")[:240]
        raise RuntimeError(f"Firestore {method} {path} failed ({e.code}): {err_text}") from e


def _export_student_snapshot(student_id: int) -> Optional[Dict[str, Any]]:
    """Serialize one student's complete private state using portable codes/names."""
    with db_session() as conn:
        st_row = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
        if not st_row:
            return None
        st = dict(st_row)
        # Skip locked internal ML baseline rows — those always come from seed_data.py
        if st.get("email", "").lower().endswith("@engcollege.edu") or st.get("email", "").lower() == "demo@nexbodh.app":
            return None

        syl_id = st.get("syllabus_id")
        syllabus_meta = None
        custom_subjects: List[Dict[str, Any]] = []
        if syl_id is not None:
            syl_row = conn.execute("SELECT * FROM syllabi WHERE id = ?", (syl_id,)).fetchone()
            if syl_row:
                syllabus_meta = {
                    "college_name": syl_row["college_name"],
                    "university_name": syl_row["university_name"],
                    "regulation": syl_row["regulation"],
                    "program": syl_row["program"] if "program" in syl_row.keys() else "B.Tech",
                    "department": syl_row["department"],
                    "year_of_study": syl_row["year_of_study"],
                    "semester": syl_row["semester"],
                    "source_type": syl_row["source_type"],
                    "source_url": syl_row["source_url"],
                    "source_filename": syl_row["source_filename"],
                    "confirmed_at": syl_row["confirmed_at"],
                }
            subj_rows = conn.execute(
                "SELECT * FROM subjects WHERE syllabus_id = ? ORDER BY code",
                (syl_id,),
            ).fetchall()
            for sr in subj_rows:
                t_rows = conn.execute(
                    "SELECT name, difficulty_level, prerequisites, key_concepts FROM topics WHERE subject_id = ? ORDER BY id",
                    (sr["id"],),
                ).fetchall()
                custom_subjects.append(
                    {
                        "code": sr["code"],
                        "short_name": sr["short_name"],
                        "name": sr["name"],
                        "department": sr["department"],
                        "credits": sr["credits"],
                        "description": sr["description"],
                        "topics": [dict(tr) for tr in t_rows],
                    }
                )

        scores = [
            dict(r)
            for r in conn.execute(
                """
                SELECT q.assessment_title, q.assessment_type, q.score, q.max_score,
                       q.percentage, q.time_spent_mins, q.attendance_at_quiz, q.taken_date,
                       q.created_at, s.code AS subject_code,
                       CASE WHEN s.syllabus_id IS NULL THEN 0 ELSE 1 END AS is_custom_subject,
                       t.name AS topic_name, t.difficulty_level AS topic_difficulty
                FROM quiz_scores q
                JOIN subjects s ON q.subject_id = s.id
                JOIN topics t ON q.topic_id = t.id
                WHERE q.student_id = ?
                ORDER BY q.id ASC
                """,
                (student_id,),
            ).fetchall()
        ]

        practice = [
            dict(r)
            for r in conn.execute(
                """
                SELECT ps.difficulty, ps.total_questions, ps.correct_answers, ps.percentage,
                       ps.time_spent_secs, ps.created_at, s.code AS subject_code,
                       CASE WHEN s.syllabus_id IS NULL THEN 0 ELSE 1 END AS is_custom_subject,
                       t.name AS topic_name
                FROM practice_sessions ps
                JOIN subjects s ON ps.subject_id = s.id
                JOIN topics t ON ps.topic_id = t.id
                WHERE ps.student_id = ?
                ORDER BY ps.id ASC
                """,
                (student_id,),
            ).fetchall()
        ]

        res_prog = [
            dict(r)
            for r in conn.execute(
                """
                SELECT rp.resource_id, rp.status, rp.updated_at, r.title AS resource_title, s.code AS subject_code
                FROM resource_progress rp
                JOIN resources r ON rp.resource_id = r.id
                JOIN subjects s ON r.subject_id = s.id
                WHERE rp.student_id = ?
                """,
                (student_id,),
            ).fetchall()
        ]

        checks = [
            dict(r)
            for r in conn.execute(
                """
                SELECT spc.completed, spc.updated_at, s.code AS subject_code,
                       CASE WHEN s.syllabus_id IS NULL THEN 0 ELSE 1 END AS is_custom_subject,
                       t.name AS topic_name
                FROM study_plan_checks spc
                JOIN topics t ON spc.topic_id = t.id
                JOIN subjects s ON t.subject_id = s.id
                WHERE spc.student_id = ?
                """,
                (student_id,),
            ).fetchall()
        ]

        daily_act = [
            dict(r)
            for r in conn.execute(
                """
                SELECT activity_date, actions_count, quizzes_count, practice_count,
                       notes_count, tutor_count, checklist_count, updated_at
                FROM daily_activity
                WHERE student_id = ?
                ORDER BY activity_date ASC
                """,
                (student_id,),
            ).fetchall()
        ]

        short_notes = [
            dict(r)
            for r in conn.execute(
                """
                SELECT subject_name, title, source_filename, source_type, language_mode,
                       notes_json, source_excerpt, created_at
                FROM short_notes
                WHERE student_id = ?
                ORDER BY id DESC
                LIMIT 60
                """,
                (student_id,),
            ).fetchall()
        ]

        tutor_msgs = [
            dict(r)
            for r in conn.execute(
                """
                SELECT role, message, subject_name, language_mode, created_at
                FROM tutor_messages
                WHERE student_id = ?
                ORDER BY id DESC
                LIMIT 120
                """,
                (student_id,),
            ).fetchall()
        ]
        tutor_msgs.reverse()

    return {
        "schema_version": 2,
        "student": {
            "roll_no": st["roll_no"],
            "name": st["name"],
            "email": st["email"],
            "password_hash": st["password_hash"],
            "program": st.get("program") or "B.Tech",
            "department": st["department"],
            "year_of_study": int(st.get("year_of_study") or 2),
            "semester": int(st["semester"]),
            "college_name": st.get("college_name") or "",
            "regulation": st.get("regulation") or "",
            "syllabus_confirmed": int(bool(st.get("syllabus_confirmed"))),
            "attendance_pct": float(st["attendance_pct"]),
            "target_score": float(st["target_score"]),
            "timeout_minutes": int(st.get("timeout_minutes") or 10),
            "created_at": st.get("created_at") or "",
        },
        "syllabus": syllabus_meta,
        "custom_subjects": custom_subjects,
        "scores": scores,
        "practice_sessions": practice,
        "resource_progress": res_prog,
        "study_plan_checks": checks,
        "daily_activity": daily_act,
        "short_notes": short_notes,
        "tutor_messages": tutor_msgs,
        "updated_at": time.time(),
    }


def _import_student_snapshot(snap: Dict[str, Any]) -> Optional[int]:
    """Upsert a student snapshot from Firestore into local SQLite cleanly."""
    st = snap.get("student") or {}
    email = (st.get("email") or "").strip().lower()
    if not email:
        return None

    with db_session() as conn:
        existing = conn.execute(
            "SELECT id, syllabus_id FROM students WHERE LOWER(email) = LOWER(?)",
            (email,),
        ).fetchone()

        if existing:
            sid = int(existing["id"])
            old_syl_id = existing["syllabus_id"]
            conn.execute(
                """
                UPDATE students
                SET roll_no = ?, name = ?, password_hash = ?, program = ?, department = ?,
                    year_of_study = ?, semester = ?, college_name = ?, regulation = ?,
                    syllabus_confirmed = ?, attendance_pct = ?, target_score = ?,
                    timeout_minutes = ?
                WHERE id = ?
                """,
                (
                    st["roll_no"], st["name"], st["password_hash"], st.get("program") or "B.Tech", st["department"],
                    int(st.get("year_of_study") or 2), int(st["semester"]),
                    st.get("college_name") or "", st.get("regulation") or "",
                    int(bool(st.get("syllabus_confirmed"))), float(st.get("attendance_pct", 80.0)),
                    float(st.get("target_score", 82.0)), int(st.get("timeout_minutes") or 10), sid,
                ),
            )
            # Clear child rows so snapshot is the authoritative state
            conn.execute("DELETE FROM quiz_scores WHERE student_id = ?", (sid,))
            conn.execute("DELETE FROM practice_sessions WHERE student_id = ?", (sid,))
            conn.execute("DELETE FROM resource_progress WHERE student_id = ?", (sid,))
            conn.execute("DELETE FROM study_plan_checks WHERE student_id = ?", (sid,))
            conn.execute("DELETE FROM daily_activity WHERE student_id = ?", (sid,))
            conn.execute("DELETE FROM short_notes WHERE student_id = ?", (sid,))
            conn.execute("DELETE FROM tutor_messages WHERE student_id = ?", (sid,))
            if old_syl_id is not None:
                conn.execute("UPDATE students SET syllabus_id = NULL WHERE id = ?", (sid,))
                conn.execute("DELETE FROM syllabi WHERE id = ? AND owner_student_id = ?", (old_syl_id, sid))
        else:
            # Handle rare roll_no collision safely
            roll_no = st["roll_no"]
            if conn.execute("SELECT 1 FROM students WHERE roll_no = ?", (roll_no,)).fetchone():
                roll_no = f"{roll_no}{int(time.time()) % 99}"
            cur = conn.execute(
                """
                INSERT INTO students (
                    roll_no, name, email, password_hash, program, department, year_of_study,
                    semester, college_name, regulation, syllabus_id, syllabus_confirmed,
                    attendance_pct, target_score, timeout_minutes, is_demo, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, 0, COALESCE(NULLIF(?, ''), datetime('now')))
                """,
                (
                    roll_no, st["name"], email, st["password_hash"], st.get("program") or "B.Tech", st["department"],
                    int(st.get("year_of_study") or 2), int(st["semester"]),
                    st.get("college_name") or "", st.get("regulation") or "",
                    int(bool(st.get("syllabus_confirmed"))), float(st.get("attendance_pct", 80.0)),
                    float(st.get("target_score", 82.0)), int(st.get("timeout_minutes") or 10),
                    st.get("created_at") or "",
                ),
            )
            sid = int(cur.lastrowid)

        # Rebuild private syllabus if present
        syl_meta = snap.get("syllabus")
        custom_subjects = snap.get("custom_subjects") or []
        new_syl_id: Optional[int] = None
        custom_map: Dict[tuple, tuple] = {}

        if syl_meta or custom_subjects:
            sm = syl_meta or {}
            scur = conn.execute(
                """
                INSERT INTO syllabi (
                    owner_student_id, college_name, university_name, regulation,
                    program, department, year_of_study, semester, source_type, source_url,
                    source_filename, confirmed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sid, sm.get("college_name", ""), sm.get("university_name", ""),
                    sm.get("regulation", ""), sm.get("program") or st.get("program") or "B.Tech",
                    sm.get("department", st["department"]),
                    int(sm.get("year_of_study") or st.get("year_of_study") or 2),
                    int(sm.get("semester") or st["semester"]),
                    sm.get("source_type", "manual"), sm.get("source_url", ""),
                    sm.get("source_filename", ""), sm.get("confirmed_at"),
                ),
            )
            new_syl_id = int(scur.lastrowid)
            conn.execute("UPDATE students SET syllabus_id = ? WHERE id = ?", (new_syl_id, sid))

            for cs in custom_subjects:
                sub_cur = conn.execute(
                    """
                    INSERT INTO subjects (syllabus_id, code, short_name, name, department, credits, description)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_syl_id, cs["code"], cs["short_name"], cs["name"],
                        cs.get("department", st["department"]), int(cs.get("credits", 4)),
                        cs.get("description", ""),
                    ),
                )
                sub_id = int(sub_cur.lastrowid)
                for tp in cs.get("topics") or []:
                    t_cur = conn.execute(
                        """
                        INSERT OR IGNORE INTO topics (subject_id, name, difficulty_level, prerequisites, key_concepts)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            sub_id, tp["name"], int(tp.get("difficulty_level", 2)),
                            tp.get("prerequisites", ""), tp.get("key_concepts", tp["name"]),
                        ),
                    )
                    t_row = conn.execute(
                        "SELECT id FROM topics WHERE subject_id = ? AND name = ?",
                        (sub_id, tp["name"]),
                    ).fetchone()
                    if t_row:
                        custom_map[(cs["code"].upper(), tp["name"].lower())] = (sub_id, int(t_row["id"]))

            from . import youtube_lectures
            youtube_lectures.populate_syllabus_resources(conn, new_syl_id, sm.get("program") or st.get("program") or "")

        # Lookup built-in default subjects/topics map
        default_subjs = {
            r["code"].upper(): int(r["id"])
            for r in conn.execute("SELECT id, code FROM subjects WHERE syllabus_id IS NULL").fetchall()
        }
        default_topics: Dict[tuple, int] = {}
        for r in conn.execute(
            "SELECT t.id, t.name, s.code FROM topics t JOIN subjects s ON t.subject_id = s.id WHERE s.syllabus_id IS NULL"
        ).fetchall():
            default_topics[(r["code"].upper(), r["name"].lower())] = int(r["id"])

        def resolve_subj_topic(code: str, tname: str, is_custom: int, diff: int = 2) -> Optional[tuple]:
            ck = (code or "").upper()
            tk = (tname or "").lower()
            if is_custom and new_syl_id is not None:
                found = custom_map.get((ck, tk))
                if found:
                    return found
                sub_row = conn.execute(
                    "SELECT id FROM subjects WHERE syllabus_id = ? AND UPPER(code) = ?",
                    (new_syl_id, ck),
                ).fetchone()
                if sub_row:
                    t_cur = conn.execute(
                        "INSERT INTO topics (subject_id, name, difficulty_level, prerequisites, key_concepts) VALUES (?, ?, ?, '', ?)",
                        (int(sub_row["id"]), tname, diff, tname),
                    )
                    pair = (int(sub_row["id"]), int(t_cur.lastrowid))
                    custom_map[(ck, tk)] = pair
                    return pair
            sub_id = default_subjs.get(ck)
            if sub_id is None:
                return None
            tid = default_topics.get((ck, tk))
            if tid is None:
                first = conn.execute("SELECT id FROM topics WHERE subject_id = ? LIMIT 1", (sub_id,)).fetchone()
                if not first:
                    return None
                tid = int(first["id"])
            return (sub_id, tid)

        # Restore quiz scores
        for q in snap.get("scores") or []:
            pair = resolve_subj_topic(
                q.get("subject_code", ""), q.get("topic_name", ""),
                int(q.get("is_custom_subject") or 0), int(q.get("topic_difficulty") or 2),
            )
            if not pair:
                continue
            conn.execute(
                """
                INSERT INTO quiz_scores (
                    student_id, subject_id, topic_id, assessment_title, assessment_type,
                    score, max_score, percentage, time_spent_mins, attendance_at_quiz, taken_date, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE(NULLIF(?, ''), datetime('now')))
                """,
                (
                    sid, pair[0], pair[1], q["assessment_title"], q.get("assessment_type", "Quiz"),
                    float(q["score"]), float(q["max_score"]), float(q["percentage"]),
                    float(q.get("time_spent_mins", 20.0)), float(q.get("attendance_at_quiz", 80.0)),
                    q["taken_date"], q.get("created_at") or "",
                ),
            )

        # Restore practice sessions
        for ps in snap.get("practice_sessions") or []:
            pair = resolve_subj_topic(ps.get("subject_code", ""), ps.get("topic_name", ""), int(ps.get("is_custom_subject") or 0))
            if not pair:
                continue
            conn.execute(
                """
                INSERT INTO practice_sessions (
                    student_id, subject_id, topic_id, difficulty, total_questions,
                    correct_answers, percentage, time_spent_secs, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, COALESCE(NULLIF(?, ''), datetime('now')))
                """,
                (
                    sid, pair[0], pair[1], ps.get("difficulty", "Adaptive"),
                    int(ps["total_questions"]), int(ps["correct_answers"]),
                    float(ps["percentage"]), int(ps.get("time_spent_secs", 0)),
                    ps.get("created_at") or "",
                ),
            )

        # Restore resource progress
        for rp in snap.get("resource_progress") or []:
            rid = rp.get("resource_id")
            if not rid:
                continue
            exists_r = conn.execute("SELECT 1 FROM resources WHERE id = ?", (rid,)).fetchone()
            if not exists_r and rp.get("resource_title"):
                alt = conn.execute("SELECT id FROM resources WHERE title = ? LIMIT 1", (rp["resource_title"],)).fetchone()
                rid = int(alt["id"]) if alt else None
            if rid:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO resource_progress (student_id, resource_id, status, updated_at)
                    VALUES (?, ?, ?, COALESCE(NULLIF(?, ''), datetime('now')))
                    """,
                    (sid, int(rid), rp["status"], rp.get("updated_at") or ""),
                )

        # Restore study plan checklist
        for chk in snap.get("study_plan_checks") or []:
            pair = resolve_subj_topic(chk.get("subject_code", ""), chk.get("topic_name", ""), int(chk.get("is_custom_subject") or 0))
            if not pair:
                continue
            conn.execute(
                """
                INSERT OR REPLACE INTO study_plan_checks (student_id, topic_id, completed, updated_at)
                VALUES (?, ?, ?, COALESCE(NULLIF(?, ''), datetime('now')))
                """,
                (sid, pair[1], int(bool(chk.get("completed"))), chk.get("updated_at") or ""),
            )

        # Restore daily learning streak buckets
        for da in snap.get("daily_activity") or []:
            d_str = da.get("activity_date")
            if not d_str:
                continue
            conn.execute(
                """
                INSERT OR REPLACE INTO daily_activity (
                    student_id, activity_date, actions_count, quizzes_count, practice_count,
                    notes_count, tutor_count, checklist_count, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, COALESCE(NULLIF(?, ''), datetime('now')))
                """,
                (
                    sid, d_str, int(da.get("actions_count", 0)), int(da.get("quizzes_count", 0)),
                    int(da.get("practice_count", 0)), int(da.get("notes_count", 0)),
                    int(da.get("tutor_count", 0)), int(da.get("checklist_count", 0)),
                    da.get("updated_at") or "",
                ),
            )

        # Restore AI short notes (preserve newest-first ordering by inserting reversed)
        for nt in reversed(snap.get("short_notes") or []):
            conn.execute(
                """
                INSERT INTO short_notes (
                    student_id, subject_name, title, source_filename, source_type,
                    language_mode, notes_json, source_excerpt, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, COALESCE(NULLIF(?, ''), datetime('now')))
                """,
                (
                    sid, nt.get("subject_name", "General"), nt.get("title", "Untitled Notes"),
                    nt.get("source_filename", ""), nt.get("source_type", "pdf"),
                    nt.get("language_mode", "english"), nt.get("notes_json", "{}"),
                    nt.get("source_excerpt", ""), nt.get("created_at") or "",
                ),
            )

        # Restore AI tutor messages
        for tm in snap.get("tutor_messages") or []:
            role = tm.get("role")
            if role not in ("user", "assistant"):
                continue
            conn.execute(
                """
                INSERT INTO tutor_messages (student_id, role, message, subject_name, language_mode, created_at)
                VALUES (?, ?, ?, ?, ?, COALESCE(NULLIF(?, ''), datetime('now')))
                """,
                (
                    sid, role, tm.get("message", ""), tm.get("subject_name", ""),
                    tm.get("language_mode", "auto"), tm.get("created_at") or "",
                ),
            )
    return sid


def sync_student(student_id: int) -> bool:
    """Persist one student's complete state to Firestore immediately."""
    if not is_enabled():
        return False
    try:
        snap = _export_student_snapshot(student_id)
        if not snap:
            return False
        email = snap["student"]["email"]
        doc_id = _doc_hash(email)
        payload = json.dumps(snap, separators=(",", ":"))
        # Respect Firestore's hard 1 MiB document ceiling by trimming oldest excerpts/messages only if needed
        if len(payload.encode("utf-8")) > 900_000:
            for nt in snap.get("short_notes") or []:
                nt["source_excerpt"] = (nt.get("source_excerpt") or "")[:400]
            payload = json.dumps(snap, separators=(",", ":"))
        while len(payload.encode("utf-8")) > 900_000 and len(snap.get("tutor_messages") or []) > 20:
            snap["tutor_messages"] = snap["tutor_messages"][10:]
            payload = json.dumps(snap, separators=(",", ":"))
        while len(payload.encode("utf-8")) > 900_000 and len(snap.get("short_notes") or []) > 5:
            snap["short_notes"].pop()
            payload = json.dumps(snap, separators=(",", ":"))
        body = {
            "fields": {
                "email_hash": {"stringValue": doc_id},
                "payload_json": {"stringValue": payload},
                "updated_at": {"doubleValue": float(snap["updated_at"])},
            }
        }
        _fs_request("PATCH", f"{USERS_COLLECTION}/{doc_id}", body=body)
        _last_status["last_error"] = None
        return True
    except Exception as exc:
        _last_status["last_error"] = str(exc)
        return False


def delete_student_by_email(email: str) -> bool:
    """Permanently delete a student's Firestore document."""
    if not is_enabled() or not email:
        return False
    try:
        doc_id = _doc_hash(email)
        _fs_request("DELETE", f"{USERS_COLLECTION}/{doc_id}")
        _last_status["last_error"] = None
        return True
    except Exception as exc:
        _last_status["last_error"] = str(exc)
        return False


def hydrate_user_by_email(email: str) -> Optional[int]:
    """Fetch a single user document from Firestore by email and load into SQLite."""
    if not is_enabled() or not email:
        return None
    try:
        doc_id = _doc_hash(email)
        doc = _fs_request("GET", f"{USERS_COLLECTION}/{doc_id}")
        if not doc:
            return None
        raw = ((doc.get("fields") or {}).get("payload_json") or {}).get("stringValue")
        if not raw:
            return None
        snap = json.loads(raw)
        return _import_student_snapshot(snap)
    except Exception as exc:
        _last_status["last_error"] = str(exc)
        return None


def hydrate_all_from_firestore() -> int:
    """Load all persisted student accounts & private syllabi from Firestore at startup."""
    if not is_enabled():
        return 0
    loaded = 0
    page_token: Optional[str] = None
    try:
        while True:
            path = f"{USERS_COLLECTION}?pageSize=100"
            if page_token:
                path += f"&pageToken={urllib.parse.quote(page_token)}"
            resp = _fs_request("GET", path, timeout=15)
            if not resp:
                break
            for doc in resp.get("documents") or []:
                raw = ((doc.get("fields") or {}).get("payload_json") or {}).get("stringValue")
                if not raw:
                    continue
                try:
                    snap = json.loads(raw)
                    if _import_student_snapshot(snap) is not None:
                        loaded += 1
                except Exception:
                    continue
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
        _last_status["hydrated_users"] = loaded
        _last_status["last_error"] = None
    except Exception as exc:
        _last_status["last_error"] = str(exc)
    hydrate_college_catalog()
    hydrate_admin_logs()
    return loaded


def save_college_catalog_entry(entry: Dict[str, Any]) -> bool:
    """Persist a community-added college & syllabus template (no personal student data)."""
    if not is_enabled():
        return False
    try:
        key = entry["catalog_key"]
        doc_id = _doc_hash(key)
        body = {
            "fields": {
                "catalog_key": {"stringValue": key},
                "payload_json": {"stringValue": json.dumps(entry, separators=(",", ":"))},
                "updated_at": {"doubleValue": float(time.time())},
            }
        }
        _fs_request("PATCH", f"{COLLEGES_COLLECTION}/{doc_id}", body=body, timeout=8)
        return True
    except Exception as exc:
        _last_status["last_error"] = str(exc)
        return False


def hydrate_college_catalog() -> int:
    """Load all community-added colleges and syllabus templates from Firestore into SQLite."""
    if not is_enabled():
        return 0
    loaded = 0
    page_token: Optional[str] = None
    try:
        while True:
            path = f"{COLLEGES_COLLECTION}?pageSize=100"
            if page_token:
                path += f"&pageToken={urllib.parse.quote(page_token)}"
            resp = _fs_request("GET", path, timeout=12)
            if not resp:
                break
            for doc in resp.get("documents") or []:
                raw = ((doc.get("fields") or {}).get("payload_json") or {}).get("stringValue")
                if not raw:
                    continue
                try:
                    entry = json.loads(raw)
                    with db_session() as conn:
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO college_catalog (
                                catalog_key, college_name, affiliating_university, regulation,
                                program, department, year_of_study, semester, source_filename,
                                subjects_json, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                            """,
                            (
                                entry["catalog_key"],
                                entry["college_name"],
                                entry.get("affiliating_university", ""),
                                entry.get("regulation", ""),
                                entry.get("program", "B.Tech"),
                                entry.get("department", "CSE"),
                                int(entry.get("year_of_study", 2)),
                                int(entry.get("semester", 1)),
                                entry.get("source_filename", ""),
                                json.dumps(entry.get("subjects", [])),
                            ),
                        )
                    loaded += 1
                except Exception:
                    continue
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
    except Exception as exc:
        _last_status["last_error"] = str(exc)
    return loaded


def save_admin_log(entry: Dict[str, Any]) -> bool:
    """Persist an admin audit log event to Firestore so logs survive Cloud Run restarts."""
    if not is_enabled():
        return False
    try:
        ts = float(entry.get("created_ts") or time.time())
        doc_id = f"{int(ts * 1000)}_{_doc_hash(entry.get('user_email', '') + entry.get('event_type', '') + str(ts))[:10]}"
        body = {
            "fields": {
                "event_type": {"stringValue": str(entry.get("event_type") or "")},
                "created_ts": {"doubleValue": ts},
                "payload_json": {"stringValue": json.dumps(entry, separators=(",", ":"))},
            }
        }
        _fs_request("PATCH", f"{ADMIN_LOGS_COLLECTION}/{doc_id}", body=body, timeout=5)
        return True
    except Exception as exc:
        _last_status["last_error"] = str(exc)
        return False


def hydrate_admin_logs(limit: int = 300) -> int:
    """Load persisted admin activity logs from Firestore into SQLite on startup."""
    if not is_enabled():
        return 0
    loaded = 0
    try:
        resp = _fs_request("GET", f"{ADMIN_LOGS_COLLECTION}?pageSize={min(300, max(50, limit))}", timeout=12)
        if not resp:
            return 0
        entries: List[Dict[str, Any]] = []
        for doc in resp.get("documents") or []:
            raw = ((doc.get("fields") or {}).get("payload_json") or {}).get("stringValue")
            if not raw:
                continue
            try:
                entries.append(json.loads(raw))
            except Exception:
                continue
        entries.sort(key=lambda e: float(e.get("created_ts") or 0))
        with db_session() as conn:
            for e in entries:
                ts = float(e.get("created_ts") or 0)
                email = str(e.get("user_email") or "").lower()
                ev = str(e.get("event_type") or "")
                exists = conn.execute(
                    "SELECT 1 FROM activity_logs WHERE ABS(created_ts - ?) < 0.001 AND user_email = ? AND event_type = ?",
                    (ts, email, ev),
                ).fetchone()
                if exists:
                    continue
                st_row = conn.execute("SELECT id FROM students WHERE LOWER(email) = ?", (email,)).fetchone() if email else None
                sid = int(st_row["id"]) if st_row else None
                conn.execute(
                    """
                    INSERT INTO activity_logs (
                        student_id, user_email, user_name, event_type, summary,
                        metadata_json, created_at_ist, created_ts
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sid, email, str(e.get("user_name") or ""), ev,
                        str(e.get("summary") or "")[:400],
                        json.dumps(e.get("metadata") or {}, separators=(",", ":")),
                        str(e.get("created_at_ist") or ""), ts,
                    ),
                )
                loaded += 1
    except Exception as exc:
        _last_status["last_error"] = str(exc)
    return loaded


def save_session(
    token: str,
    student_email: str,
    created_at: float,
    last_activity_at: float,
    timeout_seconds: int,
    expires_at: float,
    remember_me: bool = False,
) -> None:
    if not is_enabled() or not token or not student_email:
        return
    try:
        tid = _doc_hash(token)
        body = {
            "fields": {
                "student_email": {"stringValue": student_email.strip().lower()},
                "created_at": {"doubleValue": float(created_at)},
                "last_activity_at": {"doubleValue": float(last_activity_at)},
                "timeout_seconds": {"integerValue": str(int(timeout_seconds))},
                "expires_at": {"doubleValue": float(expires_at)},
                "remember_me": {"booleanValue": bool(remember_me)},
            }
        }
        _fs_request("PATCH", f"{SESSIONS_COLLECTION}/{tid}", body=body, timeout=5)
    except Exception as exc:
        _last_status["last_error"] = str(exc)


def delete_session(token: str) -> None:
    if not is_enabled() or not token:
        return
    try:
        tid = _doc_hash(token)
        _fs_request("DELETE", f"{SESSIONS_COLLECTION}/{tid}", timeout=5)
    except Exception:
        pass


def restore_session_if_valid(token: str) -> bool:
    """Restore an active session from Firestore into SQLite after a cold restart."""
    if not is_enabled() or not token:
        return False
    try:
        tid = _doc_hash(token)
        doc = _fs_request("GET", f"{SESSIONS_COLLECTION}/{tid}", timeout=5)
        if not doc:
            return False
        fields = doc.get("fields") or {}
        expires_at = float((fields.get("expires_at") or {}).get("doubleValue") or 0.0)
        if time.time() >= expires_at:
            delete_session(token)
            return False
        email = (fields.get("student_email") or {}).get("stringValue") or ""
        if not email:
            return False
        with db_session() as conn:
            row = conn.execute("SELECT id FROM students WHERE LOWER(email) = LOWER(?)", (email,)).fetchone()
        if not row:
            sid = hydrate_user_by_email(email)
            if not sid:
                return False
        else:
            sid = int(row["id"])
        created_at = float((fields.get("created_at") or {}).get("doubleValue") or time.time())
        last_activity_at = float((fields.get("last_activity_at") or {}).get("doubleValue") or time.time())
        timeout_seconds = int((fields.get("timeout_seconds") or {}).get("integerValue") or 600)
        remember_field = fields.get("remember_me")
        if remember_field is not None and "booleanValue" in remember_field:
            remember_me = 1 if remember_field["booleanValue"] else 0
        else:
            remember_me = 1 if timeout_seconds >= 86400 else 0
        with db_session() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO sessions (token, student_id, created_at, last_activity_at, timeout_seconds, expires_at, remember_me)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (token, sid, created_at, last_activity_at, timeout_seconds, expires_at, remember_me),
            )
        return True
    except Exception:
        return False
