"""FastAPI application for Edvanta: Private Student Learning Gap Analyzer."""

from __future__ import annotations

import csv
import io
import os
import random
import sqlite3
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .auth import (
    SESSION_TIMEOUT_MINUTES,
    cleanup_expired_sessions,
    create_session,
    hash_password,
    require_auth,
    require_auth_no_touch,
    revoke_session,
    sanitize_student,
    verify_password,
)
from .database import db_session, init_db
from .ml_engine import ml_engine
from .question_generator import generate_practice_quiz
from .seed_data import seed_database

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    seed_database(force=False)
    cleanup_expired_sessions()
    ml_engine.train()
    yield


app = FastAPI(
    title="Edvanta API",
    description="Private, Open-Access Student Learning Gap Analyzer with Fixed 2-Min Auto-Timeout",
    version="3.1.0",
    lifespan=lifespan,
)

raw_origins = os.environ.get("CORS_ORIGINS", "*").strip()
cors_origins = ["*"] if raw_origins == "*" else [o.strip() for o in raw_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=cors_origins != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------

class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    email: str = Field(..., min_length=4, max_length=120)
    password: str = Field(..., min_length=6, max_length=128)
    department: str = Field(default="CSE", min_length=2, max_length=20)
    semester: int = Field(default=5, ge=1, le=8)
    target_score: float = Field(default=82.0, ge=40.0, le=100.0)
    attendance_pct: float = Field(default=82.0, ge=0.0, le=100.0)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=1, max_length=128)


class SettingsUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    department: Optional[str] = Field(default=None, min_length=2, max_length=20)
    semester: Optional[int] = Field(default=None, ge=1, le=8)
    target_score: Optional[float] = Field(default=None, ge=40.0, le=100.0)
    attendance_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)


class TopicSelfRate(BaseModel):
    mastery_pct: float = Field(..., ge=0.0, le=100.0)
    note: str = Field(default="Self-Check Rating", max_length=100)


class ChecklistToggle(BaseModel):
    completed: bool


class DiagnosticAnswerItem(BaseModel):
    subject_id: int
    topic_id: int
    correct: bool


class DiagnosticSubmit(BaseModel):
    answers: List[DiagnosticAnswerItem]
    time_spent_secs: int = Field(default=120, ge=0)


class ScoreCreate(BaseModel):
    subject_id: int
    topic_id: int
    assessment_title: str = Field(..., min_length=2, max_length=140)
    assessment_type: str = Field(default="Quiz")
    score: float = Field(..., ge=0.0)
    max_score: float = Field(..., gt=0.0)
    time_spent_mins: float = Field(default=20.0, ge=1.0, le=240.0)
    attendance_at_quiz: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    taken_date: Optional[str] = None


class ResourceStatusUpdate(BaseModel):
    status: Optional[str] = None  # 'bookmarked', 'completed', or None


class PracticeSubmit(BaseModel):
    topic_id: int
    difficulty: str = "Adaptive"
    total_questions: int = Field(..., ge=1, le=20)
    correct_answers: int = Field(..., ge=0, le=20)
    time_spent_secs: int = Field(default=90, ge=0)


# ---------------------------------------------------------------------
# Public Health & Curriculum
# ---------------------------------------------------------------------

@app.get("/api/health")
def health() -> Dict[str, Any]:
    bundle = ml_engine.ensure_trained()
    return {
        "status": "ok",
        "service": "Edvanta",
        "version": "3.1.0",
        "session_timeout_minutes": SESSION_TIMEOUT_MINUTES,
        "model_trained_at": bundle.trained_at,
    }


@app.get("/api/curriculum")
def get_curriculum() -> Dict[str, Any]:
    with db_session() as conn:
        subjects = [dict(r) for r in conn.execute("SELECT * FROM subjects ORDER BY code").fetchall()]
        topics = [dict(r) for r in conn.execute("SELECT * FROM topics ORDER BY subject_id, difficulty_level, id").fetchall()]
    by_subj: Dict[int, List[Dict[str, Any]]] = {s["id"]: [] for s in subjects}
    for t in topics:
        by_subj.setdefault(t["subject_id"], []).append(t)
    for s in subjects:
        s["topics"] = by_subj.get(s["id"], [])
    return {"subjects": subjects, "topics": topics}


@app.get("/api/ml/metrics")
def get_ml_metrics() -> Dict[str, Any]:
    """Return aggregate ML accuracy stats only (never exposes student data)."""
    m = ml_engine.ensure_trained().metrics
    return {
        "classifier_accuracy": m["classifier_accuracy"],
        "classifier_macro_f1": m["classifier_macro_f1"],
        "regressor_mae": m["regressor_mae"],
        "training_samples": m["training_samples"],
        "vocabulary_size": m["vocabulary_size"],
        "resource_catalog_size": m["resource_catalog_size"],
        "trained_at": m["trained_at"],
    }


@app.get("/api/scores/template.csv")
def download_csv_template():
    today_str = date.today().isoformat()
    sample = (
        "subject_code,topic_name,assessment_title,assessment_type,score,max_score,time_spent_mins,taken_date\n"
        f"CS301,Dynamic Programming,DP Revision Quiz,Quiz,16,20,22,{today_str}\n"
        f"CS302,Virtual Memory & Page Replacement,OS Lab Test,Lab,11,20,28,{today_str}\n"
        f"CS304,IPv4 Addressing & Subnetting,CN Practice Quiz,Quiz,15,20,18,{today_str}\n"
    )
    return PlainTextResponse(
        content=sample,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="edvanta_score_template.csv"'},
    )


# ---------------------------------------------------------------------
# Private Authentication & Session Auto-Timeout
# ---------------------------------------------------------------------

@app.post("/api/auth/register", status_code=201)
def register_student(payload: RegisterRequest) -> Dict[str, Any]:
    """Create a fresh private student account with zero assessments and 2-min auto-logout."""
    clean_name = payload.name.strip()
    clean_email = payload.email.strip().lower()
    if "@" not in clean_email:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")

    pw_hash = hash_password(payload.password)
    initials = "".join(part[0].upper() for part in clean_name.split()[:2] if part) or "ST"
    roll_no = f"EDV{initials}{random.randint(1000, 9999)}"

    try:
        with db_session() as conn:
            while conn.execute("SELECT 1 FROM students WHERE roll_no = ?", (roll_no,)).fetchone():
                roll_no = f"EDV{initials}{random.randint(1000, 9999)}"
            cur = conn.execute(
                """
                INSERT INTO students (
                    roll_no, name, email, password_hash, department, semester,
                    attendance_pct, target_score, timeout_minutes, is_demo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    roll_no,
                    clean_name,
                    clean_email,
                    pw_hash,
                    payload.department.strip().upper(),
                    payload.semester,
                    round(payload.attendance_pct, 1),
                    round(payload.target_score, 1),
                    SESSION_TIMEOUT_MINUTES,
                ),
            )
            student_id = int(cur.lastrowid)
            student_row = dict(conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone())
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="An account with this email already exists. Try signing in.")

    session_bundle = create_session(student_id)
    report = ml_engine.analyze_student(student_id)
    return {
        "token": session_bundle["token"],
        "student": sanitize_student(student_row),
        "session": {k: v for k, v in session_bundle.items() if k != "token"},
        "report": report,
    }


@app.post("/api/auth/login")
def login_student(payload: LoginRequest) -> Dict[str, Any]:
    identifier = payload.email.strip()
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM students WHERE LOWER(email) = LOWER(?) OR UPPER(roll_no) = UPPER(?)",
            (identifier, identifier),
        ).fetchone()
    if not row or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    student = dict(row)
    session_bundle = create_session(student["id"])
    report = ml_engine.analyze_student(student["id"])
    return {
        "token": session_bundle["token"],
        "student": sanitize_student(student),
        "session": {k: v for k, v in session_bundle.items() if k != "token"},
        "report": report,
    }


@app.post("/api/auth/demo")
def login_demo_account() -> Dict[str, Any]:
    """Open an isolated session on the single sample demo student account."""
    with db_session() as conn:
        row = conn.execute("SELECT * FROM students WHERE is_demo = 1 ORDER BY id LIMIT 1").fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Demo account is disabled on this server. Create a free account instead.")

    student = dict(row)
    session_bundle = create_session(student["id"])
    report = ml_engine.analyze_student(student["id"])
    return {
        "token": session_bundle["token"],
        "student": sanitize_student(student),
        "session": {k: v for k, v in session_bundle.items() if k != "token"},
        "report": report,
    }


@app.get("/api/auth/me")
def get_me(auth: Dict[str, Any] = Depends(require_auth_no_touch)) -> Dict[str, Any]:
    """Return active student and remaining timeout without resetting inactivity clock."""
    return {"student": auth["student"], "session": auth["session"]}


@app.post("/api/auth/heartbeat")
def heartbeat(auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    """Extend the student's session timer after genuine user activity."""
    return {"student": auth["student"], "session": auth["session"]}


@app.put("/api/auth/settings")
def update_settings(payload: SettingsUpdateRequest, auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    sid = auth["student"]["id"]
    updates: List[str] = []
    params: List[Any] = []
    if payload.name is not None:
        updates.append("name = ?")
        params.append(payload.name.strip())
    if payload.department is not None:
        updates.append("department = ?")
        params.append(payload.department.strip().upper())
    if payload.semester is not None:
        updates.append("semester = ?")
        params.append(payload.semester)
    if payload.target_score is not None:
        updates.append("target_score = ?")
        params.append(round(payload.target_score, 1))
    if payload.attendance_pct is not None:
        updates.append("attendance_pct = ?")
        params.append(round(payload.attendance_pct, 1))

    if updates:
        params.append(sid)
        with db_session() as conn:
            conn.execute(f"UPDATE students SET {', '.join(updates)} WHERE id = ?", params)

    report = ml_engine.analyze_student(sid)
    return {"student": report["student"], "session": auth["session"], "report": report}


@app.post("/api/auth/logout")
def logout_student(auth: Dict[str, Any] = Depends(require_auth_no_touch)) -> Dict[str, Any]:
    revoke_session(auth["token"])
    return {"logged_out": True}


# ---------------------------------------------------------------------
# Authenticated Personal Student Workspace Endpoints (/api/me/*)
# ---------------------------------------------------------------------

@app.get("/api/me/report")
def get_my_report(auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    report = ml_engine.analyze_student(auth["student"]["id"])
    report["session"] = auth["session"]
    return report


@app.get("/api/me/export")
def export_my_report(
    fmt: str = Query(default="csv", pattern="^(csv|json)$"),
    auth: Dict[str, Any] = Depends(require_auth),
):
    report = ml_engine.analyze_student(auth["student"]["id"])
    roll = report["student"]["roll_no"]
    if fmt == "json":
        return JSONResponse(
            content=report,
            headers={"Content-Disposition": f'attachment; filename="edvanta_{roll}_report.json"'},
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Student", "Roll No", "Department", "Semester", "Overall Avg %", "Predicted Next %", "Status"])
    s = report["student"]
    sm = report["summary"]
    writer.writerow([s["name"], s["roll_no"], s["department"], s["semester"], sm["overall_avg"], sm["predicted_next_score"], sm["risk_tier"]])
    writer.writerow([])
    writer.writerow(["Subject", "Topic", "Mastery %", "Latest %", "Trend Slope", "Urgency", "Status", "Recommended Difficulty"])
    for g in report["all_topic_gaps"]:
        writer.writerow([
            g["subject_short"], g["topic_name"], g["mastery_score"], g["latest_score"],
            g["trend_slope"], g["urgency_score"], g["status"], g["recommended_difficulty"],
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="edvanta_{roll}_report.csv"'},
    )


@app.get("/api/me/resources")
def get_my_resources(
    subject_id: Optional[int] = None,
    resource_type: Optional[str] = None,
    difficulty: Optional[str] = None,
    search: Optional[str] = None,
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    recs = ml_engine.recommend_resources(student_id=auth["student"]["id"], limit=0)
    filtered = recs
    if subject_id is not None:
        filtered = [r for r in filtered if r["subject_id"] == subject_id]
    if resource_type:
        filtered = [r for r in filtered if r["resource_type"].lower() == resource_type.lower()]
    if difficulty:
        filtered = [r for r in filtered if r["difficulty"].lower() == difficulty.lower()]
    if search:
        q = search.strip().lower()
        filtered = [
            r for r in filtered
            if q in r["title"].lower() or q in r["topic_name"].lower() or q in r["summary"].lower() or q in r["provider"].lower()
        ]
    return {"resources": filtered, "total": len(filtered)}


@app.post("/api/me/resources/{resource_id}/status")
def update_my_resource_status(
    resource_id: int,
    payload: ResourceStatusUpdate,
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    if payload.status not in (None, "bookmarked", "completed"):
        raise HTTPException(status_code=400, detail="Status must be 'bookmarked', 'completed', or null")
    sid = auth["student"]["id"]
    with db_session() as conn:
        if payload.status is None:
            conn.execute("DELETE FROM resource_progress WHERE student_id = ? AND resource_id = ?", (sid, resource_id))
        else:
            conn.execute(
                """
                INSERT INTO resource_progress (student_id, resource_id, status, updated_at)
                VALUES (?, ?, ?, datetime('now'))
                ON CONFLICT(student_id, resource_id) DO UPDATE SET status = excluded.status, updated_at = datetime('now')
                """,
                (sid, resource_id, payload.status),
            )
    return {"resource_id": resource_id, "status": payload.status}


@app.post("/api/me/checklist/{topic_id}")
def toggle_my_checklist(
    topic_id: int,
    payload: ChecklistToggle,
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    sid = auth["student"]["id"]
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO study_plan_checks (student_id, topic_id, completed, updated_at)
            VALUES (?, ?, ?, datetime('now'))
            ON CONFLICT(student_id, topic_id) DO UPDATE SET completed = excluded.completed, updated_at = datetime('now')
            """,
            (sid, topic_id, 1 if payload.completed else 0),
        )
    return {"topic_id": topic_id, "completed": payload.completed}


@app.post("/api/me/topics/{topic_id}/self-rate")
def self_rate_my_topic(
    topic_id: int,
    payload: TopicSelfRate,
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    sid = auth["student"]["id"]
    pct = round(max(0.0, min(100.0, payload.mastery_pct)), 1)
    score = round((pct / 100.0) * 20.0, 1)
    with db_session() as conn:
        t = conn.execute(
            "SELECT t.id, t.name, t.subject_id, s.code FROM topics t JOIN subjects s ON t.subject_id = s.id WHERE t.id = ?",
            (topic_id,),
        ).fetchone()
        if not t:
            raise HTTPException(status_code=404, detail="Topic not found")
        conn.execute(
            """
            INSERT INTO quiz_scores (
                student_id, subject_id, topic_id, assessment_title, assessment_type,
                score, max_score, percentage, time_spent_mins, attendance_at_quiz, taken_date
            ) VALUES (?, ?, ?, ?, 'Self-Check', ?, 20.0, ?, 10.0, ?, ?)
            """,
            (
                sid, t["subject_id"], t["id"],
                f"{t['code']} {payload.note}: {t['name'].split('&')[0].strip()}",
                score, pct, float(auth["student"]["attendance_pct"]), date.today().isoformat(),
            ),
        )
    ml_engine.train()
    report = ml_engine.analyze_student(sid)
    report["session"] = auth["session"]
    return report


# ---------------------------------------------------------------------
# Personal Quiz Scores & CSV Import (strictly scoped to signed-in student)
# ---------------------------------------------------------------------

@app.get("/api/scores")
def list_my_scores(
    subject_id: Optional[int] = None,
    limit: int = Query(default=40, ge=1, le=200),
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    sid = auth["student"]["id"]
    conditions = ["q.student_id = ?"]
    params: List[Any] = [sid]
    if subject_id is not None:
        conditions.append("q.subject_id = ?")
        params.append(subject_id)
    params.append(limit)
    with db_session() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT q.*, s.code AS subject_code, s.short_name AS subject_short,
                       t.name AS topic_name
                FROM quiz_scores q
                JOIN subjects s ON q.subject_id = s.id
                JOIN topics t ON q.topic_id = t.id
                WHERE {' AND '.join(conditions)}
                ORDER BY q.taken_date DESC, q.id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        ]
    return {"scores": rows}


@app.post("/api/scores", status_code=201)
def create_my_score(payload: ScoreCreate, auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    if payload.score > payload.max_score:
        raise HTTPException(status_code=400, detail="Score cannot exceed max score.")
    sid = auth["student"]["id"]
    taken = payload.taken_date or date.today().isoformat()
    pct = round((payload.score / payload.max_score) * 100.0, 1)

    with db_session() as conn:
        topic = conn.execute("SELECT id, subject_id FROM topics WHERE id = ?", (payload.topic_id,)).fetchone()
        if not topic or topic["subject_id"] != payload.subject_id:
            raise HTTPException(status_code=400, detail="Topic does not belong to selected subject.")
        att = payload.attendance_at_quiz if payload.attendance_at_quiz is not None else float(auth["student"]["attendance_pct"])
        cur = conn.execute(
            """
            INSERT INTO quiz_scores (
                student_id, subject_id, topic_id, assessment_title, assessment_type,
                score, max_score, percentage, time_spent_mins, attendance_at_quiz, taken_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sid, payload.subject_id, payload.topic_id, payload.assessment_title.strip(),
                payload.assessment_type, round(payload.score, 2), round(payload.max_score, 2),
                pct, round(payload.time_spent_mins, 1), round(att, 1), taken,
            ),
        )
        score_id = int(cur.lastrowid)

    ml_engine.train()
    return {"id": score_id, "percentage": pct, "session": auth["session"]}


@app.delete("/api/scores/{score_id}")
def delete_my_score(score_id: int, auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    sid = auth["student"]["id"]
    with db_session() as conn:
        cur = conn.execute("DELETE FROM quiz_scores WHERE id = ? AND student_id = ?", (score_id, sid))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Score record not found in your profile.")
    ml_engine.train()
    return {"deleted": True, "score_id": score_id}


@app.post("/api/scores/upload")
async def upload_my_scores_csv(file: UploadFile = File(...), auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    """Import personal quiz scores directly into the signed-in student's private account."""
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Please upload a valid .csv file.")

    raw = await file.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="CSV must be UTF-8 encoded.")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="CSV file appears to be empty.")

    student_id = auth["student"]["id"]
    default_att = float(auth["student"]["attendance_pct"])
    inserted = 0
    errors: List[str] = []

    with db_session() as conn:
        subjects = {r["code"].upper(): r for r in conn.execute("SELECT * FROM subjects").fetchall()}
        subjects_by_short = {r["short_name"].upper(): r for r in conn.execute("SELECT * FROM subjects").fetchall()}
        topics_all = conn.execute("SELECT * FROM topics").fetchall()
        topic_map = {(r["subject_id"], r["name"].lower()): r["id"] for r in topics_all}

        for row_idx, row in enumerate(reader, start=2):
            try:
                subj_key = (row.get("subject_code") or "").strip().upper()
                subj = subjects.get(subj_key) or subjects_by_short.get(subj_key)
                if not subj:
                    errors.append(f"Row {row_idx}: unknown subject_code '{subj_key}'")
                    continue
                sid = int(subj["id"])

                topic_name = (row.get("topic_name") or "").strip()
                tid = topic_map.get((sid, topic_name.lower()))
                if tid is None:
                    matches = [
                        t["id"] for t in topics_all
                        if t["subject_id"] == sid and (
                            topic_name.lower() in t["name"].lower() or t["name"].lower() in topic_name.lower()
                        )
                    ]
                    if matches:
                        tid = matches[0]
                    elif topic_name:
                        cur_t = conn.execute(
                            "INSERT INTO topics (subject_id, name, difficulty_level, prerequisites, key_concepts) VALUES (?, ?, 2, 'Core Fundamentals', ?)",
                            (sid, topic_name, topic_name.lower()),
                        )
                        tid = int(cur_t.lastrowid)
                        topic_map[(sid, topic_name.lower())] = tid
                    else:
                        first_t = next((t["id"] for t in topics_all if t["subject_id"] == sid), None)
                        if first_t is None:
                            errors.append(f"Row {row_idx}: missing topic_name")
                            continue
                        tid = int(first_t)

                score = float(row["score"])
                max_score = float(row.get("max_score") or 100.0)
                if max_score <= 0 or score < 0 or score > max_score:
                    errors.append(f"Row {row_idx}: invalid score/max_score ({score}/{max_score})")
                    continue
                pct = round((score / max_score) * 100.0, 1)
                time_mins = float(row.get("time_spent_mins") or 20.0)
                taken = (row.get("taken_date") or date.today().isoformat()).strip()
                title = (row.get("assessment_title") or f"{subj['code']} Uploaded Quiz").strip()
                atype = (row.get("assessment_type") or "Quiz").strip()

                conn.execute(
                    """
                    INSERT INTO quiz_scores (
                        student_id, subject_id, topic_id, assessment_title, assessment_type,
                        score, max_score, percentage, time_spent_mins, attendance_at_quiz, taken_date
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (student_id, sid, tid, title, atype, score, max_score, pct, time_mins, default_att, taken),
                )
                inserted += 1
            except Exception as exc:
                errors.append(f"Row {row_idx}: {exc}")

    ml_engine.train()
    return {"inserted_scores": inserted, "errors": errors[:10], "error_count": len(errors)}


# ---------------------------------------------------------------------
# Diagnostic & Adaptive Practice Endpoints
# ---------------------------------------------------------------------

@app.get("/api/practice/generate")
def get_practice_quiz(
    topic_id: Optional[int] = None,
    difficulty: str = Query(default="Adaptive", pattern="^(Adaptive|Foundational|Intermediate|Advanced)$"),
    count: int = Query(default=5, ge=3, le=8),
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    student_id = auth["student"]["id"]
    report = ml_engine.analyze_student(student_id)

    chosen_gap = None
    if topic_id is not None:
        chosen_gap = next((g for g in report["all_topic_gaps"] if g["topic_id"] == topic_id), None)
        if chosen_gap is None:
            with db_session() as conn:
                t_row = conn.execute(
                    """
                    SELECT t.id AS topic_id, t.name AS topic_name, s.id AS subject_id,
                           s.short_name AS subject_short, s.name AS subject_name
                    FROM topics t JOIN subjects s ON t.subject_id = s.id WHERE t.id = ?
                    """,
                    (topic_id,),
                ).fetchone()
                if not t_row:
                    raise HTTPException(status_code=404, detail="Topic not found")
                chosen_gap = {**dict(t_row), "mastery_score": None}
    elif report["weak_topics"]:
        chosen_gap = report["weak_topics"][0]
    elif report["all_topic_gaps"]:
        chosen_gap = report["all_topic_gaps"][0]
    else:
        with db_session() as conn:
            t_row = conn.execute(
                "SELECT t.id AS topic_id, t.name AS topic_name, s.id AS subject_id, s.short_name AS subject_short, s.name AS subject_name FROM topics t JOIN subjects s ON t.subject_id = s.id LIMIT 1"
            ).fetchone()
            chosen_gap = {**dict(t_row), "mastery_score": None}

    quiz = generate_practice_quiz(
        topic_name=chosen_gap["topic_name"],
        subject_short=chosen_gap["subject_short"],
        difficulty=difficulty,
        mastery_score=chosen_gap.get("mastery_score"),
        count=count,
    )
    quiz["topic_id"] = chosen_gap["topic_id"]
    quiz["subject_id"] = chosen_gap["subject_id"]
    quiz["subject_name"] = chosen_gap["subject_name"]
    return quiz


@app.post("/api/practice/submit")
def submit_practice_quiz(payload: PracticeSubmit, auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    if payload.correct_answers > payload.total_questions:
        raise HTTPException(status_code=400, detail="Correct answers cannot exceed total questions.")
    sid = auth["student"]["id"]
    pct = round((payload.correct_answers / payload.total_questions) * 100.0, 1)

    with db_session() as conn:
        t = conn.execute(
            "SELECT t.id, t.name, t.subject_id, s.code FROM topics t JOIN subjects s ON t.subject_id = s.id WHERE t.id = ?",
            (payload.topic_id,),
        ).fetchone()
        if not t:
            raise HTTPException(status_code=404, detail="Topic not found")

        time_mins = round(max(1.0, payload.time_spent_secs / 60.0), 1)
        title = f"{t['code']} Adaptive Practice: {t['name'].split('&')[0].strip()}"
        cur_q = conn.execute(
            """
            INSERT INTO quiz_scores (
                student_id, subject_id, topic_id, assessment_title, assessment_type,
                score, max_score, percentage, time_spent_mins, attendance_at_quiz, taken_date
            ) VALUES (?, ?, ?, ?, 'Adaptive Practice', ?, ?, ?, ?, ?, ?)
            """,
            (
                sid, t["subject_id"], t["id"], title,
                payload.correct_answers, payload.total_questions, pct,
                time_mins, float(auth["student"]["attendance_pct"]), date.today().isoformat(),
            ),
        )
        quiz_score_id = int(cur_q.lastrowid)

        conn.execute(
            """
            INSERT INTO practice_sessions (
                student_id, subject_id, topic_id, difficulty, total_questions,
                correct_answers, percentage, time_spent_secs, quiz_score_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sid, t["subject_id"], t["id"], payload.difficulty, payload.total_questions,
                payload.correct_answers, pct, payload.time_spent_secs, quiz_score_id,
            ),
        )

    ml_engine.train()
    report = ml_engine.analyze_student(sid)
    report["session"] = auth["session"]
    return {"percentage": pct, "report": report}


@app.get("/api/practice/diagnostic")
def generate_diagnostic_quiz(auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    with db_session() as conn:
        subjects = [dict(r) for r in conn.execute("SELECT * FROM subjects ORDER BY code").fetchall()]
        topics = [dict(r) for r in conn.execute("SELECT * FROM topics ORDER BY subject_id, difficulty_level, id").fetchall()]

    by_subj: Dict[int, List[Dict[str, Any]]] = {}
    for t in topics:
        by_subj.setdefault(t["subject_id"], []).append(t)

    questions = []
    rng = random.Random()
    for idx, s in enumerate(subjects, start=1):
        subj_topics = by_subj.get(s["id"], [])
        if not subj_topics:
            continue
        candidates = [t for t in subj_topics if t["difficulty_level"] in (1, 2)] or subj_topics
        chosen = rng.choice(candidates)
        qz = generate_practice_quiz(
            topic_name=chosen["name"],
            subject_short=s["short_name"],
            difficulty="Intermediate",
            mastery_score=65.0,
            count=3,
        )
        primary = next((q for q in qz["questions"] if q["subject_short"] == s["short_name"]), qz["questions"][0])
        primary["id"] = idx
        primary["subject_id"] = s["id"]
        primary["subject_name"] = s["name"]
        primary["subject_short"] = s["short_name"]
        primary["topic_id"] = chosen["id"]
        primary["topic_name"] = chosen["name"]
        questions.append(primary)

    return {"mode": "diagnostic", "total_questions": len(questions), "questions": questions}


@app.post("/api/practice/diagnostic/submit")
def submit_diagnostic_quiz(payload: DiagnosticSubmit, auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    if not payload.answers:
        raise HTTPException(status_code=400, detail="No diagnostic answers submitted.")
    sid = auth["student"]["id"]
    with db_session() as conn:
        today_str = date.today().isoformat()
        subj_lookup = {r["id"]: r["code"] for r in conn.execute("SELECT id, code FROM subjects").fetchall()}
        topic_lookup = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM topics").fetchall()}

        per_subj_mins = round(max(1.5, payload.time_spent_secs / 60.0 / len(payload.answers)), 1)
        for item in payload.answers:
            pct = 88.0 if item.correct else 38.0
            score = round((pct / 100.0) * 20.0, 1)
            code = subj_lookup.get(item.subject_id, "SUBJ")
            tname = topic_lookup.get(item.topic_id, "Core Topic").split("&")[0].strip()
            conn.execute(
                """
                INSERT INTO quiz_scores (
                    student_id, subject_id, topic_id, assessment_title, assessment_type,
                    score, max_score, percentage, time_spent_mins, attendance_at_quiz, taken_date
                ) VALUES (?, ?, ?, ?, 'Diagnostic', ?, 20.0, ?, ?, ?, ?)
                """,
                (
                    sid, item.subject_id, item.topic_id,
                    f"{code} Quick Diagnostic: {tname}",
                    score, pct, per_subj_mins, float(auth["student"]["attendance_pct"]), today_str,
                ),
            )

    correct_count = sum(1 for a in payload.answers if a.correct)
    ml_engine.train()
    report = ml_engine.analyze_student(sid)
    report["session"] = auth["session"]
    return {
        "correct_answers": correct_count,
        "total_questions": len(payload.answers),
        "percentage": round((correct_count / len(payload.answers)) * 100.0, 1),
        "report": report,
    }


# ---------------------------------------------------------------------
# Static Frontend Serving
# ---------------------------------------------------------------------

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return PlainTextResponse("", status_code=204)


@app.get("/")
def serve_index():
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return JSONResponse({"message": "Edvanta API is running."})
