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

# Optional 7-day persistent session when the student checks "Remember me"
REMEMBER_ME_DAYS = 7
REMEMBER_ME_SECONDS = REMEMBER_ME_DAYS * 24 * 3600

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


def verify_current_password(student_id: int, password: Optional[str], action_label: str = "this action") -> None:
    """Step-up password re-verification for sensitive actions. Raises 403 (not 401) so typos don't log out the session."""
    if not password or not str(password):
        raise HTTPException(
            status_code=403,
            detail=f"Please enter your password to confirm {action_label}.",
        )
    with db_session() as conn:
        row = conn.execute(
            "SELECT name, email, password_hash FROM students WHERE id = ?",
            (student_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Account not found.")
    if not verify_password(str(password), row["password_hash"]):
        try:
            from . import activity
            activity.log_activity(
                student_id,
                "password_recheck_failed",
                f"Failed password confirmation for {action_label}",
                user_email=str(row["email"] or ""),
                user_name=str(row["name"] or ""),
            )
        except Exception:
            pass
        raise HTTPException(
            status_code=403,
            detail=f"Incorrect password. {action_label[:1].upper()}{action_label[1:]} was cancelled.",
        )


def cleanup_expired_sessions() -> None:
    now = time.time()
    with db_session() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))


def create_session(student_id: int, remember_me: bool = False) -> Dict[str, Any]:
    """Create an opaque session token (7-day if remember_me else 10-minute inactivity expiry)."""
    cleanup_expired_sessions()
    now = time.time()
    is_remember = bool(remember_me)
    timeout_secs = REMEMBER_ME_SECONDS if is_remember else SESSION_TIMEOUT_SECONDS
    timeout_mins = REMEMBER_ME_DAYS * 24 * 60 if is_remember else SESSION_TIMEOUT_MINUTES
    expires_at = now + timeout_secs
    token = secrets.token_urlsafe(32)

    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO sessions (token, student_id, created_at, last_activity_at, timeout_seconds, expires_at, remember_me)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (token, student_id, now, now, timeout_secs, expires_at, 1 if is_remember else 0),
        )
        st_row = conn.execute("SELECT email FROM students WHERE id = ?", (student_id,)).fetchone()
    if st_row:
        from . import firestore_sync
        firestore_sync.save_session(
            token, st_row["email"], now, now, timeout_secs, expires_at, remember_me=is_remember
        )

    return {
        "token": token,
        "student_id": student_id,
        "remember_me": is_remember,
        "timeout_minutes": timeout_mins,
        "timeout_seconds": timeout_secs,
        "expires_at": expires_at,
        "remaining_seconds": timeout_secs,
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
    """Verify token is active and not timed out; optionally extend inactivity/sliding expiry."""
    now = time.time()
    query_sql = """
            SELECT s.token, s.student_id, s.created_at, s.last_activity_at,
                   s.timeout_seconds, s.expires_at, s.remember_me,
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

    is_remember = bool(row["remember_me"]) or int(row["timeout_seconds"]) >= 86400
    target_timeout_secs = REMEMBER_ME_SECONDS if is_remember else SESSION_TIMEOUT_SECONDS
    target_timeout_mins = REMEMBER_ME_DAYS * 24 * 60 if is_remember else SESSION_TIMEOUT_MINUTES
    should_sync_fs = False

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
                    (
                        f"Remember-me session expired after {REMEMBER_ME_DAYS} days"
                        if is_remember
                        else f"Session expired after {SESSION_TIMEOUT_MINUTES}m inactivity"
                    ),
                    user_email=str(row["email"] or ""),
                    user_name=str(row["name"] or ""),
                )
            except Exception:
                pass
            raise HTTPException(
                status_code=401,
                detail=(
                    f"Your {REMEMBER_ME_DAYS}-day session has expired. Please sign in again."
                    if is_remember
                    else f"You were automatically logged out after {SESSION_TIMEOUT_MINUTES} minutes of inactivity."
                ),
            )

        timeout_secs = int(row["timeout_seconds"])
        expires_at = float(row["expires_at"])
        prev_activity = float(row["last_activity_at"] or 0.0)
        if touch:
            expires_at = now + target_timeout_secs
            timeout_secs = target_timeout_secs
            conn.execute(
                "UPDATE sessions SET last_activity_at = ?, timeout_seconds = ?, expires_at = ?, remember_me = ? WHERE token = ?",
                (now, timeout_secs, expires_at, 1 if is_remember else 0, token),
            )
            sync_interval = 3600.0 if is_remember else 120.0
            should_sync_fs = (now - prev_activity) >= sync_interval

    if should_sync_fs:
        from . import firestore_sync
        firestore_sync.save_session(
            token,
            str(row["email"] or ""),
            float(row["created_at"] or now),
            now,
            timeout_secs,
            expires_at,
            remember_me=is_remember,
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
        "remember_me": is_remember,
        "timeout_minutes": target_timeout_mins,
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
