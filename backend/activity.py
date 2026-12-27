"""IST daily learning streaks and admin activity audit logging for Nexbodh."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from .database import db_session

IST = timezone(timedelta(hours=5, minutes=30))

ACTION_COL_MAP = {
    "quiz": "quizzes_count",
    "practice": "practice_count",
    "notes": "notes_count",
    "tutor": "tutor_count",
    "checklist": "checklist_count",
}


def ist_now() -> datetime:
    return datetime.now(IST)


def ist_today_str() -> str:
    return ist_now().strftime("%Y-%m-%d")


def ist_timestamp_str(dt: Optional[datetime] = None) -> str:
    target = dt or ist_now()
    return target.strftime("%Y-%m-%d %H:%M:%S IST")


def record_learning_day(student_id: int, action_type: str = "study") -> None:
    """Increment today's IST learning activity bucket for streak tracking."""
    today = ist_today_str()
    col = ACTION_COL_MAP.get(action_type)
    with db_session() as conn:
        if col:
            conn.execute(
                f"""
                INSERT INTO daily_activity (student_id, activity_date, actions_count, {col}, updated_at)
                VALUES (?, ?, 1, 1, datetime('now'))
                ON CONFLICT(student_id, activity_date) DO UPDATE SET
                    actions_count = actions_count + 1,
                    {col} = {col} + 1,
                    updated_at = datetime('now')
                """,
                (student_id, today),
            )
        else:
            conn.execute(
                """
                INSERT INTO daily_activity (student_id, activity_date, actions_count, updated_at)
                VALUES (?, ?, 1, datetime('now'))
                ON CONFLICT(student_id, activity_date) DO UPDATE SET
                    actions_count = actions_count + 1,
                    updated_at = datetime('now')
                """,
                (student_id, today),
            )


def compute_streaks(student_id: int) -> Dict[str, Any]:
    """Return current streak, longest streak, today count, and 30-day IST strip."""
    today_dt = ist_now().date()
    today_str = today_dt.isoformat()

    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT activity_date, actions_count, quizzes_count, practice_count,
                   notes_count, tutor_count, checklist_count
            FROM daily_activity
            WHERE student_id = ?
            ORDER BY activity_date ASC
            """,
            (student_id,),
        ).fetchall()

    by_date: Dict[str, Dict[str, Any]] = {}
    dates_sorted: List[Any] = []
    for r in rows:
        d_str = str(r["activity_date"])
        cnt = int(r["actions_count"] or 0)
        if cnt <= 0:
            continue
        by_date[d_str] = {
            "count": cnt,
            "quizzes": int(r["quizzes_count"] or 0),
            "practice": int(r["practice_count"] or 0),
            "notes": int(r["notes_count"] or 0),
            "tutor": int(r["tutor_count"] or 0),
            "checklist": int(r["checklist_count"] or 0),
        }
        try:
            dates_sorted.append(datetime.strptime(d_str, "%Y-%m-%d").date())
        except ValueError:
            continue

    # Longest streak across all history
    longest = 0
    run = 0
    prev = None
    for d in sorted(set(dates_sorted)):
        if prev is not None and (d - prev).days == 1:
            run += 1
        else:
            run = 1
        if run > longest:
            longest = run
        prev = d

    # Current streak: counts back from today (or yesterday if user hasn't studied yet today)
    active_today = today_str in by_date
    cursor = today_dt if active_today else (today_dt - timedelta(days=1))
    current = 0
    while cursor.isoformat() in by_date:
        current += 1
        cursor -= timedelta(days=1)

    days_30: List[Dict[str, Any]] = []
    for offset in range(29, -1, -1):
        d = today_dt - timedelta(days=offset)
        ds = d.isoformat()
        info = by_date.get(ds)
        days_30.append(
            {
                "date": ds,
                "label": d.strftime("%d %b"),
                "weekday": d.strftime("%a")[0],
                "active": bool(info),
                "count": info["count"] if info else 0,
                "is_today": offset == 0,
            }
        )

    today_info = by_date.get(today_str, {"count": 0, "quizzes": 0, "practice": 0, "notes": 0, "tutor": 0, "checklist": 0})
    return {
        "current_streak": current,
        "longest_streak": longest,
        "active_today": active_today,
        "total_active_days": len(by_date),
        "today_actions": today_info["count"],
        "today_breakdown": today_info,
        "timezone": "IST (Asia/Kolkata)",
        "days_30": days_30,
    }


def log_activity(
    student_id: Optional[int],
    event_type: str,
    summary: str = "",
    metadata: Optional[Dict[str, Any]] = None,
    user_email: str = "",
    user_name: str = "",
) -> None:
    """Write an audit/activity event for the Admin panel and mirror compactly to Firestore."""
    ts = time.time()
    ist_str = ist_timestamp_str()
    meta_json = json.dumps(metadata or {}, separators=(",", ":"), ensure_ascii=False)[:1000]
    email = (user_email or "").strip().lower()
    name = (user_name or "").strip()

    try:
        with db_session() as conn:
            if student_id is not None and (not email or not name):
                row = conn.execute("SELECT email, name FROM students WHERE id = ?", (student_id,)).fetchone()
                if row:
                    email = email or str(row["email"] or "").lower()
                    name = name or str(row["name"] or "")
            conn.execute(
                """
                INSERT INTO activity_logs (
                    student_id, user_email, user_name, event_type, summary,
                    metadata_json, created_at_ist, created_ts
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (student_id, email, name, event_type, summary[:400], meta_json, ist_str, ts),
            )
    except Exception:
        return

    try:
        from . import firestore_sync
        firestore_sync.save_admin_log(
            {
                "user_email": email,
                "user_name": name,
                "event_type": event_type,
                "summary": summary[:400],
                "metadata": metadata or {},
                "created_at_ist": ist_str,
                "created_ts": ts,
            }
        )
    except Exception:
        pass
