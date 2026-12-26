"""FastAPI application for Nexbodh: Private Student Learning Gap Analyzer."""

from __future__ import annotations

import csv
import io
import json
import os
import random
import sqlite3
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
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
from . import firestore_sync
from .seed_data import seed_database
from .syllabus_fetcher import list_known_portals, lookup_syllabus_from_web
from .syllabus_parser import parse_syllabus_pdf, parse_syllabus_text

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
MAX_SYLLABUS_PDF_BYTES = 10 * 1024 * 1024  # 10 MB


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    seed_database(force=False)
    firestore_sync.hydrate_all_from_firestore()
    cleanup_expired_sessions()
    ml_engine.train()
    yield


app = FastAPI(
    title="Nexbodh API",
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
    confirm_password: Optional[str] = Field(default=None, max_length=128)
    department: str = Field(default="CSE", min_length=2, max_length=20)
    year_of_study: int = Field(default=2, ge=1, le=4)
    semester: int = Field(default=1, ge=1, le=2)
    college_name: str = Field(default="", max_length=160)
    regulation: str = Field(default="", max_length=40)
    target_score: float = Field(default=82.0, ge=40.0, le=100.0)
    attendance_pct: float = Field(default=82.0, ge=0.0, le=100.0)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=1, max_length=128)


class SettingsUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    department: Optional[str] = Field(default=None, min_length=2, max_length=20)
    year_of_study: Optional[int] = Field(default=None, ge=1, le=4)
    semester: Optional[int] = Field(default=None, ge=1, le=2)
    college_name: Optional[str] = Field(default=None, max_length=160)
    regulation: Optional[str] = Field(default=None, max_length=40)
    target_score: Optional[float] = Field(default=None, ge=40.0, le=100.0)
    attendance_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)


class DeleteAccountRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=128)


class SyllabusTopicDraft(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    difficulty_level: int = Field(default=2, ge=1, le=3)
    prerequisites: str = Field(default="", max_length=200)
    key_concepts: str = Field(default="", max_length=240)


class SyllabusSubjectDraft(BaseModel):
    code: str = Field(..., min_length=2, max_length=20)
    short_name: Optional[str] = Field(default=None, max_length=16)
    name: str = Field(..., min_length=2, max_length=120)
    credits: int = Field(default=4, ge=1, le=10)
    topics: List[SyllabusTopicDraft] = Field(default_factory=list)


class SyllabusLookupRequest(BaseModel):
    college_name: str = Field(..., min_length=2, max_length=160)
    affiliating_university: str = Field(default="", max_length=160)
    department: str = Field(default="CSE", min_length=2, max_length=24)
    year_of_study: int = Field(..., ge=1, le=4)
    semester: int = Field(..., ge=1, le=2)
    regulation: str = Field(default="", max_length=40)
    syllabus_url: str = Field(default="", max_length=500)


class SyllabusTextRequest(BaseModel):
    text: str = Field(..., min_length=20, max_length=120000)
    default_subject_name: str = Field(default="Custom Syllabus", max_length=100)
    year_of_study: Optional[int] = Field(default=None, ge=1, le=4)
    semester: Optional[int] = Field(default=None, ge=1, le=2)


class SyllabusConfirmRequest(BaseModel):
    confirmed: bool = Field(..., description="Student explicitly confirmed college details & syllabus")
    college_name: str = Field(default="", max_length=160)
    university_name: str = Field(default="", max_length=160)
    regulation: str = Field(default="", max_length=40)
    department: str = Field(default="CSE", min_length=2, max_length=24)
    year_of_study: int = Field(default=2, ge=1, le=4)
    semester: int = Field(default=1, ge=1, le=2)
    source_type: str = Field(default="pdf_upload", pattern="^(default|pdf_upload|college_website|manual|community_catalog)$")
    source_url: str = Field(default="", max_length=500)
    source_filename: str = Field(default="", max_length=200)
    use_default: bool = False
    share_college_directory: bool = True
    subjects: List[SyllabusSubjectDraft] = Field(default_factory=list)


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
        "service": "Nexbodh",
        "version": "3.2.0",
        "session_timeout_minutes": SESSION_TIMEOUT_MINUTES,
        "persistent_storage": firestore_sync.get_status(),
        "model_trained_at": bundle.trained_at,
    }


def _fetch_curriculum_for_syllabus(syllabus_id: Optional[int]) -> Dict[str, Any]:
    with db_session() as conn:
        if syllabus_id is not None:
            subjects = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM subjects WHERE syllabus_id = ? ORDER BY code",
                    (syllabus_id,),
                ).fetchall()
            ]
            topics = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT t.* FROM topics t
                    JOIN subjects s ON t.subject_id = s.id
                    WHERE s.syllabus_id = ?
                    ORDER BY t.subject_id, t.difficulty_level, t.id
                    """,
                    (syllabus_id,),
                ).fetchall()
            ]
            syl_row = conn.execute("SELECT * FROM syllabi WHERE id = ?", (syllabus_id,)).fetchone()
            meta = dict(syl_row) if syl_row else None
        else:
            subjects = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM subjects WHERE syllabus_id IS NULL ORDER BY code"
                ).fetchall()
            ]
            topics = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT t.* FROM topics t
                    JOIN subjects s ON t.subject_id = s.id
                    WHERE s.syllabus_id IS NULL
                    ORDER BY t.subject_id, t.difficulty_level, t.id
                    """
                ).fetchall()
            ]
            meta = None

    by_subj: Dict[int, List[Dict[str, Any]]] = {s["id"]: [] for s in subjects}
    for t in topics:
        by_subj.setdefault(t["subject_id"], []).append(t)
    for s in subjects:
        s["topics"] = by_subj.get(s["id"], [])
    return {"subjects": subjects, "topics": topics, "syllabus": meta}


def _assert_topic_allowed(conn: sqlite3.Connection, topic_id: int, student_syllabus_id: Optional[int]) -> sqlite3.Row:
    if student_syllabus_id is not None:
        row = conn.execute(
            """
            SELECT t.id, t.name, t.subject_id, s.code, s.short_name, s.name AS subject_name
            FROM topics t JOIN subjects s ON t.subject_id = s.id
            WHERE t.id = ? AND s.syllabus_id = ?
            """,
            (topic_id, student_syllabus_id),
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT t.id, t.name, t.subject_id, s.code, s.short_name, s.name AS subject_name
            FROM topics t JOIN subjects s ON t.subject_id = s.id
            WHERE t.id = ? AND s.syllabus_id IS NULL
            """,
            (topic_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Topic not found in your private syllabus.")
    return row


@app.get("/api/universities")
def get_universities() -> Dict[str, Any]:
    """Return built-in TG/AP/National directory plus community-added colleges."""
    portals = list_known_portals()
    known_names = {p["name"].strip().lower() for p in portals}
    known_shorts = {p["short"].strip().lower() for p in portals}
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT college_name, affiliating_university, regulation, department,
                   year_of_study, semester, updated_at
            FROM college_catalog
            ORDER BY updated_at DESC
            """
        ).fetchall()
    seen_comm = set()
    for r in rows:
        cname = (r["college_name"] or "").strip()
        key = cname.lower()
        if not cname or key in seen_comm or key in known_names or key in known_shorts:
            continue
        seen_comm.add(key)
        portals.append(
            {
                "id": f"comm_{abs(hash(key)) % 10**8}",
                "name": cname,
                "short": cname[:18],
                "state": r["affiliating_university"] or "Added by student",
                "regulations": [r["regulation"]] if r["regulation"] else [],
                "portal_url": "",
                "community_added": True,
            }
        )
    return {"universities": portals}


@app.get("/api/curriculum")
def get_curriculum() -> Dict[str, Any]:
    """Public default core CS template (never leaks private user-uploaded syllabi)."""
    return _fetch_curriculum_for_syllabus(None)


@app.get("/api/me/curriculum")
def get_my_curriculum(auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    """Return strictly the signed-in student's private syllabus subjects & topics."""
    return _fetch_curriculum_for_syllabus(auth["student"].get("syllabus_id"))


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
        headers={"Content-Disposition": 'attachment; filename="nexbodh_score_template.csv"'},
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
    if payload.confirm_password is not None and payload.password != payload.confirm_password:
        raise HTTPException(status_code=400, detail="Passwords do not match. Please re-enter carefully.")

    pw_hash = hash_password(payload.password)
    initials = "".join(part[0].upper() for part in clean_name.split()[:2] if part) or "ST"
    roll_no = f"NXB{initials}{random.randint(1000, 9999)}"

    # Check Firestore before creating to avoid duplicate emails across cold restarts
    firestore_sync.hydrate_user_by_email(clean_email)

    try:
        with db_session() as conn:
            while conn.execute("SELECT 1 FROM students WHERE roll_no = ?", (roll_no,)).fetchone():
                roll_no = f"NXB{initials}{random.randint(1000, 9999)}"
            cur = conn.execute(
                """
                INSERT INTO students (
                    roll_no, name, email, password_hash, department, year_of_study, semester,
                    college_name, regulation, syllabus_id, syllabus_confirmed,
                    attendance_pct, target_score, timeout_minutes, is_demo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, ?, ?, ?, 0)
                """,
                (
                    roll_no,
                    clean_name,
                    clean_email,
                    pw_hash,
                    payload.department.strip().upper(),
                    payload.year_of_study,
                    payload.semester,
                    payload.college_name.strip(),
                    payload.regulation.strip().upper(),
                    round(payload.attendance_pct, 1),
                    round(payload.target_score, 1),
                    SESSION_TIMEOUT_MINUTES,
                ),
            )
            student_id = int(cur.lastrowid)
            student_row = dict(conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone())
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="An account with this email already exists. Try signing in.")

    firestore_sync.sync_student(student_id)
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
    if not row and "@" in identifier:
        if firestore_sync.hydrate_user_by_email(identifier):
            with db_session() as conn:
                row = conn.execute(
                    "SELECT * FROM students WHERE LOWER(email) = LOWER(?)",
                    (identifier,),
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
    if payload.year_of_study is not None:
        updates.append("year_of_study = ?")
        params.append(payload.year_of_study)
    if payload.semester is not None:
        updates.append("semester = ?")
        params.append(payload.semester)
    if payload.college_name is not None:
        updates.append("college_name = ?")
        params.append(payload.college_name.strip())
    if payload.regulation is not None:
        updates.append("regulation = ?")
        params.append(payload.regulation.strip().upper())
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
        firestore_sync.sync_student(sid)

    report = ml_engine.analyze_student(sid)
    return {"student": report["student"], "session": auth["session"], "report": report}


@app.post("/api/auth/logout")
def logout_student(auth: Dict[str, Any] = Depends(require_auth_no_touch)) -> Dict[str, Any]:
    revoke_session(auth["token"])
    return {"logged_out": True}


@app.delete("/api/auth/account")
def delete_my_account(
    payload: DeleteAccountRequest,
    auth: Dict[str, Any] = Depends(require_auth_no_touch),
) -> Dict[str, Any]:
    """Permanently delete the signed-in student account and all private syllabus/score data."""
    sid = auth["student"]["id"]
    with db_session() as conn:
        row = conn.execute("SELECT id, email, password_hash FROM students WHERE id = ?", (sid,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Account not found.")
        if not verify_password(payload.password, row["password_hash"]):
            raise HTTPException(status_code=401, detail="Incorrect password. Account was not deleted.")
        email_to_delete = row["email"]
        # ON DELETE CASCADE removes private syllabi, subjects, topics, scores, sessions, and plans
        conn.execute("DELETE FROM students WHERE id = ?", (sid,))
    firestore_sync.delete_session(auth["token"])
    firestore_sync.delete_student_by_email(email_to_delete)
    ml_engine.train()
    return {"deleted": True}


# ---------------------------------------------------------------------
# Private Per-Student Syllabus Onboarding Endpoints (/api/me/syllabus/*)
# ---------------------------------------------------------------------

@app.post("/api/me/syllabus/parse-pdf")
async def parse_my_syllabus_pdf(
    file: UploadFile = File(...),
    year_of_study: Optional[int] = Form(default=None),
    semester: Optional[int] = Form(default=None),
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    """Parse an uploaded syllabus PDF strictly in memory for the signed-in student."""
    filename = file.filename or "syllabus.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Please upload a valid .pdf syllabus file.")
    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="Uploaded PDF file is empty.")
    if len(pdf_bytes) > MAX_SYLLABUS_PDF_BYTES:
        raise HTTPException(status_code=400, detail="Syllabus PDF must be 10 MB or smaller.")

    req_year = year_of_study if year_of_study in (1, 2, 3, 4) else int(auth["student"].get("year_of_study") or 2)
    req_sem = semester if semester in (1, 2) else min(2, max(1, int(auth["student"].get("semester") or 1)))

    try:
        parsed = parse_syllabus_pdf(
            pdf_bytes,
            filename=filename,
            year_of_study=req_year,
            semester=req_sem,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not read this PDF: {exc}") from exc

    parsed["source_type"] = "pdf_upload"
    parsed["source_filename"] = filename
    parsed["source_url"] = ""
    parsed["college_name"] = auth["student"].get("college_name") or parsed.get("meta", {}).get("college_hint", "")
    parsed["regulation"] = auth["student"].get("regulation") or parsed.get("meta", {}).get("regulation_hint", "")
    parsed["department"] = auth["student"].get("department", "CSE")
    parsed["year_of_study"] = req_year
    parsed["semester"] = req_sem
    parsed["private"] = True
    return parsed


@app.post("/api/me/syllabus/parse-text")
def parse_my_syllabus_text(
    payload: SyllabusTextRequest,
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    """Parse pasted syllabus text into an editable draft."""
    req_year = payload.year_of_study if payload.year_of_study in (1, 2, 3, 4) else int(auth["student"].get("year_of_study") or 2)
    req_sem = payload.semester if payload.semester in (1, 2) else min(2, max(1, int(auth["student"].get("semester") or 1)))
    parsed = parse_syllabus_text(
        payload.text,
        default_subject_name=payload.default_subject_name,
        year_of_study=req_year,
        semester=req_sem,
    )
    parsed["source_type"] = "manual"
    parsed["source_filename"] = ""
    parsed["source_url"] = ""
    parsed["college_name"] = auth["student"].get("college_name") or parsed.get("meta", {}).get("college_hint", "")
    parsed["regulation"] = auth["student"].get("regulation") or parsed.get("meta", {}).get("regulation_hint", "")
    parsed["department"] = auth["student"].get("department", "CSE")
    parsed["year_of_study"] = req_year
    parsed["semester"] = req_sem
    parsed["private"] = True
    return parsed


def _make_catalog_key(college_name: str, regulation: str, dept: str, year: int, sem: int) -> str:
    c_norm = "".join(ch for ch in (college_name or "").lower() if ch.isalnum())[:60]
    r_norm = "".join(ch for ch in (regulation or "").lower() if ch.isalnum())[:20] or "any"
    d_norm = "".join(ch for ch in (dept or "cse").lower() if ch.isalnum())[:12]
    return f"{c_norm}|{r_norm}|{d_norm}|{year}-{sem}"


@app.post("/api/me/syllabus/lookup")
def lookup_my_college_syllabus(
    payload: SyllabusLookupRequest,
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    """Check community-added colleges first, then official university portals."""
    clean_college = payload.college_name.strip()
    clean_reg = payload.regulation.strip().upper()
    clean_dept = payload.department.strip().upper()

    # 1. Check saved community college_catalog first (skip only if user provided an explicit URL)
    if not payload.syllabus_url.strip():
        c_low = clean_college.lower()
        with db_session() as conn:
            rows = conn.execute(
                """
                SELECT * FROM college_catalog
                WHERE (LOWER(college_name) = ? OR LOWER(college_name) LIKE ?)
                  AND UPPER(department) = ?
                  AND year_of_study = ?
                  AND semester = ?
                ORDER BY CASE WHEN UPPER(regulation) = ? THEN 0 ELSE 1 END, updated_at DESC
                LIMIT 1
                """,
                (c_low, f"%{c_low}%", clean_dept, payload.year_of_study, payload.semester, clean_reg),
            ).fetchall()
        if rows:
            cat = rows[0]
            try:
                subjects = json.loads(cat["subjects_json"] or "[]")
            except Exception:
                subjects = []
            if subjects:
                return {
                    "college_name": cat["college_name"],
                    "entered_college_name": clean_college,
                    "university_name": cat["affiliating_university"] or "",
                    "department": cat["department"],
                    "year_of_study": int(cat["year_of_study"]),
                    "semester": int(cat["semester"]),
                    "overall_semester": (int(cat["year_of_study"]) - 1) * 2 + int(cat["semester"]),
                    "regulation": cat["regulation"] or clean_reg,
                    "portal_url": "",
                    "source_url": "",
                    "source_filename": cat["source_filename"] or "",
                    "source_type": "community_catalog",
                    "candidate_links": [],
                    "fetch_status": "community_match",
                    "subjects": subjects,
                    "total_subjects": len(subjects),
                    "total_topics": sum(len(s.get("topics") or []) for s in subjects),
                    "message": (
                        f"Found a saved syllabus for {cat['college_name']} (Year {cat['year_of_study']} Sem {cat['semester']} {cat['department']})"
                        " added by an earlier student! Please confirm your college details and subjects before proceeding."
                    ),
                }

    # 2. Fall back to official university portal directory / safe HTTPS fetch
    res = lookup_syllabus_from_web(
        college_name=clean_college,
        department=clean_dept,
        year_of_study=payload.year_of_study,
        semester=payload.semester,
        regulation=clean_reg,
        syllabus_url=payload.syllabus_url,
        affiliating_university=payload.affiliating_university,
    )
    res["source_type"] = "college_website"
    res["private"] = True
    return res


@app.post("/api/me/syllabus/confirm")
def confirm_my_syllabus(
    payload: SyllabusConfirmRequest,
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    """Persist confirmed college details & private syllabus; optionally save college+syllabus to directory."""
    if not payload.confirmed:
        raise HTTPException(
            status_code=400,
            detail="Please confirm that your college details and syllabus are accurate before proceeding.",
        )

    sid = auth["student"]["id"]
    clean_college = payload.college_name.strip()
    clean_univ = payload.university_name.strip()
    clean_reg = payload.regulation.strip().upper()
    clean_dept = payload.department.strip().upper()

    if not payload.use_default and not payload.subjects:
        raise HTTPException(
            status_code=400,
            detail="Please add at least one subject to your syllabus, or choose the default Core CS template.",
        )

    catalog_subjects_for_share: List[Dict[str, Any]] = []

    with db_session() as conn:
        old_syl = conn.execute("SELECT syllabus_id FROM students WHERE id = ?", (sid,)).fetchone()
        old_syl_id = old_syl["syllabus_id"] if old_syl else None

        new_syl_id: Optional[int] = None
        if not payload.use_default:
            cur = conn.execute(
                """
                INSERT INTO syllabi (
                    owner_student_id, college_name, university_name, regulation,
                    department, year_of_study, semester, source_type, source_url,
                    source_filename, confirmed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                """,
                (
                    sid, clean_college, clean_univ, clean_reg, clean_dept,
                    payload.year_of_study, payload.semester, payload.source_type,
                    payload.source_url.strip(), payload.source_filename.strip(),
                ),
            )
            new_syl_id = int(cur.lastrowid)

            used_codes = set()
            for idx, subj in enumerate(payload.subjects[:16], start=1):
                raw_code = "".join(ch for ch in subj.code.upper() if ch.isalnum()) or f"SUB{idx:02d}"
                code = raw_code
                suffix = 1
                while code in used_codes:
                    suffix += 1
                    code = f"{raw_code[:12]}{suffix}"
                used_codes.add(code)

                s_name = subj.name.strip()
                s_short = (subj.short_name or "").strip().upper()[:12]
                if not s_short:
                    words = [w for w in s_name.replace("&", " ").split() if len(w) > 2]
                    s_short = ("".join(w[0].upper() for w in words[:4]) if len(words) >= 2 else s_name[:6].upper()) or code[:6]

                s_cur = conn.execute(
                    """
                    INSERT INTO subjects (syllabus_id, code, short_name, name, department, credits, description)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (new_syl_id, code, s_short, s_name, clean_dept, subj.credits, f"{clean_college} {clean_reg}".strip()),
                )
                subj_id = int(s_cur.lastrowid)

                topics_in = subj.topics[:20] if subj.topics else [
                    SyllabusTopicDraft(name=f"{s_name[:50]} Fundamentals", difficulty_level=1, key_concepts=s_name),
                ]
                seen_t = set()
                saved_topics_list: List[Dict[str, Any]] = []
                for t in topics_in:
                    t_name = t.name.strip()
                    if not t_name or t_name.lower() in seen_t:
                        continue
                    seen_t.add(t_name.lower())
                    conn.execute(
                        """
                        INSERT INTO topics (subject_id, name, difficulty_level, prerequisites, key_concepts)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            subj_id, t_name[:95], t.difficulty_level,
                            t.prerequisites.strip(), (t.key_concepts or t_name).strip(),
                        ),
                    )
                    saved_topics_list.append(
                        {
                            "name": t_name[:95],
                            "difficulty_level": t.difficulty_level,
                            "prerequisites": t.prerequisites.strip(),
                            "key_concepts": (t.key_concepts or t_name).strip(),
                        }
                    )
                catalog_subjects_for_share.append(
                    {
                        "code": code,
                        "short_name": s_short,
                        "name": s_name,
                        "credits": subj.credits,
                        "topics": saved_topics_list,
                    }
                )

            # Save college & syllabus structure (NO personal data) so the next student sees it!
            if payload.share_college_directory and clean_college and catalog_subjects_for_share:
                cat_key = _make_catalog_key(clean_college, clean_reg, clean_dept, payload.year_of_study, payload.semester)
                conn.execute(
                    """
                    INSERT OR REPLACE INTO college_catalog (
                        catalog_key, college_name, affiliating_university, regulation,
                        department, year_of_study, semester, source_filename,
                        subjects_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                    """,
                    (
                        cat_key, clean_college, clean_univ, clean_reg, clean_dept,
                        payload.year_of_study, payload.semester, payload.source_filename.strip(),
                        json.dumps(catalog_subjects_for_share),
                    ),
                )

        conn.execute(
            """
            UPDATE students
            SET college_name = ?, regulation = ?, department = ?,
                year_of_study = ?, semester = ?, syllabus_id = ?, syllabus_confirmed = 1
            WHERE id = ?
            """,
            (clean_college, clean_reg, clean_dept, payload.year_of_study, payload.semester, new_syl_id, sid),
        )

        if old_syl_id is not None and old_syl_id != new_syl_id:
            conn.execute(
                "DELETE FROM syllabi WHERE id = ? AND owner_student_id = ?",
                (old_syl_id, sid),
            )

    if not payload.use_default and payload.share_college_directory and clean_college and catalog_subjects_for_share:
        cat_key = _make_catalog_key(clean_college, clean_reg, clean_dept, payload.year_of_study, payload.semester)
        firestore_sync.save_college_catalog_entry(
            {
                "catalog_key": cat_key,
                "college_name": clean_college,
                "affiliating_university": clean_univ,
                "regulation": clean_reg,
                "department": clean_dept,
                "year_of_study": payload.year_of_study,
                "semester": payload.semester,
                "source_filename": payload.source_filename.strip(),
                "subjects": catalog_subjects_for_share,
            }
        )

    firestore_sync.sync_student(sid)
    report = ml_engine.analyze_student(sid)
    curriculum = _fetch_curriculum_for_syllabus(new_syl_id)
    report["session"] = auth["session"]
    return {
        "student": report["student"],
        "curriculum": curriculum,
        "report": report,
        "session": auth["session"],
    }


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
            headers={"Content-Disposition": f'attachment; filename="nexbodh_{roll}_report.json"'},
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
        headers={"Content-Disposition": f'attachment; filename="nexbodh_{roll}_report.csv"'},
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
    firestore_sync.sync_student(sid)
    return {"resource_id": resource_id, "status": payload.status}


@app.post("/api/me/checklist/{topic_id}")
def toggle_my_checklist(
    topic_id: int,
    payload: ChecklistToggle,
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    sid = auth["student"]["id"]
    with db_session() as conn:
        _assert_topic_allowed(conn, topic_id, auth["student"].get("syllabus_id"))
        conn.execute(
            """
            INSERT INTO study_plan_checks (student_id, topic_id, completed, updated_at)
            VALUES (?, ?, ?, datetime('now'))
            ON CONFLICT(student_id, topic_id) DO UPDATE SET completed = excluded.completed, updated_at = datetime('now')
            """,
            (sid, topic_id, 1 if payload.completed else 0),
        )
    firestore_sync.sync_student(sid)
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
        t = _assert_topic_allowed(conn, topic_id, auth["student"].get("syllabus_id"))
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
    firestore_sync.sync_student(sid)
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
        topic = _assert_topic_allowed(conn, payload.topic_id, auth["student"].get("syllabus_id"))
        if topic["subject_id"] != payload.subject_id:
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

    firestore_sync.sync_student(sid)
    ml_engine.train()
    return {"id": score_id, "percentage": pct, "session": auth["session"]}


@app.delete("/api/scores/{score_id}")
def delete_my_score(score_id: int, auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    sid = auth["student"]["id"]
    with db_session() as conn:
        cur = conn.execute("DELETE FROM quiz_scores WHERE id = ? AND student_id = ?", (score_id, sid))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Score record not found in your profile.")
    firestore_sync.sync_student(sid)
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
        stu_syl_id = auth["student"].get("syllabus_id")
        if stu_syl_id is not None:
            subj_rows = conn.execute("SELECT * FROM subjects WHERE syllabus_id = ?", (stu_syl_id,)).fetchall()
            topics_all = conn.execute(
                "SELECT t.* FROM topics t JOIN subjects s ON t.subject_id = s.id WHERE s.syllabus_id = ?",
                (stu_syl_id,),
            ).fetchall()
        else:
            subj_rows = conn.execute("SELECT * FROM subjects WHERE syllabus_id IS NULL").fetchall()
            topics_all = conn.execute(
                "SELECT t.* FROM topics t JOIN subjects s ON t.subject_id = s.id WHERE s.syllabus_id IS NULL"
            ).fetchall()
        subjects = {r["code"].upper(): r for r in subj_rows}
        subjects_by_short = {r["short_name"].upper(): r for r in subj_rows}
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

    if inserted > 0:
        firestore_sync.sync_student(student_id)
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
                t_row = _assert_topic_allowed(conn, topic_id, auth["student"].get("syllabus_id"))
                chosen_gap = {
                    "topic_id": t_row["id"],
                    "topic_name": t_row["name"],
                    "subject_id": t_row["subject_id"],
                    "subject_short": t_row["short_name"],
                    "subject_name": t_row["subject_name"],
                    "mastery_score": None,
                }
    elif report["weak_topics"]:
        chosen_gap = report["weak_topics"][0]
    elif report["all_topic_gaps"]:
        chosen_gap = report["all_topic_gaps"][0]
    else:
        with db_session() as conn:
            stu_syl = auth["student"].get("syllabus_id")
            if stu_syl is not None:
                t_row = conn.execute(
                    """
                    SELECT t.id AS topic_id, t.name AS topic_name, s.id AS subject_id,
                           s.short_name AS subject_short, s.name AS subject_name
                    FROM topics t JOIN subjects s ON t.subject_id = s.id
                    WHERE s.syllabus_id = ? LIMIT 1
                    """,
                    (stu_syl,),
                ).fetchone()
            else:
                t_row = conn.execute(
                    """
                    SELECT t.id AS topic_id, t.name AS topic_name, s.id AS subject_id,
                           s.short_name AS subject_short, s.name AS subject_name
                    FROM topics t JOIN subjects s ON t.subject_id = s.id
                    WHERE s.syllabus_id IS NULL LIMIT 1
                    """
                ).fetchone()
            if not t_row:
                raise HTTPException(status_code=404, detail="No topics found in your syllabus yet.")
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
        t = _assert_topic_allowed(conn, payload.topic_id, auth["student"].get("syllabus_id"))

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

    firestore_sync.sync_student(sid)
    ml_engine.train()
    report = ml_engine.analyze_student(sid)
    report["session"] = auth["session"]
    return {"percentage": pct, "report": report}


@app.get("/api/practice/diagnostic")
def generate_diagnostic_quiz(auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    stu_syl = auth["student"].get("syllabus_id")
    with db_session() as conn:
        if stu_syl is not None:
            subjects = [dict(r) for r in conn.execute("SELECT * FROM subjects WHERE syllabus_id = ? ORDER BY code", (stu_syl,)).fetchall()]
            topics = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT t.* FROM topics t JOIN subjects s ON t.subject_id = s.id
                    WHERE s.syllabus_id = ? ORDER BY t.subject_id, t.difficulty_level, t.id
                    """,
                    (stu_syl,),
                ).fetchall()
            ]
        else:
            subjects = [dict(r) for r in conn.execute("SELECT * FROM subjects WHERE syllabus_id IS NULL ORDER BY code").fetchall()]
            topics = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT t.* FROM topics t JOIN subjects s ON t.subject_id = s.id
                    WHERE s.syllabus_id IS NULL ORDER BY t.subject_id, t.difficulty_level, t.id
                    """
                ).fetchall()
            ]

    by_subj: Dict[int, List[Dict[str, Any]]] = {}
    for t in topics:
        by_subj.setdefault(t["subject_id"], []).append(t)

    questions = []
    rng = random.Random()
    for idx, s in enumerate(subjects[:8], start=1):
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
        primary["quiz_mode"] = qz.get("quiz_mode", "mcq")
        questions.append(primary)

    return {"mode": "diagnostic", "total_questions": len(questions), "questions": questions}


@app.post("/api/practice/diagnostic/submit")
def submit_diagnostic_quiz(payload: DiagnosticSubmit, auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    if not payload.answers:
        raise HTTPException(status_code=400, detail="No diagnostic answers submitted.")
    sid = auth["student"]["id"]
    stu_syl = auth["student"].get("syllabus_id")
    with db_session() as conn:
        today_str = date.today().isoformat()
        per_subj_mins = round(max(1.5, payload.time_spent_secs / 60.0 / len(payload.answers)), 1)
        for item in payload.answers:
            t_row = _assert_topic_allowed(conn, item.topic_id, stu_syl)
            pct = 88.0 if item.correct else 38.0
            score = round((pct / 100.0) * 20.0, 1)
            code = t_row["code"]
            tname = t_row["name"].split("&")[0].strip()
            conn.execute(
                """
                INSERT INTO quiz_scores (
                    student_id, subject_id, topic_id, assessment_title, assessment_type,
                    score, max_score, percentage, time_spent_mins, attendance_at_quiz, taken_date
                ) VALUES (?, ?, ?, ?, 'Diagnostic', ?, 20.0, ?, ?, ?, ?)
                """,
                (
                    sid, t_row["subject_id"], t_row["id"],
                    f"{code} Quick Diagnostic: {tname}",
                    score, pct, per_subj_mins, float(auth["student"]["attendance_pct"]), today_str,
                ),
            )

    correct_count = sum(1 for a in payload.answers if a.correct)
    firestore_sync.sync_student(sid)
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
# Static Frontend Serving, PWA Manifest/SW & Privacy Policy
# ---------------------------------------------------------------------

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/manifest.json", include_in_schema=False)
def serve_manifest():
    f = FRONTEND_DIR / "manifest.json"
    if f.exists():
        return FileResponse(str(f), media_type="application/manifest+json")
    return JSONResponse({"error": "manifest missing"}, status_code=404)


@app.get("/sw.js", include_in_schema=False)
def serve_sw():
    f = FRONTEND_DIR / "sw.js"
    if f.exists():
        return FileResponse(
            str(f),
            media_type="application/javascript",
            headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"},
        )
    return PlainTextResponse("", status_code=404)


@app.get("/privacy")
def serve_privacy():
    f = FRONTEND_DIR / "privacy.html"
    if f.exists():
        return FileResponse(str(f))
    return JSONResponse({"message": "Privacy policy coming soon."})


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return PlainTextResponse("", status_code=204)


@app.get("/")
def serve_index():
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return JSONResponse({"message": "Nexbodh API is running."})
