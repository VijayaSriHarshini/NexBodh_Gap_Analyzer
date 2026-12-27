"""SQLite database management and schema initialization for Nexbodh."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = Path(os.environ.get("NEXBODH_DB_PATH", str(DATA_DIR / "nexbodh.db")))


def get_connection() -> sqlite3.Connection:
    """Create a configured SQLite connection with foreign keys and dict-like rows."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    """Transactional database session context manager."""
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS syllabi (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_student_id INTEGER,
    college_name TEXT NOT NULL DEFAULT '',
    university_name TEXT NOT NULL DEFAULT '',
    regulation TEXT NOT NULL DEFAULT '',
    program TEXT NOT NULL DEFAULT 'B.Tech',
    department TEXT NOT NULL DEFAULT 'CSE',
    year_of_study INTEGER NOT NULL DEFAULT 2,
    semester INTEGER NOT NULL DEFAULT 1,
    source_type TEXT NOT NULL DEFAULT 'default',
    source_url TEXT NOT NULL DEFAULT '',
    source_filename TEXT NOT NULL DEFAULT '',
    confirmed_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (owner_student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    roll_no TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL DEFAULT '',
    program TEXT NOT NULL DEFAULT 'B.Tech',
    department TEXT NOT NULL,
    year_of_study INTEGER NOT NULL DEFAULT 2,
    semester INTEGER NOT NULL CHECK(semester BETWEEN 1 AND 8),
    college_name TEXT NOT NULL DEFAULT '',
    regulation TEXT NOT NULL DEFAULT '',
    syllabus_id INTEGER,
    syllabus_confirmed INTEGER NOT NULL DEFAULT 0,
    attendance_pct REAL NOT NULL DEFAULT 80.0,
    target_score REAL NOT NULL DEFAULT 80.0,
    timeout_minutes INTEGER NOT NULL DEFAULT 10,
    is_demo INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    student_id INTEGER NOT NULL,
    created_at REAL NOT NULL,
    last_activity_at REAL NOT NULL,
    timeout_seconds INTEGER NOT NULL,
    expires_at REAL NOT NULL,
    remember_me INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS subjects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    syllabus_id INTEGER,
    code TEXT NOT NULL,
    short_name TEXT NOT NULL,
    name TEXT NOT NULL,
    department TEXT NOT NULL,
    credits INTEGER NOT NULL DEFAULT 4,
    description TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (syllabus_id) REFERENCES syllabi(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    difficulty_level INTEGER NOT NULL CHECK(difficulty_level BETWEEN 1 AND 3),
    prerequisites TEXT NOT NULL DEFAULT '',
    key_concepts TEXT NOT NULL DEFAULT '',
    UNIQUE(subject_id, name),
    FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS quiz_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    subject_id INTEGER NOT NULL,
    topic_id INTEGER NOT NULL,
    assessment_title TEXT NOT NULL,
    assessment_type TEXT NOT NULL DEFAULT 'Quiz',
    score REAL NOT NULL,
    max_score REAL NOT NULL CHECK(max_score > 0),
    percentage REAL NOT NULL,
    time_spent_mins REAL NOT NULL DEFAULT 20.0,
    attendance_at_quiz REAL NOT NULL DEFAULT 80.0,
    taken_date TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
    FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE,
    FOREIGN KEY (topic_id) REFERENCES topics(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS resources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL,
    topic_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    provider TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    difficulty TEXT NOT NULL,
    duration_mins INTEGER NOT NULL DEFAULT 30,
    url TEXT NOT NULL,
    tags TEXT NOT NULL,
    summary TEXT NOT NULL,
    FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE,
    FOREIGN KEY (topic_id) REFERENCES topics(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS resource_progress (
    student_id INTEGER NOT NULL,
    resource_id INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('bookmarked', 'completed')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (student_id, resource_id),
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
    FOREIGN KEY (resource_id) REFERENCES resources(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS study_plan_checks (
    student_id INTEGER NOT NULL,
    topic_id INTEGER NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (student_id, topic_id),
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
    FOREIGN KEY (topic_id) REFERENCES topics(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS practice_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    subject_id INTEGER NOT NULL,
    topic_id INTEGER NOT NULL,
    difficulty TEXT NOT NULL,
    total_questions INTEGER NOT NULL,
    correct_answers INTEGER NOT NULL,
    percentage REAL NOT NULL,
    time_spent_secs INTEGER NOT NULL DEFAULT 0,
    quiz_score_id INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
    FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE,
    FOREIGN KEY (topic_id) REFERENCES topics(id) ON DELETE CASCADE,
    FOREIGN KEY (quiz_score_id) REFERENCES quiz_scores(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS college_catalog (
    catalog_key TEXT PRIMARY KEY,
    college_name TEXT NOT NULL,
    affiliating_university TEXT NOT NULL DEFAULT '',
    regulation TEXT NOT NULL DEFAULT '',
    program TEXT NOT NULL DEFAULT 'B.Tech',
    department TEXT NOT NULL DEFAULT 'CSE',
    year_of_study INTEGER NOT NULL DEFAULT 2,
    semester INTEGER NOT NULL DEFAULT 1,
    source_filename TEXT NOT NULL DEFAULT '',
    subjects_json TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS daily_activity (
    student_id INTEGER NOT NULL,
    activity_date TEXT NOT NULL,
    actions_count INTEGER NOT NULL DEFAULT 0,
    quizzes_count INTEGER NOT NULL DEFAULT 0,
    practice_count INTEGER NOT NULL DEFAULT 0,
    notes_count INTEGER NOT NULL DEFAULT 0,
    tutor_count INTEGER NOT NULL DEFAULT 0,
    checklist_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (student_id, activity_date),
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS short_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    subject_name TEXT NOT NULL DEFAULT 'General',
    title TEXT NOT NULL,
    source_filename TEXT NOT NULL DEFAULT '',
    source_type TEXT NOT NULL DEFAULT 'pdf',
    language_mode TEXT NOT NULL DEFAULT 'english',
    notes_json TEXT NOT NULL,
    source_excerpt TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS tutor_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
    message TEXT NOT NULL,
    subject_name TEXT NOT NULL DEFAULT '',
    language_mode TEXT NOT NULL DEFAULT 'auto',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER,
    user_email TEXT NOT NULL DEFAULT '',
    user_name TEXT NOT NULL DEFAULT '',
    event_type TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at_ist TEXT NOT NULL DEFAULT '',
    created_ts REAL NOT NULL DEFAULT 0,
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS password_reset_otps (
    email TEXT PRIMARY KEY,
    otp_salt TEXT NOT NULL,
    otp_hash TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    expires_at REAL NOT NULL,
    verified INTEGER NOT NULL DEFAULT 0,
    reset_token TEXT NOT NULL DEFAULT '',
    reset_expires_at REAL NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_quiz_student ON quiz_scores(student_id);
CREATE INDEX IF NOT EXISTS idx_quiz_subject ON quiz_scores(subject_id);
CREATE INDEX IF NOT EXISTS idx_quiz_topic ON quiz_scores(topic_id);
CREATE INDEX IF NOT EXISTS idx_quiz_date ON quiz_scores(taken_date);
CREATE INDEX IF NOT EXISTS idx_resources_topic ON resources(topic_id);
CREATE INDEX IF NOT EXISTS idx_sessions_student ON sessions(student_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_syllabi_owner ON syllabi(owner_student_id);
CREATE INDEX IF NOT EXISTS idx_college_catalog_name ON college_catalog(LOWER(college_name));
CREATE INDEX IF NOT EXISTS idx_short_notes_student ON short_notes(student_id);
CREATE INDEX IF NOT EXISTS idx_tutor_messages_student ON tutor_messages(student_id);
CREATE INDEX IF NOT EXISTS idx_activity_logs_ts ON activity_logs(created_ts DESC);
CREATE INDEX IF NOT EXISTS idx_activity_logs_student ON activity_logs(student_id);
CREATE INDEX IF NOT EXISTS idx_activity_logs_event ON activity_logs(event_type);
"""


def _ensure_columns(conn: sqlite3.Connection) -> None:
    """Safely migrate older Nexbodh databases to support private college syllabi and multi-course programs."""
    existing = {r["name"] for r in conn.execute("PRAGMA table_info(students)").fetchall()}
    migrations = [
        ("password_hash", "ALTER TABLE students ADD COLUMN password_hash TEXT NOT NULL DEFAULT ''"),
        ("program", "ALTER TABLE students ADD COLUMN program TEXT NOT NULL DEFAULT 'B.Tech'"),
        ("timeout_minutes", "ALTER TABLE students ADD COLUMN timeout_minutes INTEGER NOT NULL DEFAULT 10"),
        ("is_demo", "ALTER TABLE students ADD COLUMN is_demo INTEGER NOT NULL DEFAULT 0"),
        ("year_of_study", "ALTER TABLE students ADD COLUMN year_of_study INTEGER NOT NULL DEFAULT 2"),
        ("college_name", "ALTER TABLE students ADD COLUMN college_name TEXT NOT NULL DEFAULT ''"),
        ("regulation", "ALTER TABLE students ADD COLUMN regulation TEXT NOT NULL DEFAULT ''"),
        ("syllabus_id", "ALTER TABLE students ADD COLUMN syllabus_id INTEGER"),
        ("syllabus_confirmed", "ALTER TABLE students ADD COLUMN syllabus_confirmed INTEGER NOT NULL DEFAULT 0"),
    ]
    for col, sql in migrations:
        if col not in existing:
            conn.execute(sql)

    syl_cols = {r["name"] for r in conn.execute("PRAGMA table_info(syllabi)").fetchall()}
    if "program" not in syl_cols:
        conn.execute("ALTER TABLE syllabi ADD COLUMN program TEXT NOT NULL DEFAULT 'B.Tech'")

    cat_cols = {r["name"] for r in conn.execute("PRAGMA table_info(college_catalog)").fetchall()}
    if cat_cols and "program" not in cat_cols:
        conn.execute("ALTER TABLE college_catalog ADD COLUMN program TEXT NOT NULL DEFAULT 'B.Tech'")

    sess_cols = {r["name"] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()}
    if sess_cols and "remember_me" not in sess_cols:
        conn.execute("ALTER TABLE sessions ADD COLUMN remember_me INTEGER NOT NULL DEFAULT 0")

    # Migrate subjects table if missing syllabus_id or still has global UNIQUE(code)
    subj_info = conn.execute("PRAGMA table_info(subjects)").fetchall()
    subj_cols = {r["name"] for r in subj_info}
    table_sql_row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='subjects'"
    ).fetchone()
    table_sql = (table_sql_row["sql"] or "") if table_sql_row else ""
    needs_rebuild = ("syllabus_id" not in subj_cols) or ("code TEXT UNIQUE" in table_sql.upper().replace("  ", " "))

    if needs_rebuild:
        conn.execute("PRAGMA foreign_keys = OFF;")
        try:
            conn.execute(
                """
                CREATE TABLE subjects_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    syllabus_id INTEGER,
                    code TEXT NOT NULL,
                    short_name TEXT NOT NULL,
                    name TEXT NOT NULL,
                    department TEXT NOT NULL,
                    credits INTEGER NOT NULL DEFAULT 4,
                    description TEXT NOT NULL DEFAULT '',
                    FOREIGN KEY (syllabus_id) REFERENCES syllabi(id) ON DELETE CASCADE
                )
                """
            )
            if "syllabus_id" in subj_cols:
                conn.execute(
                    """
                    INSERT INTO subjects_new (id, syllabus_id, code, short_name, name, department, credits, description)
                    SELECT id, syllabus_id, code, short_name, name, department, credits, description FROM subjects
                    """
                )
            else:
                conn.execute(
                    """
                    INSERT INTO subjects_new (id, syllabus_id, code, short_name, name, department, credits, description)
                    SELECT id, NULL, code, short_name, name, department, credits, description FROM subjects
                    """
                )
            conn.execute("DROP TABLE subjects")
            conn.execute("ALTER TABLE subjects_new RENAME TO subjects")
        finally:
            conn.execute("PRAGMA foreign_keys = ON;")

    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_subjects_syllabus_code
        ON subjects (COALESCE(syllabus_id, 0), code)
        """
    )

    # Convert legacy 1..8 semester numbers into (year 1..4, semester 1..2)
    conn.execute(
        """
        UPDATE students
        SET year_of_study = ((semester - 1) / 2) + 1,
            semester = ((semester - 1) % 2) + 1
        WHERE semester > 2
        """
    )
    conn.execute(
        """
        UPDATE syllabi
        SET year_of_study = ((semester - 1) / 2) + 1,
            semester = ((semester - 1) % 2) + 1
        WHERE semester > 2
        """
    )


def init_db() -> None:
    """Create all tables and indexes if they do not exist."""
    with db_session() as conn:
        conn.executescript(SCHEMA_SQL)
        _ensure_columns(conn)
