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

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .auth import (
    REMEMBER_ME_DAYS,
    SESSION_TIMEOUT_MINUTES,
    cleanup_expired_sessions,
    create_session,
    hash_password,
    is_admin_email,
    require_admin,
    require_auth,
    require_auth_no_touch,
    revoke_session,
    sanitize_student,
    verify_current_password,
    verify_password,
)
from . import activity, courses, email_otp, firestore_sync, gemini_client, youtube_lectures
from .database import db_session, init_db
from .ml_engine import ml_engine
from .question_generator import generate_practice_quiz
from .seed_data import seed_database
from .syllabus_fetcher import list_known_portals, lookup_syllabus_from_web
from .syllabus_parser import extract_text_from_pdf, parse_syllabus_pdf, parse_syllabus_text

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
# Generous technical guardrails only (no artificial daily caps on AI Tutor or Notes)
MAX_SYLLABUS_PDF_BYTES = 25 * 1024 * 1024  # 25 MB
MAX_NOTES_PDF_BYTES = 50 * 1024 * 1024     # 50 MB


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    seed_database(force=False)
    firestore_sync.hydrate_all_from_firestore()
    # Ensure every existing uploaded syllabus has YouTube lecture resources for all topics
    with db_session() as conn:
        for sr in conn.execute("SELECT id, COALESCE(program, 'B.Tech') AS program FROM syllabi").fetchall():
            youtube_lectures.populate_syllabus_resources(conn, int(sr["id"]), str(sr["program"] or ""))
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
    role: str = Field(default="student", pattern="^(student|admin)$")
    program: str = Field(default="B.Tech", min_length=2, max_length=24)
    department: str = Field(default="CSE", min_length=2, max_length=24)
    year_of_study: int = Field(default=2, ge=1, le=4)
    semester: int = Field(default=1, ge=1, le=2)
    college_name: str = Field(default="", max_length=160)
    regulation: str = Field(default="", max_length=40)
    target_score: float = Field(default=82.0, ge=40.0, le=100.0)
    attendance_pct: float = Field(default=82.0, ge=0.0, le=100.0)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=1, max_length=128)
    remember_me: bool = False


class VerifyPasswordRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=128)


class ForgotPasswordEmailRequest(BaseModel):
    email: str = Field(..., min_length=4, max_length=120)


class ForgotPasswordVerifyRequest(BaseModel):
    email: str = Field(..., min_length=4, max_length=120)
    otp: str = Field(..., min_length=6, max_length=6)


class ForgotPasswordResetRequest(BaseModel):
    email: str = Field(..., min_length=4, max_length=120)
    reset_token: str = Field(..., min_length=16, max_length=128)
    new_password: str = Field(..., min_length=6, max_length=128)
    confirm_password: str = Field(..., min_length=6, max_length=128)


class SettingsUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    program: Optional[str] = Field(default=None, min_length=2, max_length=24)
    department: Optional[str] = Field(default=None, min_length=2, max_length=24)
    year_of_study: Optional[int] = Field(default=None, ge=1, le=4)
    semester: Optional[int] = Field(default=None, ge=1, le=2)
    college_name: Optional[str] = Field(default=None, max_length=160)
    regulation: Optional[str] = Field(default=None, max_length=40)
    target_score: Optional[float] = Field(default=None, ge=40.0, le=100.0)
    attendance_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    current_password: Optional[str] = Field(default=None, max_length=128)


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
    program: str = Field(default="B.Tech", min_length=2, max_length=24)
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
    program: str = Field(default="B.Tech", min_length=2, max_length=24)
    department: str = Field(default="CSE", min_length=2, max_length=24)
    year_of_study: int = Field(default=2, ge=1, le=4)
    semester: int = Field(default=1, ge=1, le=2)
    source_type: str = Field(default="pdf_upload", pattern="^(default|pdf_upload|college_website|manual|community_catalog)$")
    source_url: str = Field(default="", max_length=500)
    source_filename: str = Field(default="", max_length=200)
    use_default: bool = False
    share_college_directory: bool = True
    subjects: List[SyllabusSubjectDraft] = Field(default_factory=list)
    current_password: Optional[str] = Field(default=None, max_length=128)


class NotesTextRequest(BaseModel):
    title: str = Field(default="Exam Revision Notes", min_length=2, max_length=140)
    subject_name: str = Field(default="General", max_length=100)
    text: str = Field(..., min_length=40, max_length=200000)
    language_mode: str = Field(default="english", pattern="^(english|tenglish|telugu)$")


class TutorAskRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    subject_name: str = Field(default="", max_length=100)
    language_mode: str = Field(default="auto", pattern="^(auto|english|tenglish|telugu)$")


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
        "version": "4.0.0",
        "session_timeout_minutes": SESSION_TIMEOUT_MINUTES,
        "ai_configured": gemini_client.is_configured(),
        "ai_model": gemini_client.get_model_name(),
        "otp_configured": email_otp.is_smtp_configured(),
        "persistent_storage": firestore_sync.get_status(),
        "model_trained_at": bundle.trained_at,
    }


@app.get("/api/courses")
def list_supported_courses() -> Dict[str, Any]:
    """Return all supported programs (B.Tech, BCA, BBA, B.Com, MCA) and their specializations."""
    return courses.get_catalog_payload()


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
    prog = (meta or {}).get("program", "")
    youtube_lectures.attach_youtube_urls_to_subjects(subjects, prog)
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

    is_admin_reg = payload.role == "admin"
    if is_admin_reg and not is_admin_email(clean_email):
        raise HTTPException(
            status_code=403,
            detail="Only authorized admin emails can register as Admin. Please select Student instead.",
        )
    # Also auto-confirm syllabus for authorized admin emails even if they left role on Student
    skip_syllabus = is_admin_reg or is_admin_email(clean_email)

    pw_hash = hash_password(payload.password)
    initials = "".join(part[0].upper() for part in clean_name.split()[:2] if part) or "ST"
    roll_prefix = "ADM" if is_admin_reg else "NXB"
    roll_no = f"{roll_prefix}{initials}{random.randint(1000, 9999)}"

    # Check Firestore before creating to avoid duplicate emails across cold restarts
    firestore_sync.hydrate_user_by_email(clean_email)

    clean_program = "Admin" if is_admin_reg else courses.normalize_program(payload.program)
    clean_dept = "ADMIN" if is_admin_reg else payload.department.strip().upper()
    clean_year = 1 if is_admin_reg else courses.clamp_year(clean_program, payload.year_of_study)
    clean_sem = 1 if is_admin_reg else payload.semester
    clean_college = "" if is_admin_reg else payload.college_name.strip()
    clean_reg = "" if is_admin_reg else payload.regulation.strip().upper()

    try:
        with db_session() as conn:
            while conn.execute("SELECT 1 FROM students WHERE roll_no = ?", (roll_no,)).fetchone():
                roll_no = f"{roll_prefix}{initials}{random.randint(1000, 9999)}"
            cur = conn.execute(
                """
                INSERT INTO students (
                    roll_no, name, email, password_hash, program, department, year_of_study, semester,
                    college_name, regulation, syllabus_id, syllabus_confirmed,
                    attendance_pct, target_score, timeout_minutes, is_demo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, 0)
                """,
                (
                    roll_no,
                    clean_name,
                    clean_email,
                    pw_hash,
                    clean_program,
                    clean_dept,
                    clean_year,
                    clean_sem,
                    clean_college,
                    clean_reg,
                    1 if skip_syllabus else 0,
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
    activity.log_activity(
        student_id,
        "register_admin" if is_admin_reg else "register",
        (
            "Created Admin account"
            if is_admin_reg
            else f"Joined {clean_program} · {clean_dept} (Y{clean_year} S{clean_sem}) — {clean_college or 'College TBD'}"
        ),
        metadata={"role": payload.role, "program": clean_program, "department": clean_dept, "college": clean_college},
        user_email=clean_email,
        user_name=clean_name,
    )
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
    session_bundle = create_session(student["id"], remember_me=payload.remember_me)
    activity.log_activity(
        student["id"],
        "login",
        f"Signed in ({student.get('program') or 'B.Tech'} · {student.get('department') or ''}, {'7-day Remember Me' if payload.remember_me else f'{SESSION_TIMEOUT_MINUTES}m session'})",
        user_email=student["email"],
        user_name=student["name"],
    )
    report = ml_engine.analyze_student(student["id"])
    return {
        "token": session_bundle["token"],
        "student": sanitize_student(student),
        "session": {k: v for k, v in session_bundle.items() if k != "token"},
        "report": report,
    }


@app.post("/api/auth/forgot-password/send-otp")
def forgot_password_send_otp(payload: ForgotPasswordEmailRequest) -> Dict[str, Any]:
    """Send a 6-digit password reset OTP to the registered email via SMTP TLS."""
    clean_email = payload.email.strip().lower()
    if "@" not in clean_email:
        raise HTTPException(status_code=400, detail="Please enter a valid registered email address.")
    if not email_otp.is_smtp_configured():
        raise HTTPException(
            status_code=503,
            detail="Email OTP service is not configured on the server yet. Please configure SMTP_USER and SMTP_PASS.",
        )

    with db_session() as conn:
        row = conn.execute("SELECT id, name, email FROM students WHERE LOWER(email) = ?", (clean_email,)).fetchone()
    if not row:
        if firestore_sync.hydrate_user_by_email(clean_email):
            with db_session() as conn:
                row = conn.execute("SELECT id, name, email FROM students WHERE LOWER(email) = ?", (clean_email,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="No account found with this registered email address.")

    import secrets as _secrets
    import time as _time
    now = _time.time()
    otp = email_otp.generate_otp()
    salt = _secrets.token_hex(16)
    otp_hash = email_otp.hash_otp(clean_email, otp, salt)

    # Send email BEFORE saving so failed delivery never overwrites an existing working OTP
    email_otp.send_otp_email(row["email"], otp, row["name"])

    with db_session() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO password_reset_otps (
                email, otp_salt, otp_hash, attempts, expires_at, verified, reset_token, reset_expires_at, created_at
            ) VALUES (?, ?, ?, 0, ?, 0, '', 0, ?)
            """,
            (clean_email, salt, otp_hash, now + email_otp.OTP_TTL_SECONDS, now),
        )
    activity.log_activity(int(row["id"]), "otp_sent", "Requested password reset OTP via email", user_email=row["email"], user_name=row["name"])
    return {"sent": True, "expires_in_minutes": 10, "message": f"A 6-digit OTP has been sent to {clean_email}."}


@app.post("/api/auth/forgot-password/verify-otp")
def forgot_password_verify_otp(payload: ForgotPasswordVerifyRequest) -> Dict[str, Any]:
    """Verify the 6-digit email OTP and issue a short-lived single-use reset token."""
    import secrets as _secrets
    import time as _time
    clean_email = payload.email.strip().lower()
    clean_otp = "".join(ch for ch in payload.otp if ch.isdigit())
    if len(clean_otp) != 6:
        raise HTTPException(status_code=400, detail="Please enter the 6-digit OTP code.")

    now = _time.time()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM password_reset_otps WHERE email = ?", (clean_email,)).fetchone()
        if not row:
            raise HTTPException(status_code=400, detail="No active OTP found for this email. Please request a new OTP.")
        if now >= float(row["expires_at"]):
            conn.execute("DELETE FROM password_reset_otps WHERE email = ?", (clean_email,))
            raise HTTPException(status_code=400, detail="This OTP has expired. Please request a new OTP.")
        if int(row["attempts"]) >= email_otp.MAX_OTP_ATTEMPTS:
            conn.execute("DELETE FROM password_reset_otps WHERE email = ?", (clean_email,))
            raise HTTPException(status_code=429, detail="Too many wrong OTP attempts. Please request a new OTP.")

        if not email_otp.verify_otp_hash(clean_email, clean_otp, row["otp_salt"], row["otp_hash"]):
            new_attempts = int(row["attempts"]) + 1
            if new_attempts >= email_otp.MAX_OTP_ATTEMPTS:
                conn.execute("DELETE FROM password_reset_otps WHERE email = ?", (clean_email,))
                raise HTTPException(status_code=429, detail="Too many wrong OTP attempts. Please request a new OTP.")
            conn.execute("UPDATE password_reset_otps SET attempts = ? WHERE email = ?", (new_attempts, clean_email))
            rem = email_otp.MAX_OTP_ATTEMPTS - new_attempts
            raise HTTPException(status_code=400, detail=f"Invalid OTP. {rem} attempt(s) remaining.")

        reset_token = _secrets.token_urlsafe(32)
        conn.execute(
            "UPDATE password_reset_otps SET verified = 1, reset_token = ?, reset_expires_at = ? WHERE email = ?",
            (reset_token, now + email_otp.RESET_TOKEN_TTL_SECONDS, clean_email),
        )
    return {"verified": True, "reset_token": reset_token, "message": "OTP verified! You can now set a new password."}


@app.post("/api/auth/forgot-password/reset")
def forgot_password_reset(payload: ForgotPasswordResetRequest) -> Dict[str, Any]:
    """Reset the user's password only after valid OTP verification."""
    import hmac as _hmac
    import time as _time
    clean_email = payload.email.strip().lower()
    if payload.new_password != payload.confirm_password:
        raise HTTPException(status_code=400, detail="Passwords do not match. Please re-enter carefully.")

    now = _time.time()
    with db_session() as conn:
        otp_row = conn.execute("SELECT * FROM password_reset_otps WHERE email = ?", (clean_email,)).fetchone()
        if not otp_row or not int(otp_row["verified"]) or not otp_row["reset_token"]:
            raise HTTPException(status_code=403, detail="Please verify the OTP sent to your email before changing your password.")
        if now >= float(otp_row["reset_expires_at"]):
            conn.execute("DELETE FROM password_reset_otps WHERE email = ?", (clean_email,))
            raise HTTPException(status_code=400, detail="Password reset session expired. Please request a new OTP.")
        if not _hmac.compare_digest(otp_row["reset_token"], payload.reset_token):
            raise HTTPException(status_code=403, detail="Invalid password reset token.")

        st_row = conn.execute("SELECT id, name, email FROM students WHERE LOWER(email) = ?", (clean_email,)).fetchone()
        if not st_row:
            raise HTTPException(status_code=404, detail="Account not found.")
        sid = int(st_row["id"])
        new_hash = hash_password(payload.new_password)
        conn.execute("UPDATE students SET password_hash = ? WHERE id = ?", (new_hash, sid))
        # Revoke all existing sessions for security
        tok_rows = conn.execute("SELECT token FROM sessions WHERE student_id = ?", (sid,)).fetchall()
        conn.execute("DELETE FROM sessions WHERE student_id = ?", (sid,))
        conn.execute("DELETE FROM password_reset_otps WHERE email = ?", (clean_email,))

    for tr in tok_rows:
        firestore_sync.delete_session(tr["token"])
    firestore_sync.sync_student(sid)
    activity.log_activity(sid, "password_reset", "Password reset successfully after Email OTP verification", user_email=st_row["email"], user_name=st_row["name"])
    return {"reset": True, "message": "Password changed successfully! Please sign in with your new password."}


@app.get("/api/auth/me")
def get_me(auth: Dict[str, Any] = Depends(require_auth_no_touch)) -> Dict[str, Any]:
    """Return active student and remaining timeout without resetting inactivity clock."""
    return {"student": auth["student"], "session": auth["session"]}


@app.post("/api/auth/heartbeat")
def heartbeat(auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    """Extend the student's session timer after genuine user activity."""
    return {"student": auth["student"], "session": auth["session"]}


@app.post("/api/auth/verify-password")
def verify_my_password(
    payload: VerifyPasswordRequest,
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    """Step-up password verification check before performing sensitive actions."""
    verify_current_password(auth["student"]["id"], payload.password, action_label="this sensitive action")
    return {"verified": True}


@app.put("/api/auth/settings")
def update_settings(
    payload: SettingsUpdateRequest,
    x_confirm_password: Optional[str] = Header(default=None, alias="X-Confirm-Password"),
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    sid = auth["student"]["id"]
    verify_current_password(sid, payload.current_password or x_confirm_password, action_label="profile settings update")
    updates: List[str] = []
    params: List[Any] = []
    effective_prog = courses.normalize_program(payload.program or auth["student"].get("program"))
    if payload.name is not None:
        updates.append("name = ?")
        params.append(payload.name.strip())
    if payload.program is not None:
        updates.append("program = ?")
        params.append(effective_prog)
    if payload.department is not None:
        updates.append("department = ?")
        params.append(payload.department.strip().upper())
    if payload.year_of_study is not None:
        updates.append("year_of_study = ?")
        params.append(courses.clamp_year(effective_prog, payload.year_of_study))
    elif payload.program is not None:
        updates.append("year_of_study = ?")
        params.append(courses.clamp_year(effective_prog, auth["student"].get("year_of_study", 1)))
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
        activity.log_activity(sid, "settings_updated", f"Updated profile settings ({effective_prog})")

    report = ml_engine.analyze_student(sid)
    report["student"]["is_admin"] = is_admin_email(report["student"].get("email"))
    return {"student": report["student"], "session": auth["session"], "report": report}


@app.post("/api/auth/logout")
def logout_student(auth: Dict[str, Any] = Depends(require_auth_no_touch)) -> Dict[str, Any]:
    activity.log_activity(
        auth["student"]["id"],
        "logout",
        "Signed out manually",
        user_email=auth["student"]["email"],
        user_name=auth["student"]["name"],
    )
    revoke_session(auth["token"])
    return {"logged_out": True}


@app.delete("/api/auth/account")
def delete_my_account(
    payload: DeleteAccountRequest,
    auth: Dict[str, Any] = Depends(require_auth_no_touch),
) -> Dict[str, Any]:
    """Permanently delete the signed-in student account and all private syllabus/score data."""
    sid = auth["student"]["id"]
    verify_current_password(sid, payload.password, action_label="account deletion")
    with db_session() as conn:
        row = conn.execute("SELECT id, name, email FROM students WHERE id = ?", (sid,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Account not found.")
        email_to_delete = row["email"]
        name_to_log = row["name"]
        # ON DELETE CASCADE removes private syllabi, subjects, topics, scores, sessions, notes, tutor chats, streaks
        conn.execute("DELETE FROM students WHERE id = ?", (sid,))
    activity.log_activity(None, "account_deleted", "Account permanently deleted by user", user_email=email_to_delete, user_name=name_to_log)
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
    parsed["program"] = auth["student"].get("program", "B.Tech")
    parsed["year_of_study"] = req_year
    parsed["semester"] = req_sem
    parsed["private"] = True
    youtube_lectures.attach_youtube_urls_to_subjects(parsed.get("subjects") or [], parsed["program"])
    for sec in parsed.get("detected_sections") or []:
        youtube_lectures.attach_youtube_urls_to_subjects(sec.get("subjects") or [], parsed["program"])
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
    parsed["program"] = auth["student"].get("program", "B.Tech")
    parsed["year_of_study"] = req_year
    parsed["semester"] = req_sem
    parsed["private"] = True
    youtube_lectures.attach_youtube_urls_to_subjects(parsed.get("subjects") or [], parsed["program"])
    for sec in parsed.get("detected_sections") or []:
        youtube_lectures.attach_youtube_urls_to_subjects(sec.get("subjects") or [], parsed["program"])
    return parsed


def _make_catalog_key(college_name: str, program: str, regulation: str, dept: str, year: int, sem: int) -> str:
    c_norm = "".join(ch for ch in (college_name or "").lower() if ch.isalnum())[:50]
    p_norm = "".join(ch for ch in (program or "btech").lower() if ch.isalnum())[:12]
    r_norm = "".join(ch for ch in (regulation or "").lower() if ch.isalnum())[:20] or "any"
    d_norm = "".join(ch for ch in (dept or "cse").lower() if ch.isalnum())[:12]
    return f"{c_norm}|{p_norm}|{r_norm}|{d_norm}|{year}-{sem}"


@app.post("/api/me/syllabus/lookup")
def lookup_my_college_syllabus(
    payload: SyllabusLookupRequest,
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    """Check community-added colleges first, then official university portals."""
    clean_college = payload.college_name.strip()
    clean_program = courses.normalize_program(payload.program)
    clean_year = courses.clamp_year(clean_program, payload.year_of_study)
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
                  AND UPPER(COALESCE(program, 'B.Tech')) = UPPER(?)
                  AND UPPER(department) = ?
                  AND year_of_study = ?
                  AND semester = ?
                ORDER BY CASE WHEN UPPER(regulation) = ? THEN 0 ELSE 1 END, updated_at DESC
                LIMIT 1
                """,
                (c_low, f"%{c_low}%", clean_program, clean_dept, clean_year, payload.semester, clean_reg),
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
                    "program": cat["program"] if "program" in cat.keys() else clean_program,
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
                        f"Found a saved syllabus for {cat['college_name']} ({clean_program} · Year {cat['year_of_study']} Sem {cat['semester']} {cat['department']})"
                        " added by an earlier student! Please confirm your college details and subjects before proceeding."
                    ),
                }

    # 2. Fall back to official university portal directory / safe HTTPS fetch
    res = lookup_syllabus_from_web(
        college_name=clean_college,
        department=f"{clean_program} {clean_dept}" if clean_program != "B.Tech" else clean_dept,
        year_of_study=clean_year,
        semester=payload.semester,
        regulation=clean_reg,
        syllabus_url=payload.syllabus_url,
        affiliating_university=payload.affiliating_university,
    )
    res["program"] = clean_program
    res["department"] = clean_dept
    res["source_type"] = "college_website"
    res["private"] = True
    return res


@app.post("/api/me/syllabus/confirm")
def confirm_my_syllabus(
    payload: SyllabusConfirmRequest,
    x_confirm_password: Optional[str] = Header(default=None, alias="X-Confirm-Password"),
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    """Persist confirmed college details & private syllabus; optionally save college+syllabus to directory."""
    if not payload.confirmed:
        raise HTTPException(
            status_code=400,
            detail="Please confirm that your college details and syllabus are accurate before proceeding.",
        )

    sid = auth["student"]["id"]
    if auth["student"].get("syllabus_confirmed"):
        verify_current_password(
            sid,
            payload.current_password or x_confirm_password,
            action_label="syllabus replacement",
        )
    clean_college = payload.college_name.strip()
    clean_univ = payload.university_name.strip()
    clean_reg = payload.regulation.strip().upper()
    clean_program = courses.normalize_program(payload.program)
    clean_year = courses.clamp_year(clean_program, payload.year_of_study)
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
                    program, department, year_of_study, semester, source_type, source_url,
                    source_filename, confirmed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                """,
                (
                    sid, clean_college, clean_univ, clean_reg, clean_program, clean_dept,
                    clean_year, payload.semester, payload.source_type,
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

            # Auto-add YouTube lecture resource for EVERY topic in this uploaded syllabus
            youtube_lectures.populate_syllabus_resources(conn, new_syl_id, clean_program)

            # Save college & syllabus structure (NO personal data) so the next student sees it!
            if payload.share_college_directory and clean_college and catalog_subjects_for_share:
                cat_key = _make_catalog_key(clean_college, clean_program, clean_reg, clean_dept, clean_year, payload.semester)
                conn.execute(
                    """
                    INSERT OR REPLACE INTO college_catalog (
                        catalog_key, college_name, affiliating_university, regulation,
                        program, department, year_of_study, semester, source_filename,
                        subjects_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                    """,
                    (
                        cat_key, clean_college, clean_univ, clean_reg, clean_program, clean_dept,
                        clean_year, payload.semester, payload.source_filename.strip(),
                        json.dumps(catalog_subjects_for_share),
                    ),
                )

        conn.execute(
            """
            UPDATE students
            SET college_name = ?, regulation = ?, program = ?, department = ?,
                year_of_study = ?, semester = ?, syllabus_id = ?, syllabus_confirmed = 1
            WHERE id = ?
            """,
            (clean_college, clean_reg, clean_program, clean_dept, clean_year, payload.semester, new_syl_id, sid),
        )

        if old_syl_id is not None and old_syl_id != new_syl_id:
            conn.execute(
                "DELETE FROM syllabi WHERE id = ? AND owner_student_id = ?",
                (old_syl_id, sid),
            )

    if not payload.use_default and payload.share_college_directory and clean_college and catalog_subjects_for_share:
        cat_key = _make_catalog_key(clean_college, clean_program, clean_reg, clean_dept, clean_year, payload.semester)
        firestore_sync.save_college_catalog_entry(
            {
                "catalog_key": cat_key,
                "college_name": clean_college,
                "affiliating_university": clean_univ,
                "regulation": clean_reg,
                "program": clean_program,
                "department": clean_dept,
                "year_of_study": clean_year,
                "semester": payload.semester,
                "source_filename": payload.source_filename.strip(),
                "subjects": catalog_subjects_for_share,
            }
        )
        activity.log_activity(sid, "catalog_added", f"Saved {clean_college} ({clean_program} · {clean_dept} Y{clean_year} S{payload.semester}) to directory")

    activity.log_activity(sid, "syllabus_confirmed", f"Confirmed {clean_program} syllabus ({len(catalog_subjects_for_share) or 'default'} subjects) via {payload.source_type}")
    firestore_sync.sync_student(sid)
    report = ml_engine.analyze_student(sid)
    curriculum = _fetch_curriculum_for_syllabus(new_syl_id)
    report["student"]["is_admin"] = is_admin_email(report["student"].get("email"))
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
    x_confirm_password: Optional[str] = Header(default=None, alias="X-Confirm-Password"),
    auth: Dict[str, Any] = Depends(require_auth),
):
    verify_current_password(auth["student"]["id"], x_confirm_password, action_label="data export")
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
        want = resource_type.strip().lower()
        aliases = {
            "video lecture": {"video lecture", "video"},
            "interactive lab": {"interactive lab", "lab"},
        }
        allowed = aliases.get(want, {want})
        filtered = [r for r in filtered if str(r.get("resource_type") or "").strip().lower() in allowed]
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
    if payload.completed:
        activity.record_learning_day(sid, "checklist")
    activity.log_activity(sid, "checklist_updated", f"Marked topic #{topic_id} {'completed' if payload.completed else 'incomplete'}")
    firestore_sync.sync_student(sid)
    return {"topic_id": topic_id, "completed": payload.completed, "streak": activity.compute_streaks(sid)}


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
    activity.record_learning_day(sid, "quiz")
    activity.log_activity(sid, "self_rate", f"Self-rated {t['code']} topic at {pct}%")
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

    activity.record_learning_day(sid, "quiz")
    activity.log_activity(sid, "score_logged", f"Logged {payload.assessment_type}: {payload.assessment_title.strip()} ({pct}%)")
    firestore_sync.sync_student(sid)
    ml_engine.train()
    return {"id": score_id, "percentage": pct, "streak": activity.compute_streaks(sid), "session": auth["session"]}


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

    activity.record_learning_day(sid, "practice")
    activity.log_activity(sid, "practice_completed", f"Completed practice quiz ({pct}%)")
    firestore_sync.sync_student(sid)
    ml_engine.train()
    report = ml_engine.analyze_student(sid)
    report["session"] = auth["session"]
    return {"percentage": pct, "streak": activity.compute_streaks(sid), "report": report}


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
    diag_pct = round((correct_count / len(payload.answers)) * 100.0, 1)
    activity.record_learning_day(sid, "practice")
    activity.log_activity(sid, "diagnostic_completed", f"Completed baseline diagnostic ({correct_count}/{len(payload.answers)} = {diag_pct}%)")
    firestore_sync.sync_student(sid)
    ml_engine.train()
    report = ml_engine.analyze_student(sid)
    report["session"] = auth["session"]
    return {
        "correct_answers": correct_count,
        "total_questions": len(payload.answers),
        "percentage": diag_pct,
        "streak": activity.compute_streaks(sid),
        "report": report,
    }


# ---------------------------------------------------------------------
# Daily Learning Streaks (IST Asia/Kolkata)
# ---------------------------------------------------------------------

@app.get("/api/me/streak")
def get_my_streak(auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    return activity.compute_streaks(auth["student"]["id"])


# ---------------------------------------------------------------------
# AI Exam Short Notes Generator (Gemini API only, private per student)
# ---------------------------------------------------------------------

def _serialize_note_row(r: sqlite3.Row, include_body: bool = True) -> Dict[str, Any]:
    out = {
        "id": int(r["id"]),
        "subject_name": r["subject_name"],
        "title": r["title"],
        "source_filename": r["source_filename"],
        "source_type": r["source_type"],
        "language_mode": r["language_mode"],
        "created_at": r["created_at"],
    }
    if include_body:
        try:
            out["notes"] = json.loads(r["notes_json"] or "{}")
        except Exception:
            out["notes"] = {}
    else:
        try:
            parsed = json.loads(r["notes_json"] or "{}")
            out["summary_preview"] = str(parsed.get("summary") or "")[:160]
            out["bullets_count"] = len(parsed.get("easy_bullets") or [])
            out["flashcards_count"] = len(parsed.get("flashcards") or [])
        except Exception:
            out["summary_preview"] = ""
            out["bullets_count"] = 0
            out["flashcards_count"] = 0
    return out


@app.get("/api/me/notes")
def list_my_short_notes(auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    sid = auth["student"]["id"]
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM short_notes WHERE student_id = ? ORDER BY id DESC",
            (sid,),
        ).fetchall()
    return {
        "ai_configured": gemini_client.is_configured(),
        "ai_model": gemini_client.get_model_name(),
        "notes": [_serialize_note_row(r, include_body=False) for r in rows],
    }


@app.get("/api/me/notes/{note_id}")
def get_my_short_note(note_id: int, auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    sid = auth["student"]["id"]
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM short_notes WHERE id = ? AND student_id = ?",
            (note_id, sid),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Short note not found.")
    return _serialize_note_row(row, include_body=True)


@app.delete("/api/me/notes/{note_id}")
def delete_my_short_note(
    note_id: int,
    x_confirm_password: Optional[str] = Header(default=None, alias="X-Confirm-Password"),
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    sid = auth["student"]["id"]
    verify_current_password(sid, x_confirm_password, action_label="note deletion")
    with db_session() as conn:
        cur = conn.execute("DELETE FROM short_notes WHERE id = ? AND student_id = ?", (note_id, sid))
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Short note not found.")
    firestore_sync.sync_student(sid)
    activity.log_activity(sid, "note_deleted", f"Deleted AI short note #{note_id}")
    return {"deleted": True, "id": note_id}


@app.post("/api/me/notes/generate-pdf", status_code=201)
async def generate_notes_from_pdf(
    file: UploadFile = File(...),
    title: str = Form(default=""),
    subject_name: str = Form(default="General"),
    language_mode: str = Form(default="english"),
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    filename = (file.filename or "notes.pdf").strip()
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Please upload a valid .pdf notes file.")
    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="Uploaded PDF file is empty.")
    if len(pdf_bytes) > MAX_NOTES_PDF_BYTES:
        raise HTTPException(status_code=413, detail="PDF exceeds 50 MB technical upload limit.")

    try:
        full_text, total_pages, is_scanned = extract_text_from_pdf(pdf_bytes, max_pages=120)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if is_scanned:
        raise HTTPException(
            status_code=400,
            detail="This PDF looks scanned (image-only). Please upload a text-selectable PDF or paste the text directly.",
        )

    lang = language_mode if language_mode in ("english", "tenglish", "telugu") else "english"
    clean_title = title.strip() or Path(filename).stem.replace("_", " ").replace("-", " ").title()[:100]
    clean_subj = subject_name.strip() or "General"
    program = auth["student"].get("program") or "B.Tech"

    generated = gemini_client.generate_exam_notes(
        title=clean_title,
        subject_name=clean_subj,
        source_text=full_text,
        language_mode=lang,
        program=program,
    )

    sid = auth["student"]["id"]
    excerpt_for_tutor = full_text[:12000]
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO short_notes (
                student_id, subject_name, title, source_filename, source_type,
                language_mode, notes_json, source_excerpt
            ) VALUES (?, ?, ?, ?, 'pdf', ?, ?, ?)
            """,
            (sid, clean_subj, clean_title, filename, lang, json.dumps(generated, ensure_ascii=False), excerpt_for_tutor),
        )
        note_id = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM short_notes WHERE id = ?", (note_id,)).fetchone()

    activity.record_learning_day(sid, "notes")
    activity.log_activity(sid, "notes_generated", f"Generated {lang} exam notes from PDF '{filename}' ({total_pages}p) — {clean_subj}")
    firestore_sync.sync_student(sid)
    out = _serialize_note_row(row, include_body=True)
    out["page_count"] = total_pages
    out["streak"] = activity.compute_streaks(sid)
    return out


@app.post("/api/me/notes/generate-text", status_code=201)
def generate_notes_from_text(
    payload: NotesTextRequest,
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    program = auth["student"].get("program") or "B.Tech"
    clean_title = payload.title.strip()
    clean_subj = payload.subject_name.strip() or "General"
    generated = gemini_client.generate_exam_notes(
        title=clean_title,
        subject_name=clean_subj,
        source_text=payload.text,
        language_mode=payload.language_mode,
        program=program,
    )

    sid = auth["student"]["id"]
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO short_notes (
                student_id, subject_name, title, source_filename, source_type,
                language_mode, notes_json, source_excerpt
            ) VALUES (?, ?, ?, '', 'text', ?, ?, ?)
            """,
            (
                sid, clean_subj, clean_title, payload.language_mode,
                json.dumps(generated, ensure_ascii=False), payload.text[:12000],
            ),
        )
        note_id = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM short_notes WHERE id = ?", (note_id,)).fetchone()

    activity.record_learning_day(sid, "notes")
    activity.log_activity(sid, "notes_generated", f"Generated {payload.language_mode} exam notes '{clean_title}' — {clean_subj}")
    firestore_sync.sync_student(sid)
    out = _serialize_note_row(row, include_body=True)
    out["streak"] = activity.compute_streaks(sid)
    return out


# ---------------------------------------------------------------------
# AI Personal Tutor & Doubt Solver Chatbot (Gemini API only, TF-IDF grounded)
# ---------------------------------------------------------------------

def _retrieve_notes_context(student_id: int, query: str, subject_name: str = "") -> str:
    """Lightweight TF-IDF retrieval over this student's own saved notes excerpts (no extra vector DB)."""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT title, subject_name, source_excerpt, notes_json FROM short_notes WHERE student_id = ? ORDER BY id DESC LIMIT 30",
            (student_id,),
        ).fetchall()
    if not rows:
        return ""
    docs: List[str] = []
    labels: List[str] = []
    for r in rows:
        if subject_name and r["subject_name"].lower() != subject_name.lower() and len(rows) > 3:
            continue
        blob = (r["source_excerpt"] or "")
        try:
            nj = json.loads(r["notes_json"] or "{}")
            blob = f"{nj.get('summary', '')}\n" + "\n".join(nj.get("easy_bullets") or []) + "\n" + blob
        except Exception:
            pass
        if blob.strip():
            docs.append(blob[:5000])
            labels.append(f"[{r['subject_name']} — {r['title']}]")
    if not docs:
        return ""
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity

        vec = TfidfVectorizer(stop_words="english", max_features=4000)
        mat = vec.fit_transform(docs + [query])
        sims = cosine_similarity(mat[-1], mat[:-1]).flatten()
        ranked = sorted(range(len(docs)), key=lambda i: sims[i], reverse=True)[:3]
        chunks = []
        for idx in ranked:
            if sims[idx] > 0.03 or idx == ranked[0]:
                chunks.append(f"{labels[idx]}\n{docs[idx][:3500]}")
        return "\n\n".join(chunks)
    except Exception:
        return f"{labels[0]}\n{docs[0][:3500]}"


@app.get("/api/me/tutor/history")
def get_tutor_history(auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    sid = auth["student"]["id"]
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, role, message, subject_name, language_mode, created_at FROM tutor_messages WHERE student_id = ? ORDER BY id ASC LIMIT 120",
            (sid,),
        ).fetchall()
    return {
        "ai_configured": gemini_client.is_configured(),
        "ai_model": gemini_client.get_model_name(),
        "messages": [dict(r) for r in rows],
    }


@app.post("/api/me/tutor/ask")
def ask_ai_tutor(
    payload: TutorAskRequest,
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    sid = auth["student"]["id"]
    st = auth["student"]

    curriculum = _fetch_curriculum_for_syllabus(st.get("syllabus_id"))
    subjects_list = [f"{s['name']} ({s['code']})" for s in (curriculum.get("subjects") or [])]
    report = ml_engine.analyze_student(sid)
    weak_topics = [
        f"{g.get('topic_name')} ({g.get('mastery_pct', 0):.0f}%)"
        for g in (report.get("topic_gaps") or [])[:6]
        if g.get("mastery_pct", 100) < 75
    ]

    with db_session() as conn:
        hist_rows = conn.execute(
            "SELECT role, message FROM tutor_messages WHERE student_id = ? ORDER BY id DESC LIMIT 12",
            (sid,),
        ).fetchall()
    history = [dict(r) for r in reversed(hist_rows)]

    notes_ctx = _retrieve_notes_context(sid, payload.message, payload.subject_name)
    reply = gemini_client.answer_student_doubt(
        question=payload.message,
        student_context={
            "program": st.get("program") or "B.Tech",
            "department": st.get("department") or "",
            "college_name": st.get("college_name") or "",
            "year_of_study": st.get("year_of_study") or 1,
            "semester": st.get("semester") or 1,
            "focus_subject": payload.subject_name.strip(),
            "subjects": subjects_list,
            "weak_topics": weak_topics,
        },
        notes_context=notes_ctx,
        history=history,
        language_mode=payload.language_mode,
    )

    with db_session() as conn:
        conn.execute(
            "INSERT INTO tutor_messages (student_id, role, message, subject_name, language_mode) VALUES (?, 'user', ?, ?, ?)",
            (sid, payload.message.strip(), payload.subject_name.strip(), payload.language_mode),
        )
        cur_a = conn.execute(
            "INSERT INTO tutor_messages (student_id, role, message, subject_name, language_mode) VALUES (?, 'assistant', ?, ?, ?)",
            (sid, reply, payload.subject_name.strip(), payload.language_mode),
        )
        msg_id = int(cur_a.lastrowid)

    activity.record_learning_day(sid, "tutor")
    activity.log_activity(
        sid,
        "tutor_asked",
        f"Asked doubt ({payload.language_mode}{' · ' + payload.subject_name.strip() if payload.subject_name.strip() else ''}): {payload.message.strip()[:80]}",
    )
    firestore_sync.sync_student(sid)
    return {
        "id": msg_id,
        "reply": reply,
        "used_notes_context": bool(notes_ctx),
        "streak": activity.compute_streaks(sid),
    }


@app.delete("/api/me/tutor/history")
def clear_tutor_history(
    x_confirm_password: Optional[str] = Header(default=None, alias="X-Confirm-Password"),
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    sid = auth["student"]["id"]
    verify_current_password(sid, x_confirm_password, action_label="chat history reset")
    with db_session() as conn:
        conn.execute("DELETE FROM tutor_messages WHERE student_id = ?", (sid,))
    firestore_sync.sync_student(sid)
    activity.log_activity(sid, "tutor_history_cleared", "Cleared AI Tutor chat history")
    return {"cleared": True}


# ---------------------------------------------------------------------
# Admin Users & Audit Log Dashboard (strictly guarded by require_admin)
# ---------------------------------------------------------------------

@app.get("/api/admin/overview")
def admin_overview(auth: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    import time as _time
    today_ist = activity.ist_today_str()
    now_ts = _time.time()

    with db_session() as conn:
        real_where = "LOWER(email) NOT LIKE '%@engcollege.edu' AND LOWER(email) != 'demo@nexbodh.app'"
        total_users = int(conn.execute(f"SELECT COUNT(*) FROM students WHERE {real_where}").fetchone()[0])
        active_sessions = int(conn.execute("SELECT COUNT(*) FROM sessions WHERE expires_at > ?", (now_ts,)).fetchone()[0])
        active_today = int(conn.execute("SELECT COUNT(DISTINCT student_id) FROM daily_activity WHERE activity_date = ?", (today_ist,)).fetchone()[0])
        total_quizzes = int(conn.execute(f"SELECT COUNT(*) FROM quiz_scores q JOIN students s ON q.student_id = s.id WHERE {real_where.replace('email', 's.email')}").fetchone()[0])
        total_notes = int(conn.execute("SELECT COUNT(*) FROM short_notes").fetchone()[0])
        total_doubts = int(conn.execute("SELECT COUNT(*) FROM tutor_messages WHERE role = 'user'").fetchone()[0])
        total_logs = int(conn.execute("SELECT COUNT(*) FROM activity_logs").fetchone()[0])
        total_colleges = int(conn.execute("SELECT COUNT(*) FROM college_catalog").fetchone()[0])

        prog_rows = conn.execute(
            f"SELECT COALESCE(program, 'B.Tech') AS program, COUNT(*) AS cnt FROM students WHERE {real_where} GROUP BY COALESCE(program, 'B.Tech') ORDER BY cnt DESC"
        ).fetchall()
        college_rows = conn.execute(
            f"SELECT CASE WHEN TRIM(college_name) = '' THEN 'Not Set' ELSE college_name END AS college, COUNT(*) AS cnt FROM students WHERE {real_where} GROUP BY college ORDER BY cnt DESC LIMIT 10"
        ).fetchall()

    return {
        "total_users": total_users,
        "active_sessions": active_sessions,
        "active_today_ist": active_today,
        "total_quizzes": total_quizzes,
        "total_notes": total_notes,
        "total_doubts": total_doubts,
        "total_logs": total_logs,
        "community_colleges": total_colleges,
        "ai_configured": gemini_client.is_configured(),
        "ai_model": gemini_client.get_model_name(),
        "persistent_storage": firestore_sync.get_status(),
        "by_program": [{"program": r["program"], "count": int(r["cnt"])} for r in prog_rows],
        "top_colleges": [{"college": r["college"], "count": int(r["cnt"])} for r in college_rows],
    }


@app.get("/api/admin/users")
def admin_list_users(
    q: str = Query(default="", max_length=120),
    program: str = Query(default="", max_length=24),
    auth: Dict[str, Any] = Depends(require_admin),
) -> Dict[str, Any]:
    conds = ["LOWER(s.email) NOT LIKE '%@engcollege.edu'", "LOWER(s.email) != 'demo@nexbodh.app'"]
    params: List[Any] = []
    if q.strip():
        like = f"%{q.strip().lower()}%"
        conds.append("(LOWER(s.name) LIKE ? OR LOWER(s.email) LIKE ? OR LOWER(s.college_name) LIKE ? OR LOWER(s.roll_no) LIKE ?)")
        params.extend([like, like, like, like])
    if program.strip():
        conds.append("UPPER(COALESCE(s.program, 'B.Tech')) = UPPER(?)")
        params.append(program.strip())

    with db_session() as conn:
        rows = conn.execute(
            f"""
            SELECT s.id, s.roll_no, s.name, s.email, COALESCE(s.program, 'B.Tech') AS program,
                   s.department, s.year_of_study, s.semester, s.college_name, s.regulation,
                   s.syllabus_confirmed, s.attendance_pct, s.target_score, s.created_at,
                   (SELECT COUNT(*) FROM quiz_scores q WHERE q.student_id = s.id) AS quizzes_count,
                   (SELECT ROUND(AVG(q.percentage), 1) FROM quiz_scores q WHERE q.student_id = s.id) AS avg_score,
                   (SELECT COUNT(*) FROM short_notes n WHERE n.student_id = s.id) AS notes_count,
                   (SELECT COUNT(*) FROM tutor_messages t WHERE t.student_id = s.id AND t.role = 'user') AS doubts_count,
                   (SELECT MAX(al.created_at_ist) FROM activity_logs al WHERE al.student_id = s.id) AS last_active_ist
            FROM students s
            WHERE {' AND '.join(conds)}
            ORDER BY s.id DESC
            """,
            params,
        ).fetchall()

    users: List[Dict[str, Any]] = []
    for r in rows:
        st = activity.compute_streaks(int(r["id"]))
        users.append(
            {
                "id": int(r["id"]),
                "roll_no": r["roll_no"],
                "name": r["name"],
                "email": r["email"],
                "program": r["program"],
                "department": r["department"],
                "year_of_study": int(r["year_of_study"] or 1),
                "semester": int(r["semester"] or 1),
                "college_name": r["college_name"] or "",
                "regulation": r["regulation"] or "",
                "syllabus_confirmed": bool(r["syllabus_confirmed"]),
                "quizzes_count": int(r["quizzes_count"] or 0),
                "avg_score": float(r["avg_score"]) if r["avg_score"] is not None else None,
                "notes_count": int(r["notes_count"] or 0),
                "doubts_count": int(r["doubts_count"] or 0),
                "current_streak": st["current_streak"],
                "longest_streak": st["longest_streak"],
                "active_today": st["active_today"],
                "last_active_ist": r["last_active_ist"] or "",
                "created_at": r["created_at"],
            }
        )
    return {"users": users, "total": len(users)}


@app.get("/api/admin/users/{user_id}/logs")
def admin_user_detail_logs(user_id: int, auth: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    with db_session() as conn:
        st_row = conn.execute(
            """
            SELECT id, roll_no, name, email, COALESCE(program, 'B.Tech') AS program,
                   department, year_of_study, semester, college_name, regulation,
                   syllabus_id, syllabus_confirmed, attendance_pct, target_score, created_at
            FROM students WHERE id = ?
            """,
            (user_id,),
        ).fetchone()
        if not st_row:
            raise HTTPException(status_code=404, detail="User not found.")

        quizzes = [
            dict(r)
            for r in conn.execute(
                """
                SELECT q.assessment_title, q.assessment_type, q.score, q.max_score, q.percentage,
                       q.taken_date, s.code AS subject_code, t.name AS topic_name
                FROM quiz_scores q
                JOIN subjects s ON q.subject_id = s.id
                JOIN topics t ON q.topic_id = t.id
                WHERE q.student_id = ?
                ORDER BY q.id DESC LIMIT 50
                """,
                (user_id,),
            ).fetchall()
        ]
        notes = [
            dict(r)
            for r in conn.execute(
                "SELECT id, subject_name, title, source_filename, source_type, language_mode, created_at FROM short_notes WHERE student_id = ? ORDER BY id DESC LIMIT 40",
                (user_id,),
            ).fetchall()
        ]
        doubts = [
            dict(r)
            for r in conn.execute(
                "SELECT role, message, subject_name, language_mode, created_at FROM tutor_messages WHERE student_id = ? ORDER BY id DESC LIMIT 60",
                (user_id,),
            ).fetchall()
        ]
        logs = [
            dict(r)
            for r in conn.execute(
                "SELECT id, event_type, summary, metadata_json, created_at_ist FROM activity_logs WHERE student_id = ? OR LOWER(user_email) = LOWER(?) ORDER BY created_ts DESC LIMIT 120",
                (user_id, st_row["email"]),
            ).fetchall()
        ]

    return {
        "user": dict(st_row),
        "streak": activity.compute_streaks(user_id),
        "quizzes": quizzes,
        "notes": notes,
        "doubts": doubts,
        "activity_logs": logs,
    }


@app.get("/api/admin/logs")
def admin_global_logs(
    event_type: str = Query(default="", max_length=40),
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=200, ge=10, le=500),
    auth: Dict[str, Any] = Depends(require_admin),
) -> Dict[str, Any]:
    conds = ["1=1"]
    params: List[Any] = []
    if event_type.strip():
        conds.append("event_type = ?")
        params.append(event_type.strip())
    if q.strip():
        like = f"%{q.strip().lower()}%"
        conds.append("(LOWER(user_email) LIKE ? OR LOWER(user_name) LIKE ? OR LOWER(summary) LIKE ?)")
        params.extend([like, like, like])
    params.append(limit)
    with db_session() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                f"SELECT id, student_id, user_email, user_name, event_type, summary, created_at_ist FROM activity_logs WHERE {' AND '.join(conds)} ORDER BY created_ts DESC LIMIT ?",
                params,
            ).fetchall()
        ]
        ev_types = [r[0] for r in conn.execute("SELECT DISTINCT event_type FROM activity_logs ORDER BY event_type").fetchall()]
    return {"logs": rows, "event_types": ev_types}


@app.get("/api/admin/export/users.csv")
def admin_export_users_csv(
    x_confirm_password: Optional[str] = Header(default=None, alias="X-Confirm-Password"),
    auth: Dict[str, Any] = Depends(require_admin),
):
    verify_current_password(auth["student"]["id"], x_confirm_password, action_label="admin users CSV export")
    activity.log_activity(auth["student"]["id"], "admin_export", "Exported users directory CSV")
    data = admin_list_users(q="", program="", auth=auth)["users"]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Roll No", "Name", "Email", "Program", "Specialization", "Year", "Sem", "College", "Regulation", "Syllabus Confirmed", "Quizzes", "Avg Score", "Notes", "Doubts", "Current Streak", "Longest Streak", "Last Active IST", "Created At"])
    for u in data:
        writer.writerow([
            u["id"], u["roll_no"], u["name"], u["email"], u["program"], u["department"],
            u["year_of_study"], u["semester"], u["college_name"], u["regulation"],
            "Yes" if u["syllabus_confirmed"] else "No", u["quizzes_count"], u["avg_score"] if u["avg_score"] is not None else "",
            u["notes_count"], u["doubts_count"], u["current_streak"], u["longest_streak"], u["last_active_ist"], u["created_at"],
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="nexbodh_users.csv"'},
    )


@app.get("/api/admin/export/logs.csv")
def admin_export_logs_csv(
    x_confirm_password: Optional[str] = Header(default=None, alias="X-Confirm-Password"),
    auth: Dict[str, Any] = Depends(require_admin),
):
    verify_current_password(auth["student"]["id"], x_confirm_password, action_label="admin logs CSV export")
    activity.log_activity(auth["student"]["id"], "admin_export", "Exported activity logs CSV")
    logs = admin_global_logs(event_type="", q="", limit=500, auth=auth)["logs"]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Timestamp IST", "Event Type", "User Name", "User Email", "Summary"])
    for l in logs:
        writer.writerow([l["id"], l["created_at_ist"], l["event_type"], l["user_name"], l["user_email"], l["summary"]])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="nexbodh_activity_logs.csv"'},
    )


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
