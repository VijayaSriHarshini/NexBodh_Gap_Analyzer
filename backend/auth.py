"""Password hashing and fixed server-enforced inactivity session management for Nexbodh."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from typing import Any, Dict, Optional

from fastapi import Header, HTTPException

from .database import db_session

# Fixed 10-minute inactivity auto-logout by default (env-configurable for ops only)
SESSION_TIMEOUT_MINUTES = max(1, min(120, int(os.environ.get("SESSION_TIMEOUT_MINUTES", "10"))))
SESSION_TIMEOUT_SECONDS = SESSION_TIMEOUT_MINUTES * 60

# Admin allowlist controlled by env var (comma-separated emails)
_raw_admins = os.environ.get("NEXBODH_ADMIN_EMAILS", "harshinikota07@gmail.com")
ADMIN_EMAILS = {e.strip().lower() for e in _raw_admins.split(",") if e.strip()}


def is_admin_email(email: str | None) -> bool:
    return bool(email and email.strip().lower() in ADMIN_EMAILS)


def sanitize_student(row: Dict[str, Any]) -> Dict[str, Any]:
    """Strip sensitive auth columns and normalize types before returning student payloads."""
    out = {k: v for k, v in row.items() if k != "password_hash"}
    if "is_demo" in out:
        out["is_demo"] = bool(out["is_demo"])
    if "syllabus_confirmed" in out:
        out["syllabus_confirmed"] = bool(out["syllabus_confirmed"])
    out["program"] = out.get("program") or "B.Tech"
    out["timeout_minutes"] = SESSION_TIMEOUT_MINUTES
    out["is_admin"] = is_admin_email(out.get("email"))
    return out


def hash_password(password: str) -> str:
    """Hash a password using stdlib scrypt with a per-user random salt."""
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification against a stored scrypt hash."""
    if not stored_hash or not stored_hash.startswith("scrypt$"):
        return False
    try:
        _, salt_hex, expected_hex = stored_hash.split("$", 2)
        salt = bytes.fromhex(salt_hex)
        dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def cleanup_expired_sessions() -> None:
    now = time.time()
    with db_session() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))


def create_session(student_id: int) -> Dict[str, Any]:
    """Create a fresh opaque session token with fixed 2-minute inactivity expiry."""
    cleanup_expired_sessions()
    now = time.time()
    expires_at = now + SESSION_TIMEOUT_SECONDS
    token = secrets.token_urlsafe(32)

    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO sessions (token, student_id, created_at, last_activity_at, timeout_seconds, expires_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (token, student_id, now, now, SESSION_TIMEOUT_SECONDS, expires_at),
        )
        st_row = conn.execute("SELECT email FROM students WHERE id = ?", (student_id,)).fetchone()
    if st_row:
        from . import firestore_sync
        firestore_sync.save_session(token, st_row["email"], now, now, SESSION_TIMEOUT_SECONDS, expires_at)

    return {
        "token": token,
        "student_id": student_id,
        "timeout_minutes": SESSION_TIMEOUT_MINUTES,
        "timeout_seconds": SESSION_TIMEOUT_SECONDS,
        "expires_at": expires_at,
        "remaining_seconds": SESSION_TIMEOUT_SECONDS,
        "server_now": now,
    }


def revoke_session(token: str) -> None:
    if not token:
        return
    with db_session() as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    from . import firestore_sync
    firestore_sync.delete_session(token)


def extract_bearer_token(authorization: Optional[str]) -> str:
    if not authorization:
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(status_code=401, detail="Invalid authentication token.")
    return parts[1].strip()


def validate_session(token: str, touch: bool = True) -> Dict[str, Any]:
    """Verify token is active and not timed out; optionally extend inactivity expiry."""
    now = time.time()
    query_sql = """
            SELECT s.token, s.student_id, s.created_at, s.last_activity_at,
                   s.timeout_seconds, s.expires_at,
                   st.id, st.roll_no, st.name, st.email, st.program, st.department, st.year_of_study,
                   st.semester, st.college_name, st.regulation, st.syllabus_id,
                   st.syllabus_confirmed, st.attendance_pct, st.target_score,
                   st.is_demo, st.created_at AS student_created_at
            FROM sessions s
            JOIN students st ON s.student_id = st.id
            WHERE s.token = ?
            """
    with db_session() as conn:
        row = conn.execute(query_sql, (token,)).fetchone()
    if not row:
        from . import firestore_sync
        if firestore_sync.restore_session_if_valid(token):
            with db_session() as conn:
                row = conn.execute(query_sql, (token,)).fetchone()

    if not row:
        raise HTTPException(status_code=401, detail="Your session has ended. Please sign in again.")

    with db_session() as conn:
        if now >= float(row["expires_at"]):
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            from . import firestore_sync
            firestore_sync.delete_session(token)
            try:
                from . import activity
                activity.log_activity(
                    int(row["id"]),
                    "auto_logout",
                    f"Session expired after {SESSION_TIMEOUT_MINUTES}m inactivity",
                    user_email=str(row["email"] or ""),
                    user_name=str(row["name"] or ""),
                )
            except Exception:
                pass
            raise HTTPException(
                status_code=401,
                detail=f"You were automatically logged out after {SESSION_TIMEOUT_MINUTES} minutes of inactivity.",
            )

        timeout_secs = int(row["timeout_seconds"])
        expires_at = float(row["expires_at"])
        if touch:
            expires_at = now + SESSION_TIMEOUT_SECONDS
            timeout_secs = SESSION_TIMEOUT_SECONDS
            conn.execute(
                "UPDATE sessions SET last_activity_at = ?, timeout_seconds = ?, expires_at = ? WHERE token = ?",
                (now, timeout_secs, expires_at, token),
            )

    student = {
        "id": row["id"],
        "roll_no": row["roll_no"],
        "name": row["name"],
        "email": row["email"],
        "program": row["program"] or "B.Tech",
        "department": row["department"],
        "year_of_study": int(row["year_of_study"] or 2),
        "semester": int(row["semester"]),
        "college_name": row["college_name"] or "",
        "regulation": row["regulation"] or "",
        "syllabus_id": row["syllabus_id"],
        "syllabus_confirmed": bool(row["syllabus_confirmed"]),
        "attendance_pct": row["attendance_pct"],
        "target_score": row["target_score"],
        "timeout_minutes": SESSION_TIMEOUT_MINUTES,
        "is_demo": bool(row["is_demo"]),
        "is_admin": is_admin_email(row["email"]),
        "created_at": row["student_created_at"],
    }
    session_info = {
        "timeout_minutes": SESSION_TIMEOUT_MINUTES,
        "timeout_seconds": timeout_secs,
        "expires_at": expires_at,
        "remaining_seconds": max(0, int(round(expires_at - now))),
        "server_now": now,
    }
    return {"token": token, "student": student, "session": session_info}


def require_auth(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    """FastAPI dependency enforcing an active, non-expired student session."""
    token = extract_bearer_token(authorization)
    return validate_session(token, touch=True)


def require_auth_no_touch(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    """Read session state without resetting inactivity countdown."""
    token = extract_bearer_token(authorization)
    return validate_session(token, touch=False)


def require_admin(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    """FastAPI dependency enforcing an active admin session."""
    auth = require_auth(authorization)
    if not auth["student"].get("is_admin"):
        raise HTTPException(status_code=403, detail="Admin access required.")
    return auth
