"""SQLite database layer.

This file is the ONLY place that talks to the database. Later modules
(recognition, attendance, reports) will call these functions instead of
writing their own SQL.
"""

import hashlib
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from config import (
    BASE_DIR,
    DB_BACKEND,
    DB_PATH,
    DATA_DIR,
    LOCK_MINUTES,
    LOGIN_WINDOW_MINUTES,
    MAX_LOGIN_ATTEMPTS,
    absolute_from_relative,
    relative_to_base,
)


@contextmanager
def db_connection():
    """Open a connection, commit on success, roll back on error, always close."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if DB_BACKEND == "mysql":
        from mysql_adapter import connect_mysql

        conn = connect_mysql()
    else:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create all tables if they do not exist yet. Safe to run every time."""
    if DB_BACKEND == "mysql":
        schema = (BASE_DIR / "mysql_schema.sql").read_text(encoding="utf-8")
        with db_connection() as conn:
            conn.executescript(schema)
        return

    with db_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS students (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT NOT NULL,
                roll_number TEXT NOT NULL UNIQUE,
                student_code TEXT,
                class_name  TEXT NOT NULL,
                created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                guardian_name    TEXT,
                guardian_contact TEXT,
                student_contact  TEXT,
                consent_given    INTEGER NOT NULL DEFAULT 0,
                consent_at       TEXT,
                consent_note     TEXT,
                biometric_deleted_at TEXT
            );

            CREATE TABLE IF NOT EXISTS face_images (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id  INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
                file_path   TEXT NOT NULL UNIQUE,
                captured_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );

            -- Created now so later phases can use it without changing the schema.
            CREATE TABLE IF NOT EXISTS class_sessions (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                subject             TEXT NOT NULL,
                class_name          TEXT NOT NULL,
                start_time          TEXT NOT NULL,   -- 'YYYY-MM-DD HH:MM:SS'
                end_time            TEXT NOT NULL,
                late_limit_minutes  INTEGER NOT NULL DEFAULT 10,
                missing_alert_minutes INTEGER NOT NULL DEFAULT 3,
                breaks_json         TEXT NOT NULL DEFAULT '[]',
                alerts_enabled      INTEGER NOT NULL DEFAULT 1,
                status              TEXT NOT NULL DEFAULT 'scheduled',
                created_at          TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                ended_at            TEXT
            );

            CREATE TABLE IF NOT EXISTS attendance (
                id                 INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id         INTEGER NOT NULL REFERENCES class_sessions(id) ON DELETE CASCADE,
                student_id         INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
                status             TEXT NOT NULL DEFAULT 'Absent'
                                   CHECK(status IN ('Present','Late','Absent')),
                first_seen         TEXT,
                last_seen          TEXT,
                exit_time          TEXT,
                total_away_seconds INTEGER NOT NULL DEFAULT 0,
                permitted_exit     INTEGER NOT NULL DEFAULT 0,
                manual_override    INTEGER NOT NULL DEFAULT 0,
                corrected_status   TEXT CHECK(corrected_status IN ('Present','Late','Absent')),
                notes              TEXT,
                UNIQUE(session_id, student_id)
            );

            CREATE TABLE IF NOT EXISTS attendance_events (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                attendance_id INTEGER NOT NULL REFERENCES attendance(id) ON DELETE CASCADE,
                event_type    TEXT NOT NULL CHECK(event_type IN (
                                  'ENTRY','EXIT_ALERT','RETURN','PERMITTED_EXIT',
                                  'BREAK_PAUSE','BREAK_RESUME','CLASS_END',
                                  'MANUAL_CORRECTION'
                              )),
                event_time    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                away_seconds  INTEGER,
                message       TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_attendance_session_student
                ON attendance(session_id, student_id);
            CREATE INDEX IF NOT EXISTS idx_events_attendance
                ON attendance_events(attendance_id);

            -- Login accounts (admin / teacher)
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                username      TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role          TEXT NOT NULL DEFAULT 'teacher'
                              CHECK(role IN ('admin','teacher','student')),
                student_id    INTEGER REFERENCES students(id) ON DELETE SET NULL,
                created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                totp_secret   TEXT,
                totp_enabled  INTEGER NOT NULL DEFAULT 0,
                face_login_enabled INTEGER NOT NULL DEFAULT 0,
                fingerprint_enabled INTEGER NOT NULL DEFAULT 0,
                last_login_at TEXT,
                last_login_ip TEXT,
                failed_attempts INTEGER NOT NULL DEFAULT 0,
                locked_until  TEXT
            );

            -- Face photos enrolled for admin/teacher face login.
            CREATE TABLE IF NOT EXISTS staff_face_images (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                file_path   TEXT NOT NULL UNIQUE,
                captured_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );

            -- Fingerprint / Windows Hello credentials for admin/teacher login.
            CREATE TABLE IF NOT EXISTS staff_webauthn_credentials (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                credential_id TEXT NOT NULL UNIQUE,
                public_key    BLOB NOT NULL,
                sign_count    INTEGER NOT NULL DEFAULT 0,
                label         TEXT,
                created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                last_used_at  TEXT
            );

            -- Instant notifications shown on the teacher dashboard
            CREATE TABLE IF NOT EXISTS notifications (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER,
                event_type TEXT NOT NULL,
                message    TEXT NOT NULL,
                is_read    INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                audience   TEXT NOT NULL DEFAULT 'teacher',
                student_id INTEGER,
                channel    TEXT NOT NULL DEFAULT 'in_app',
                status     TEXT NOT NULL DEFAULT 'new',
                recipient  TEXT
            );

            -- Break management
            CREATE TABLE IF NOT EXISTS session_breaks (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL REFERENCES class_sessions(id) ON DELETE CASCADE,
                started_at TEXT NOT NULL,
                ended_at   TEXT,
                reason     TEXT
            );

            -- Unknown face detections (no photos stored - privacy friendly)
            CREATE TABLE IF NOT EXISTS unknown_faces (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER,
                seen_at    TEXT NOT NULL,
                confidence REAL,
                note       TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_notifications_read
                ON notifications(is_read, id);
            CREATE INDEX IF NOT EXISTS idx_unknown_session
                ON unknown_faces(session_id, id);
            CREATE INDEX IF NOT EXISTS idx_breaks_session
                ON session_breaks(session_id, id);

            -- Login attempt log (suspicious login detection)
            CREATE TABLE IF NOT EXISTS login_attempts (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                username     TEXT NOT NULL,
                success      INTEGER NOT NULL DEFAULT 0,
                ip           TEXT,
                user_agent   TEXT,
                attempted_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE INDEX IF NOT EXISTS idx_login_attempts
                ON login_attempts(username, attempted_at);

            -- Consent / biometric deletion history
            CREATE TABLE IF NOT EXISTS consent_events (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
                action     TEXT NOT NULL,
                event_time TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                note       TEXT
            );

            -- Security / admin audit trail
            CREATE TABLE IF NOT EXISTS audit_log (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                username   TEXT,
                action     TEXT NOT NULL,
                detail     TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at);
            """
        )

        # Lightweight migration: older databases do not have these columns yet.
        attendance_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(attendance)")
        }
        if "left_early" not in attendance_columns:
            conn.execute(
                "ALTER TABLE attendance ADD COLUMN left_early INTEGER NOT NULL DEFAULT 0"
            )
            conn.execute("ALTER TABLE attendance ADD COLUMN left_early_at TEXT")
        if "exit_time" not in attendance_columns:
            conn.execute("ALTER TABLE attendance ADD COLUMN exit_time TEXT")

        # Privacy / consent columns on students.
        student_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(students)")
        }
        student_new_columns = {
            "guardian_name": "TEXT",
            "guardian_contact": "TEXT",
            "student_contact": "TEXT",
            "student_code": "TEXT",
            "consent_given": "INTEGER NOT NULL DEFAULT 0",
            "consent_at": "TEXT",
            "consent_note": "TEXT",
            "biometric_deleted_at": "TEXT",
        }
        for column, definition in student_new_columns.items():
            if column not in student_columns:
                conn.execute(f"ALTER TABLE students ADD COLUMN {column} {definition}")
        if "consent_given" not in student_columns:
            # Existing rows predate consent tracking: keep the demo working but
            # flag them as legacy so an admin can review them on the Privacy page.
            conn.execute(
                "UPDATE students SET consent_given = 1, "
                "consent_note = 'Legacy registration - consent to be confirmed' "
                "WHERE consent_given = 0"
            )

        # Security columns on users.
        user_columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
        user_new_columns = {
            "totp_secret": "TEXT",
            "totp_enabled": "INTEGER NOT NULL DEFAULT 0",
            "last_login_at": "TEXT",
            "last_login_ip": "TEXT",
            "failed_attempts": "INTEGER NOT NULL DEFAULT 0",
            "locked_until": "TEXT",
            "student_id": "INTEGER",
            "face_login_enabled": "INTEGER NOT NULL DEFAULT 0",
            "fingerprint_enabled": "INTEGER NOT NULL DEFAULT 0",
        }
        for column, definition in user_new_columns.items():
            if column not in user_columns:
                conn.execute(f"ALTER TABLE users ADD COLUMN {column} {definition}")

        # Older databases restrict role to admin/teacher. Rebuild the table so
        # student accounts can sign in to the Student Dashboard.
        users_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='users'"
        ).fetchone()
        if users_sql and "'student'" not in (users_sql["sql"] or ""):
            conn.executescript(
                """
                CREATE TABLE users_new (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    username      TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role          TEXT NOT NULL DEFAULT 'teacher'
                                  CHECK(role IN ('admin','teacher','student')),
                    student_id    INTEGER REFERENCES students(id) ON DELETE SET NULL,
                    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                    totp_secret   TEXT,
                    totp_enabled  INTEGER NOT NULL DEFAULT 0,
                    face_login_enabled INTEGER NOT NULL DEFAULT 0,
                    fingerprint_enabled INTEGER NOT NULL DEFAULT 0,
                    last_login_at TEXT,
                    last_login_ip TEXT,
                    failed_attempts INTEGER NOT NULL DEFAULT 0,
                    locked_until  TEXT
                );
                INSERT INTO users_new (
                    id, username, password_hash, role, student_id, created_at,
                    totp_secret, totp_enabled, face_login_enabled,
                    fingerprint_enabled, last_login_at, last_login_ip,
                    failed_attempts, locked_until
                )
                SELECT
                    id, username, password_hash, role, student_id, created_at,
                    totp_secret, totp_enabled, face_login_enabled,
                    fingerprint_enabled, last_login_at, last_login_ip,
                    failed_attempts, locked_until
                FROM users;
                DROP TABLE users;
                ALTER TABLE users_new RENAME TO users;
                """
            )

        # Notification routing columns.
        notification_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(notifications)")
        }
        notification_new_columns = {
            "audience": "TEXT NOT NULL DEFAULT 'teacher'",
            "student_id": "INTEGER",
            "channel": "TEXT NOT NULL DEFAULT 'in_app'",
            "status": "TEXT NOT NULL DEFAULT 'new'",
            "recipient": "TEXT",
        }
        for column, definition in notification_new_columns.items():
            if column not in notification_columns:
                conn.execute(
                    f"ALTER TABLE notifications ADD COLUMN {column} {definition}"
                )

        # Student ID uniqueness (created after the migration adds the column so
        # older databases can be upgraded safely).
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_students_code
                ON students(student_code)
                WHERE student_code IS NOT NULL AND student_code <> ''
            """
        )


# ---------------------------------------------------------------------------
# Phase 1 functions: students and their registration photos
# ---------------------------------------------------------------------------
def get_student_by_roll(roll_number: str):
    """Return one student row, or None if the roll number is not registered."""
    with db_connection() as conn:
        return conn.execute(
            "SELECT * FROM students WHERE roll_number = ?", (roll_number,)
        ).fetchone()


def get_student(student_id: int):
    """Return one student row by database id (used by the student dashboard)."""
    with db_connection() as conn:
        return conn.execute(
            "SELECT * FROM students WHERE id = ?", (student_id,)
        ).fetchone()


def save_registration(
    name: str,
    roll_number: str,
    class_name: str,
    image_paths: list[Path],
    guardian_name: str = "",
    guardian_contact: str = "",
    consent_given: bool = False,
    consent_note: str = "",
    student_contact: str = "",
    student_code: str = "",
) -> int:
    """Save the student and all face image paths in ONE transaction.

    If anything fails (for example duplicate roll number), nothing is saved.
    Consent is stored so the privacy page can show who agreed and when.
    """
    relative_paths = [relative_to_base(path) for path in image_paths]
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    code = (student_code or "").strip() or None

    with db_connection() as conn:
        if code is not None:
            clash = conn.execute(
                "SELECT id FROM students WHERE student_code = ?", (code,)
            ).fetchone()
            if clash is not None:
                raise ValueError(f"Student ID {code} is already registered.")
        cursor = conn.execute(
            """
            INSERT INTO students (
                name, roll_number, student_code, class_name, guardian_name,
                guardian_contact, student_contact, consent_given, consent_at,
                consent_note
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                name.strip(),
                roll_number.strip(),
                code,
                class_name.strip(),
                guardian_name.strip(),
                guardian_contact.strip(),
                student_contact.strip(),
                1 if consent_given else 0,
                now if consent_given else None,
                (consent_note or "").strip(),
            ),
        )
        student_id = cursor.lastrowid

        conn.executemany(
            """
            INSERT INTO face_images (student_id, file_path)
            VALUES (?, ?)
            """,
            [(student_id, path) for path in relative_paths],
        )
        if consent_given:
            conn.execute(
                """
                INSERT INTO consent_events (student_id, action, event_time, note)
                VALUES (?, 'CONSENT_GIVEN', ?, ?)
                """,
                (student_id, now, (consent_note or "").strip()),
            )
        return student_id


def list_students():
    """Small helper used in testing and later in the teacher dashboard."""
    with db_connection() as conn:
        return conn.execute(
            """
            SELECT s.id, s.name, s.roll_number, s.student_code, s.class_name,
                   s.created_at,
                   COUNT(f.id) AS photo_count,
                   s.guardian_name, s.guardian_contact, s.student_contact,
                   s.consent_given, s.consent_at, s.consent_note,
                   s.biometric_deleted_at
            FROM students s
            LEFT JOIN face_images f ON f.student_id = s.id
            GROUP BY s.id
            ORDER BY s.class_name, s.roll_number
            """
        ).fetchall()


def count_face_images(student_id: int) -> int:
    with db_connection() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM face_images WHERE student_id = ?",
            (student_id,),
        ).fetchone()
        return row["n"]


# ---------------------------------------------------------------------------
# Privacy: consent, withdrawal, retention and biometric deletion
# ---------------------------------------------------------------------------
def get_consent_overview():
    """Students with consent state, guardian contact and photo count."""
    with db_connection() as conn:
        return conn.execute(
            """
            SELECT
                s.id, s.name, s.roll_number, s.student_code, s.class_name,
                s.guardian_name, s.guardian_contact, s.student_contact,
                s.consent_given, s.consent_at, s.consent_note,
                s.biometric_deleted_at,
                COUNT(f.id) AS photo_count
            FROM students s
            LEFT JOIN face_images f ON f.student_id = s.id
            GROUP BY s.id
            ORDER BY s.consent_given, s.class_name, s.roll_number
            """
        ).fetchall()


def update_student(
    student_id: int,
    name: str,
    roll_number: str,
    class_name: str,
    student_code: str = "",
    username: str = "",
) -> None:
    """Edit a student's ID, roll number, name or class (admin management)."""
    name = (name or "").strip()
    roll_number = (roll_number or "").strip()
    class_name = (class_name or "").strip()
    code = (student_code or "").strip() or None
    if not name or not roll_number or not class_name:
        raise ValueError("Name, roll number and class are required.")

    with db_connection() as conn:
        student = conn.execute(
            "SELECT name, roll_number FROM students WHERE id = ?", (student_id,)
        ).fetchone()
        if student is None:
            raise ValueError("Student not found.")

        clash = conn.execute(
            "SELECT id FROM students WHERE roll_number = ? AND id <> ?",
            (roll_number, student_id),
        ).fetchone()
        if clash is not None:
            raise ValueError(f"Roll number {roll_number} is already used.")

        if code is not None:
            clash = conn.execute(
                "SELECT id FROM students WHERE student_code = ? AND id <> ?",
                (code, student_id),
            ).fetchone()
            if clash is not None:
                raise ValueError(f"Student ID {code} is already used.")

        conn.execute(
            """
            UPDATE students
            SET name = ?, roll_number = ?, class_name = ?, student_code = ?
            WHERE id = ?
            """,
            (name, roll_number, class_name, code, student_id),
        )
        _write_audit(
            conn,
            username,
            "STUDENT_UPDATED",
            f"{student['name']} ({student['roll_number']}) -> {name} ({roll_number})",
        )


def update_student_contacts(
    student_id: int,
    guardian_name: str = "",
    guardian_contact: str = "",
    student_contact: str = "",
    username: str = "",
) -> None:
    """Update guardian/student contact details used by notifications."""
    with db_connection() as conn:
        student = conn.execute(
            "SELECT name, roll_number FROM students WHERE id = ?", (student_id,)
        ).fetchone()
        if student is None:
            raise ValueError("Student not found.")
        conn.execute(
            """
            UPDATE students
            SET guardian_name = ?, guardian_contact = ?, student_contact = ?
            WHERE id = ?
            """,
            (
                (guardian_name or "").strip(),
                (guardian_contact or "").strip(),
                (student_contact or "").strip(),
                student_id,
            ),
        )
        _write_audit(
            conn,
            username,
            "CONTACTS_UPDATED",
            f"{student['name']} ({student['roll_number']})",
        )


def record_consent(student_id: int, note: str = "", username: str = "") -> None:
    """Record (or re-record) consent for a student."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db_connection() as conn:
        student = conn.execute(
            "SELECT name FROM students WHERE id = ?", (student_id,)
        ).fetchone()
        if student is None:
            raise ValueError("Student not found.")
        conn.execute(
            """
            UPDATE students
            SET consent_given = 1, consent_at = ?, consent_note = ?,
                biometric_deleted_at = NULL
            WHERE id = ?
            """,
            (now, (note or "").strip(), student_id),
        )
        conn.execute(
            """
            INSERT INTO consent_events (student_id, action, event_time, note)
            VALUES (?, 'CONSENT_GIVEN', ?, ?)
            """,
            (student_id, now, (note or "").strip()),
        )
        _write_audit(
            conn, username, "CONSENT_GIVEN", f"{student['name']} (id {student_id})"
        )


def withdraw_consent(student_id: int, note: str = "", username: str = "") -> dict:
    """Withdraw consent and delete the student's biometric photos.

    Attendance records are kept (they are not biometric data), but the face
    gallery is removed and the LBPH model must be rebuilt.
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    deleted_files = 0
    missing_files = 0
    with db_connection() as conn:
        student = conn.execute(
            "SELECT name, roll_number FROM students WHERE id = ?", (student_id,)
        ).fetchone()
        if student is None:
            raise ValueError("Student not found.")

        photos = conn.execute(
            "SELECT file_path FROM face_images WHERE student_id = ?", (student_id,)
        ).fetchall()
        for photo in photos:
            path = absolute_from_relative(photo["file_path"])
            try:
                if path.exists():
                    path.unlink()
                    deleted_files += 1
                else:
                    missing_files += 1
            except OSError:
                missing_files += 1

        conn.execute("DELETE FROM face_images WHERE student_id = ?", (student_id,))
        conn.execute(
            """
            UPDATE students
            SET consent_given = 0, biometric_deleted_at = ?, consent_note = ?
            WHERE id = ?
            """,
            (now, (note or "").strip(), student_id),
        )
        conn.execute(
            """
            INSERT INTO consent_events (student_id, action, event_time, note)
            VALUES (?, 'CONSENT_WITHDRAWN', ?, ?)
            """,
            (student_id, now, (note or "").strip()),
        )
        _write_audit(
            conn,
            username,
            "BIOMETRICS_DELETED",
            f"{student['name']} ({student['roll_number']}): {deleted_files} files",
        )
    return {
        "name": student["name"],
        "roll_number": student["roll_number"],
        "deleted_files": deleted_files,
        "missing_files": missing_files,
        "at": now,
    }


def purge_expired_biometrics(days: int, username: str = "") -> list[dict]:
    """Delete biometrics for consents older than `days`. Returns a report list."""
    if days <= 0:
        raise ValueError("Retention days must be greater than zero.")
    cutoff = (datetime.now() - timedelta(days=int(days))).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT s.id, s.name, s.roll_number
            FROM students s
            WHERE s.consent_given = 1
              AND s.consent_at IS NOT NULL
              AND s.consent_at < ?
              AND EXISTS (SELECT 1 FROM face_images f WHERE f.student_id = s.id)
            ORDER BY s.consent_at
            """,
            (cutoff,),
        ).fetchall()

    reports = []
    for row in rows:
        reports.append(
            withdraw_consent(
                row["id"],
                note=f"Retention limit reached ({days} days)",
                username=username,
            )
        )
    return reports


def list_consent_events(student_id: int | None = None, limit: int = 100):
    with db_connection() as conn:
        if student_id is None:
            return conn.execute(
                """
                SELECT e.event_time, e.action, e.note, s.name, s.roll_number
                FROM consent_events e
                JOIN students s ON s.id = e.student_id
                ORDER BY e.id DESC LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
        return conn.execute(
            """
            SELECT e.event_time, e.action, e.note, s.name, s.roll_number
            FROM consent_events e
            JOIN students s ON s.id = e.student_id
            WHERE e.student_id = ?
            ORDER BY e.id DESC LIMIT ?
            """,
            (student_id, int(limit)),
        ).fetchall()


def delete_student(student_id: int) -> dict:
    """Delete a student, their DB rows, and their face image files.

    Returns a small report for the UI.
    """
    with db_connection() as conn:
        student = conn.execute(
            "SELECT id, name, roll_number FROM students WHERE id = ?",
            (student_id,),
        ).fetchone()
        if student is None:
            raise ValueError("Student not found.")

        images = conn.execute(
            "SELECT file_path FROM face_images WHERE student_id = ?",
            (student_id,),
        ).fetchall()

        # Deleting the student cascades to face_images/attendance/events.
        conn.execute("DELETE FROM students WHERE id = ?", (student_id,))

    deleted_files = 0
    missing_files = 0
    for row in images:
        path = (BASE_DIR / row["file_path"]).resolve()
        if path.exists():
            try:
                path.unlink()
                deleted_files += 1
            except OSError:
                missing_files += 1
        else:
            missing_files += 1

    # Remove empty roll-number folder if present.
    folder = BASE_DIR / "data" / "faces" / student["roll_number"]
    try:
        if folder.exists() and not any(folder.iterdir()):
            folder.rmdir()
    except OSError:
        pass

    return {
        "name": student["name"],
        "roll_number": student["roll_number"],
        "deleted_files": deleted_files,
        "missing_files": missing_files,
    }


# ---------------------------------------------------------------------------
# Phase 4/5: class sessions and attendance
# ---------------------------------------------------------------------------
def create_session(
    subject: str,
    class_name: str,
    start_time: str,
    end_time: str,
    late_limit_minutes: int,
    missing_alert_minutes: int = 3,
) -> int:
    """Create a class session and prefill attendance rows as Absent."""
    with db_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO class_sessions (
                subject, class_name, start_time, end_time,
                late_limit_minutes, missing_alert_minutes, status
            ) VALUES (?, ?, ?, ?, ?, ?, 'active')
            """,
            (
                subject.strip(),
                class_name.strip(),
                start_time,
                end_time,
                int(late_limit_minutes),
                int(missing_alert_minutes),
            ),
        )
        session_id = cursor.lastrowid

        students = conn.execute(
            "SELECT id FROM students WHERE class_name = ? ORDER BY roll_number",
            (class_name.strip(),),
        ).fetchall()
        conn.executemany(
            """
            INSERT OR IGNORE INTO attendance (session_id, student_id, status)
            VALUES (?, ?, 'Absent')
            """,
            [(session_id, row["id"]) for row in students],
        )
        _push(
            conn,
            session_id,
            "SESSION_STARTED",
            f"Class started: {subject.strip()} / {class_name.strip()}",
        )
        return session_id


def get_active_session():
    with db_connection() as conn:
        return conn.execute(
            """
            SELECT * FROM class_sessions
            WHERE status = 'active'
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()


def mark_left_early(session_id: int, roll_number: str, when: str | None = None) -> dict | None:
    """Flag a student who left and has not come back as "Left Early"."""
    when = when or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db_connection() as conn:
        row = conn.execute(
            """
            SELECT a.id, a.first_seen, a.left_early, s.id AS student_id,
                   s.name, s.roll_number
            FROM attendance a
            JOIN students s ON s.id = a.student_id
            WHERE a.session_id = ? AND s.roll_number = ?
            """,
            (session_id, roll_number),
        ).fetchone()
        if row is None or row["first_seen"] is None or row["left_early"]:
            return None

        message = f"{row['name']} left early at {when}"
        conn.execute(
            """
            UPDATE attendance
            SET left_early = 1, left_early_at = ?,
                notes = CASE WHEN notes IS NULL OR notes = '' THEN ? ELSE notes || ' | ' || ? END
            WHERE id = ?
            """,
            (when, message, message, row["id"]),
        )
        conn.execute(
            """
            INSERT INTO attendance_events (attendance_id, event_type, event_time, message)
            VALUES (?, 'CLASS_END', ?, ?)
            """,
            (row["id"], when, message),
        )
        _push(conn, session_id, "LEFT_EARLY", message)
        _push_parent(
            conn,
            row["student_id"],
            session_id,
            "LEFT_EARLY",
            f"{row['name']} left class early at {when} and has not returned.",
        )
        return {"name": row["name"], "roll_number": row["roll_number"], "left_early_at": when}


def finalize_session(session_id: int, when: str | None = None) -> list[dict]:
    """At class end, mark every student still missing as Left Early.

    A student is still missing when their latest EXIT_ALERT has no RETURN
    after it and their exit was not permitted by the teacher.
    """
    when = when or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    flagged = []
    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT a.id, s.id AS student_id, s.name, s.roll_number
            FROM attendance a
            JOIN students s ON s.id = a.student_id
            WHERE a.session_id = ?
              AND a.left_early = 0
              AND a.permitted_exit = 0
              AND a.first_seen IS NOT NULL
            """,
            (session_id,),
        ).fetchall()

        for row in rows:
            last_alert = conn.execute(
                """
                SELECT id FROM attendance_events
                WHERE attendance_id = ? AND event_type = 'EXIT_ALERT'
                ORDER BY id DESC LIMIT 1
                """,
                (row["id"],),
            ).fetchone()
            if last_alert is None:
                continue

            returned = conn.execute(
                """
                SELECT id FROM attendance_events
                WHERE attendance_id = ? AND event_type = 'RETURN' AND id > ?
                LIMIT 1
                """,
                (row["id"], last_alert["id"]),
            ).fetchone()
            if returned is not None:
                continue

            message = f"{row['name']} did not return before class end"
            conn.execute(
                """
                UPDATE attendance
                SET left_early = 1, left_early_at = ?,
                    notes = CASE WHEN notes IS NULL OR notes = '' THEN ? ELSE notes || ' | ' || ? END
                WHERE id = ?
                """,
                (when, message, message, row["id"]),
            )
            conn.execute(
                """
                INSERT INTO attendance_events (attendance_id, event_type, event_time, message)
                VALUES (?, 'CLASS_END', ?, ?)
                """,
                (row["id"], when, message),
            )
            _push(conn, session_id, "LEFT_EARLY", message)
            _push_parent(
                conn,
                row["student_id"],
                session_id,
                "LEFT_EARLY",
                f"{row['name']} did not return before class ended.",
            )
            flagged.append(
                {"name": row["name"], "roll_number": row["roll_number"], "left_early_at": when}
            )

    return flagged


def end_session(session_id: int) -> list[dict]:
    """End the class and automatically mark missing students as Left Early."""
    flagged = finalize_session(session_id)
    with db_connection() as conn:
        conn.execute(
            """
            UPDATE class_sessions
            SET status = 'ended', ended_at = datetime('now','localtime')
            WHERE id = ?
            """,
            (session_id,),
        )
        # Notify guardians, students and teachers of students who never
        # showed up at all.
        absentees = conn.execute(
            """
            SELECT s.id AS student_id, s.name, s.roll_number
            FROM attendance a
            JOIN students s ON s.id = a.student_id
            WHERE a.session_id = ? AND a.first_seen IS NULL
            """,
            (session_id,),
        ).fetchall()
        for row in absentees:
            absent_message = (
                f"{row['name']} ({row['roll_number']}) was marked absent "
                "for this class session."
            )
            _push(
                conn,
                session_id,
                "ABSENT",
                absent_message,
                audience="teacher",
            )
            _push_parent(
                conn,
                row["student_id"],
                session_id,
                "ABSENT",
                absent_message,
            )
            _push_student(
                conn,
                row["student_id"],
                session_id,
                "ABSENT",
                absent_message,
            )
        _push(conn, session_id, "SESSION_ENDED", "Class session ended")
    return flagged


def list_session_attendance(session_id: int):
    with db_connection() as conn:
        return conn.execute(
            """
            SELECT
                a.id AS attendance_id,
                s.name,
                s.roll_number,
                s.class_name,
                a.status,
                a.first_seen,
                a.last_seen,
                a.exit_time,
                a.total_away_seconds,
                a.permitted_exit,
                a.left_early,
                a.left_early_at,
                (
                    SELECT e.event_time FROM attendance_events e
                    WHERE e.attendance_id = a.id AND e.event_type = 'EXIT_ALERT'
                    ORDER BY e.id DESC LIMIT 1
                ) AS last_alert,
                (
                    SELECT e.event_time FROM attendance_events e
                    WHERE e.attendance_id = a.id AND e.event_type = 'RETURN'
                    ORDER BY e.id DESC LIMIT 1
                ) AS last_return
            FROM attendance a
            JOIN students s ON s.id = a.student_id
            WHERE a.session_id = ?
            ORDER BY s.roll_number
            """,
            (session_id,),
        ).fetchall()


def mark_seen(session_id: int, roll_number: str, seen_time: str, late_limit_minutes: int, session_start: str) -> dict | None:
    """Mark a student Present/Late on first sight. Update last_seen always.

    Returns info about what changed, or None if student not in this session.
    """
    with db_connection() as conn:
        row = conn.execute(
            """
            SELECT a.id, a.status, a.first_seen, s.id AS student_id,
                   s.name, s.roll_number
            FROM attendance a
            JOIN students s ON s.id = a.student_id
            WHERE a.session_id = ? AND s.roll_number = ?
            """,
            (session_id, roll_number),
        ).fetchone()
        if row is None:
            return None

        # Always update last_seen.
        if row["first_seen"] is None:
            from datetime import datetime, timedelta

            fmt = "%Y-%m-%d %H:%M:%S"
            start_dt = datetime.strptime(session_start, fmt)
            seen_dt = datetime.strptime(seen_time, fmt)
            status = "Late" if seen_dt > start_dt + timedelta(minutes=int(late_limit_minutes)) else "Present"

            conn.execute(
                """
                UPDATE attendance
                SET status = ?, first_seen = ?, last_seen = ?
                WHERE id = ?
                """,
                (status, seen_time, seen_time, row["id"]),
            )
            conn.execute(
                """
                INSERT INTO attendance_events (attendance_id, event_type, event_time, message)
                VALUES (?, 'ENTRY', ?, ?)
                """,
                (row["id"], seen_time, f"{row['name']} marked {status}"),
            )
            if status == "Late":
                _push(
                    conn,
                    session_id,
                    "LATE_ARRIVAL",
                    f"{row['name']} ({row['roll_number']}) arrived late at {seen_time}",
                )
                _push_parent(
                    conn,
                    row["student_id"],
                    session_id,
                    "LATE_ARRIVAL",
                    f"{row['name']} arrived late to class at {seen_time}.",
                )
            return {"name": row["name"], "roll_number": row["roll_number"], "status": status, "first_time": True, "returned": False}

        # If student was marked missing, record return.
        missing = conn.execute(
            """
            SELECT id, event_time FROM attendance_events
            WHERE attendance_id = ? AND event_type = 'EXIT_ALERT'
            ORDER BY id DESC LIMIT 1
            """,
            (row["id"],),
        ).fetchone()
        has_return = None
        if missing:
            has_return = conn.execute(
                """
                SELECT id FROM attendance_events
                WHERE attendance_id = ? AND event_type = 'RETURN' AND id > ?
                ORDER BY id DESC LIMIT 1
                """,
                (row["id"], missing["id"]),
            ).fetchone()

        returned = False
        away_seconds = None
        if missing and has_return is None:
            from datetime import datetime

            fmt = "%Y-%m-%d %H:%M:%S"
            away_seconds = int((datetime.strptime(seen_time, fmt) - datetime.strptime(missing["event_time"], fmt)).total_seconds())
            conn.execute(
                "UPDATE attendance SET total_away_seconds = total_away_seconds + ?, last_seen = ?, left_early = 0, left_early_at = NULL, exit_time = NULL WHERE id = ?",
                (max(away_seconds, 0), seen_time, row["id"]),
            )
            conn.execute(
                """
                INSERT INTO attendance_events (attendance_id, event_type, event_time, away_seconds, message)
                VALUES (?, 'RETURN', ?, ?, ?)
                """,
                (row["id"], seen_time, max(away_seconds, 0), f"{row['name']} returned"),
            )
            _push(
                conn,
                session_id,
                "RETURN",
                f"{row['name']} ({row['roll_number']}) returned after {max(away_seconds, 0)} sec",
            )
            returned = True
        else:
            conn.execute("UPDATE attendance SET last_seen = ? WHERE id = ?", (seen_time, row["id"]))

        return {
            "name": row["name"],
            "roll_number": row["roll_number"],
            "status": row["status"],
            "first_time": False,
            "returned": returned,
            "away_seconds": away_seconds,
        }


def mark_exit_alert(session_id: int, roll_number: str, alert_time: str, missing_since: str) -> bool:
    """Record one exit alert. Returns False if already alerted and not returned."""
    with db_connection() as conn:
        row = conn.execute(
            """
            SELECT a.id, s.id AS student_id, s.name FROM attendance a
            JOIN students s ON s.id = a.student_id
            WHERE a.session_id = ? AND s.roll_number = ? AND a.first_seen IS NOT NULL
            """,
            (session_id, roll_number),
        ).fetchone()
        if row is None:
            return False
        last_alert = conn.execute(
            "SELECT id FROM attendance_events WHERE attendance_id = ? AND event_type='EXIT_ALERT' ORDER BY id DESC LIMIT 1",
            (row["id"],),
        ).fetchone()
        if last_alert:
            returned = conn.execute(
                "SELECT id FROM attendance_events WHERE attendance_id = ? AND event_type='RETURN' AND id > ? ORDER BY id DESC LIMIT 1",
                (row["id"], last_alert["id"]),
            ).fetchone()
            if returned is None:
                return False
        conn.execute(
            "INSERT INTO attendance_events (attendance_id, event_type, event_time, message) VALUES (?, 'EXIT_ALERT', ?, ?)",
            (row["id"], alert_time, f"Missing since {missing_since}"),
        )
        conn.execute(
            "UPDATE attendance SET exit_time = ? WHERE id = ?",
            (missing_since, row["id"]),
        )
        _push(
            conn,
            session_id,
            "EXIT_ALERT",
            f"{row['name']} ({roll_number}) missing since {missing_since}",
        )
        _push_parent(
            conn,
            row["student_id"],
            session_id,
            "EXIT_ALERT",
            f"{row['name']} has been missing from class since {missing_since}.",
        )
        return True


def set_permitted_exit(session_id: int, roll_number: str, permitted: bool) -> None:
    with db_connection() as conn:
        conn.execute(
            """
            UPDATE attendance SET permitted_exit = ?
            WHERE session_id = ? AND student_id = (SELECT id FROM students WHERE roll_number = ?)
            """,
            (1 if permitted else 0, session_id, roll_number),
        )
        if permitted:
            _push(
                conn,
                session_id,
                "PERMITTED_EXIT",
                f"{roll_number} has a permitted exit (no alert)",
            )


def clear_left_early(session_id: int, roll_number: str) -> None:
    """Undo a Left Early mark (teacher correction)."""
    with db_connection() as conn:
        conn.execute(
            """
            UPDATE attendance SET left_early = 0, left_early_at = NULL
            WHERE session_id = ? AND student_id = (SELECT id FROM students WHERE roll_number = ?)
            """,
            (session_id, roll_number),
        )


def list_sessions():
    with db_connection() as conn:
        return conn.execute(
            "SELECT * FROM class_sessions ORDER BY id DESC"
        ).fetchall()


def get_session_report(session_id: int):
    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT
                s.name,
                s.roll_number,
                s.student_code,
                s.class_name,
                a.status,
                a.first_seen,
                a.last_seen,
                a.exit_time,
                a.total_away_seconds,
                a.permitted_exit,
                a.manual_override,
                a.corrected_status,
                a.left_early,
                a.left_early_at,
                a.notes
            FROM attendance a
            JOIN students s ON s.id = a.student_id
            WHERE a.session_id = ?
            ORDER BY s.roll_number
            """,
            (session_id,),
        ).fetchall()

        report = []
        for r in rows:
            events = conn.execute(
                """
                SELECT event_type, event_time, away_seconds, message
                FROM attendance_events
                WHERE attendance_id = (
                    SELECT id FROM attendance WHERE session_id = ? AND student_id = (
                        SELECT id FROM students WHERE roll_number = ?
                    )
                )
                ORDER BY id
                """,
                (session_id, r["roll_number"]),
            ).fetchall()
            exits = [e["event_time"] for e in events if e["event_type"] == "EXIT_ALERT"]
            returns = [e["event_time"] for e in events if e["event_type"] == "RETURN"]
            report.append({
                "name": r["name"],
                "roll_number": r["roll_number"],
                "student_code": r["student_code"],
                "class_name": r["class_name"],
                "status": "Left Early" if r["left_early"] else (r["corrected_status"] or r["status"]),
                "base_status": r["corrected_status"] or r["status"],
                "left_early": bool(r["left_early"]),
                "left_early_at": r["left_early_at"],
                "original_status": r["status"],
                "first_seen": r["first_seen"],
                "last_seen": r["last_seen"],
                "exit_time": r["exit_time"],
                "exits": " | ".join(exits),
                "returns": " | ".join(returns),
                "total_away_seconds": r["total_away_seconds"],
                "permitted_exit": bool(r["permitted_exit"]),
                "manual_override": bool(r["manual_override"]),
                "notes": r["notes"] or "",
            })
        return report


def apply_manual_correction(session_id: int, roll_number: str, new_status: str, note: str = "") -> None:
    with db_connection() as conn:
        row = conn.execute(
            """
            SELECT a.id FROM attendance a
            JOIN students s ON s.id = a.student_id
            WHERE a.session_id = ? AND s.roll_number = ?
            """,
            (session_id, roll_number),
        ).fetchone()
        if row is None:
            raise ValueError("Attendance row not found.")
        conn.execute(
            """
            UPDATE attendance
            SET manual_override = 1, corrected_status = ?, notes = ?
            WHERE id = ?
            """,
            (new_status, note.strip(), row["id"]),
        )
        conn.execute(
            """
            INSERT INTO attendance_events (attendance_id, event_type, event_time, message)
            VALUES (?, 'MANUAL_CORRECTION', datetime('now','localtime'), ?)
            """,
            (row["id"], f"Manual correction: {new_status}. {note.strip()}".strip()),
        )


def get_overall_summary():
    """Per-student attendance across all class sessions."""
    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT
                s.name,
                s.roll_number,
                s.class_name,
                COUNT(*) AS total_sessions,
                SUM(CASE WHEN COALESCE(a.corrected_status, a.status) IN ('Present', 'Late') THEN 1 ELSE 0 END) AS attended,
                SUM(CASE WHEN COALESCE(a.corrected_status, a.status) = 'Present' THEN 1 ELSE 0 END) AS present,
                SUM(CASE WHEN COALESCE(a.corrected_status, a.status) = 'Late' THEN 1 ELSE 0 END) AS late,
                SUM(CASE WHEN COALESCE(a.corrected_status, a.status) = 'Absent' THEN 1 ELSE 0 END) AS absent,
                SUM(a.left_early) AS left_early
            FROM attendance a
            JOIN students s ON s.id = a.student_id
            GROUP BY s.id
            ORDER BY s.roll_number
            """
        ).fetchall()

    summary = []
    for row in rows:
        item = dict(row)
        total = item["total_sessions"]
        item["attendance_pct"] = round((item["attended"] / total) * 100, 1) if total else 0.0
        summary.append(item)
    return summary


# ---------------------------------------------------------------------------
# Login / users
# ---------------------------------------------------------------------------
def _hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000
    ).hex()
    return f"{salt}${digest}"


def _check_password(password: str, stored: str) -> bool:
    try:
        salt, digest = stored.split("$", 1)
    except ValueError:
        return False
    calculated = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000
    ).hex()
    return secrets.compare_digest(calculated, digest)


def ensure_default_admin(username: str = "admin", password: str = "admin123") -> None:
    """Create the first admin account once, so the app is never locked out."""
    with db_connection() as conn:
        existing = conn.execute("SELECT id FROM users LIMIT 1").fetchone()
        if existing is not None:
            return
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
            (username, _hash_password(password)),
        )


def authenticate(username: str, password: str):
    with db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE username = ?", ((username or "").strip(),)
        ).fetchone()
    # Trim invisible spaces from the password (common with copy/paste/autofill).
    if row is None or not _check_password((password or "").strip(), row["password_hash"]):
        return None
    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "student_id": row["student_id"] if "student_id" in row.keys() else None,
        "face_login_enabled": (
            row["face_login_enabled"] if "face_login_enabled" in row.keys() else 0
        ),
        "fingerprint_enabled": (
            row["fingerprint_enabled"] if "fingerprint_enabled" in row.keys() else 0
        ),
    }


def reset_password(username: str, new_password: str, role: str = "admin") -> str:
    """Reset an account password, or create the account if it does not exist.

    Used by reset_login.py when the local admin password is lost.
    Returns "updated" or "created".
    """
    username = (username or "").strip()
    if not username:
        raise ValueError("Username is required.")
    if len((new_password or "").strip()) < 4:
        raise ValueError("Password needs at least 4 characters.")
    if role not in ("admin", "teacher"):
        raise ValueError("Role must be 'admin' or 'teacher'.")

    with db_connection() as conn:
        row = conn.execute(
            "SELECT id FROM users WHERE username = ?", (username,)
        ).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                (username, _hash_password(new_password.strip()), role),
            )
            return "created"
        conn.execute(
            "UPDATE users SET password_hash = ?, failed_attempts = 0, "
            "locked_until = NULL WHERE id = ?",
            (_hash_password(new_password.strip()), row["id"]),
        )
        return "updated"


def create_user(
    username: str,
    password: str,
    role: str = "teacher",
    student_id: int | None = None,
) -> int:
    username = (username or "").strip()
    if not username or len(password or "") < 4:
        raise ValueError("Username is required and password needs at least 4 characters.")
    if role not in ("admin", "teacher", "student"):
        raise ValueError("Role must be 'admin', 'teacher' or 'student'.")
    with db_connection() as conn:
        if role == "student":
            if student_id is None:
                raise ValueError("Choose the student this login belongs to.")
            student = conn.execute(
                "SELECT id FROM students WHERE id = ?", (student_id,)
            ).fetchone()
            if student is None:
                raise ValueError("Student not found.")
            linked = conn.execute(
                "SELECT id FROM users WHERE student_id = ?", (student_id,)
            ).fetchone()
            if linked is not None:
                raise ValueError("That student already has a login account.")
        else:
            student_id = None
        try:
            cursor = conn.execute(
                "INSERT INTO users (username, password_hash, role, student_id) "
                "VALUES (?, ?, ?, ?)",
                (username, _hash_password(password), role, student_id),
            )
        except Exception as exc:
            if isinstance(exc, sqlite3.IntegrityError) or "Duplicate" in str(exc):
                raise ValueError("That username already exists.") from exc
            raise
        return cursor.lastrowid


def list_users():
    with db_connection() as conn:
        return conn.execute(
            """
            SELECT u.id, u.username, u.role, u.student_id, u.created_at,
                   u.totp_enabled, u.face_login_enabled, u.fingerprint_enabled,
                   u.last_login_at, u.last_login_ip, s.name AS student_name,
                   s.roll_number, s.student_code
            FROM users u
            LEFT JOIN students s ON s.id = u.student_id
            ORDER BY u.username
            """
        ).fetchall()


def delete_user(user_id: int) -> None:
    with db_connection() as conn:
        row = conn.execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            return
        admins = conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE role = 'admin'"
        ).fetchone()["c"]
        if row["role"] == "admin" and admins <= 1:
            raise ValueError("Cannot delete the last admin account.")
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))


# ---------------------------------------------------------------------------
# Staff face login (admin / teacher biometrics)
# ---------------------------------------------------------------------------
def get_user(user_id: int):
    with db_connection() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()


def add_staff_face(user_id: int, file_path: str) -> int:
    with db_connection() as conn:
        cursor = conn.execute(
            "INSERT INTO staff_face_images (user_id, file_path) VALUES (?, ?)",
            (user_id, file_path),
        )
        return cursor.lastrowid


def count_staff_faces(user_id: int) -> int:
    with db_connection() as conn:
        return conn.execute(
            "SELECT COUNT(*) AS c FROM staff_face_images WHERE user_id = ?",
            (user_id,),
        ).fetchone()["c"]


def list_staff_faces(user_id: int):
    with db_connection() as conn:
        return conn.execute(
            "SELECT * FROM staff_face_images WHERE user_id = ? ORDER BY id",
            (user_id,),
        ).fetchall()


def delete_staff_faces(user_id: int) -> list[str]:
    """Remove the database rows and return the stored file paths."""
    with db_connection() as conn:
        rows = conn.execute(
            "SELECT file_path FROM staff_face_images WHERE user_id = ?", (user_id,)
        ).fetchall()
        conn.execute("DELETE FROM staff_face_images WHERE user_id = ?", (user_id,))
        conn.execute(
            "UPDATE users SET face_login_enabled = 0 WHERE id = ?", (user_id,)
        )
    return [row["file_path"] for row in rows]


def set_face_login(user_id: int, enabled: bool, username: str = "") -> None:
    with db_connection() as conn:
        conn.execute(
            "UPDATE users SET face_login_enabled = ? WHERE id = ?",
            (1 if enabled else 0, user_id),
        )
        _write_audit(
            conn,
            username,
            "FACE_LOGIN_ENABLED" if enabled else "FACE_LOGIN_DISABLED",
            f"user id {user_id}",
        )


def list_face_login_users():
    """Admin/teacher accounts that have enabled face login."""
    with db_connection() as conn:
        return conn.execute(
            """
            SELECT u.id, u.username, u.role, u.face_login_enabled,
                   COUNT(f.id) AS face_count
            FROM users u
            LEFT JOIN staff_face_images f ON f.user_id = u.id
            WHERE u.role IN ('admin', 'teacher')
            GROUP BY u.id
            ORDER BY u.username
            """
        ).fetchall()


# ---------------------------------------------------------------------------
# Fingerprint / Windows Hello login (admin / teacher biometrics)
# ---------------------------------------------------------------------------
def get_user_by_username(username: str):
    with db_connection() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE username = ?", ((username or "").strip(),)
        ).fetchone()


def add_webauthn_credential(
    user_id: int,
    credential_id: str,
    public_key: bytes,
    sign_count: int = 0,
    label: str = "Fingerprint",
) -> int:
    with db_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO staff_webauthn_credentials
                (user_id, credential_id, public_key, sign_count, label)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, credential_id, public_key, int(sign_count), label),
        )
        return cursor.lastrowid


def list_webauthn_credentials(user_id: int):
    with db_connection() as conn:
        return conn.execute(
            "SELECT * FROM staff_webauthn_credentials WHERE user_id = ? ORDER BY id",
            (user_id,),
        ).fetchall()


def get_webauthn_credential(credential_id: str):
    with db_connection() as conn:
        return conn.execute(
            "SELECT * FROM staff_webauthn_credentials WHERE credential_id = ?",
            (credential_id,),
        ).fetchone()


def count_webauthn_credentials(user_id: int) -> int:
    with db_connection() as conn:
        return conn.execute(
            "SELECT COUNT(*) AS c FROM staff_webauthn_credentials WHERE user_id = ?",
            (user_id,),
        ).fetchone()["c"]


def update_webauthn_use(credential_id: str, sign_count: int) -> None:
    _, now = _now_pair()
    with db_connection() as conn:
        conn.execute(
            """
            UPDATE staff_webauthn_credentials
            SET sign_count = ?, last_used_at = ?
            WHERE credential_id = ?
            """,
            (int(sign_count), now, credential_id),
        )


def delete_webauthn_credentials(user_id: int) -> int:
    with db_connection() as conn:
        count = conn.execute(
            "SELECT COUNT(*) AS c FROM staff_webauthn_credentials WHERE user_id = ?",
            (user_id,),
        ).fetchone()["c"]
        conn.execute(
            "DELETE FROM staff_webauthn_credentials WHERE user_id = ?", (user_id,)
        )
        conn.execute(
            "UPDATE users SET fingerprint_enabled = 0 WHERE id = ?", (user_id,)
        )
    return int(count)


def set_fingerprint_login(user_id: int, enabled: bool, username: str = "") -> None:
    with db_connection() as conn:
        conn.execute(
            "UPDATE users SET fingerprint_enabled = ? WHERE id = ?",
            (1 if enabled else 0, user_id),
        )
        _write_audit(
            conn,
            username,
            "FINGERPRINT_LOGIN_ENABLED" if enabled else "FINGERPRINT_LOGIN_DISABLED",
            f"user id {user_id}",
        )


# ---------------------------------------------------------------------------
# Audit log and login protection (2FA, lockout, suspicious logins)
# ---------------------------------------------------------------------------
def _write_audit(conn, username, action: str, detail: str = "") -> None:
    conn.execute(
        "INSERT INTO audit_log (username, action, detail) VALUES (?, ?, ?)",
        ((username or "").strip() or None, action, detail),
    )


def write_audit(username, action: str, detail: str = "") -> None:
    with db_connection() as conn:
        _write_audit(conn, username, action, detail)


def list_audit_log(limit: int = 100):
    with db_connection() as conn:
        return conn.execute(
            "SELECT created_at, username, action, detail FROM audit_log "
            "ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()


def _public_user(row) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "student_id": row["student_id"] if "student_id" in row.keys() else None,
        "face_login_enabled": (
            row["face_login_enabled"] if "face_login_enabled" in row.keys() else 0
        ),
        "fingerprint_enabled": (
            row["fingerprint_enabled"] if "fingerprint_enabled" in row.keys() else 0
        ),
    }


def _now_pair():
    now_dt = datetime.now()
    return now_dt, now_dt.strftime("%Y-%m-%d %H:%M:%S")


def _record_failed_attempt(conn, username: str, ip: str, user_agent: str) -> None:
    _, now = _now_pair()
    conn.execute(
        """
        INSERT INTO login_attempts (username, success, ip, user_agent, attempted_at)
        VALUES (?, 0, ?, ?, ?)
        """,
        (username, ip, user_agent, now),
    )


def attempt_login(username: str, password: str, ip: str = "", user_agent: str = "") -> dict:
    """Password + lockout check. Returns a status dict.

    status is one of: ok, invalid, locked, totp_required.
    """
    username = (username or "").strip()
    password = (password or "").strip()
    now_dt, now = _now_pair()

    with db_connection() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()

        if user is not None and user["locked_until"] and user["locked_until"] > now:
            _record_failed_attempt(conn, username, ip, user_agent)
            return {"status": "locked", "locked_until": user["locked_until"]}

        if user is None or not _check_password(password, user["password_hash"]):
            _record_failed_attempt(conn, username, ip, user_agent)
            if user is None:
                return {"status": "invalid"}

            window_cutoff = (
                now_dt - timedelta(minutes=LOGIN_WINDOW_MINUTES)
            ).strftime("%Y-%m-%d %H:%M:%S")
            failures = conn.execute(
                """
                SELECT COUNT(*) AS c FROM login_attempts
                WHERE username = ? AND success = 0 AND attempted_at >= ?
                """,
                (username, window_cutoff),
            ).fetchone()["c"]
            conn.execute(
                "UPDATE users SET failed_attempts = ? WHERE id = ?",
                (failures, user["id"]),
            )

            if failures >= MAX_LOGIN_ATTEMPTS:
                lock_until = (
                    now_dt + timedelta(minutes=LOCK_MINUTES)
                ).strftime("%Y-%m-%d %H:%M:%S")
                conn.execute(
                    "UPDATE users SET locked_until = ?, failed_attempts = ? WHERE id = ?",
                    (lock_until, failures, user["id"]),
                )
                _push(
                    conn,
                    None,
                    "SUSPICIOUS_LOGIN",
                    f"Account '{username}' locked after {failures} failed logins. "
                    f"Locked until {lock_until}.",
                    audience="admin",
                )
                _write_audit(
                    conn,
                    username,
                    "LOGIN_LOCKED",
                    f"{failures} failures from {ip or 'unknown'}",
                )
                return {"status": "locked", "locked_until": lock_until}
            return {"status": "invalid", "attempts_left": MAX_LOGIN_ATTEMPTS - failures}

        if user["totp_enabled"]:
            return {
                "status": "totp_required",
                "user_id": user["id"],
                "username": user["username"],
                "role": user["role"],
            }

    return record_successful_login(user["id"], ip, user_agent)


def record_successful_login(user_id: int, ip: str = "", user_agent: str = "") -> dict:
    """Log a successful login, reset counters and flag a new IP address."""
    _, now = _now_pair()
    with db_connection() as conn:
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            return {"status": "invalid"}

        suspicious = bool(
            user["last_login_ip"] and ip and user["last_login_ip"] != ip
        )
        conn.execute(
            """
            INSERT INTO login_attempts (username, success, ip, user_agent, attempted_at)
            VALUES (?, 1, ?, ?, ?)
            """,
            (user["username"], ip, user_agent, now),
        )
        conn.execute(
            """
            UPDATE users
            SET failed_attempts = 0, locked_until = NULL,
                last_login_at = ?, last_login_ip = ?
            WHERE id = ?
            """,
            (now, ip, user_id),
        )
        _write_audit(
            conn, user["username"], "LOGIN", f"ip={ip or 'unknown'}"
        )
        if suspicious:
            _push(
                conn,
                None,
                "SUSPICIOUS_LOGIN",
                f"New login for '{user['username']}' from {ip} "
                f"(previous {user['last_login_ip']}).",
                audience="admin",
            )

    return {"status": "ok", "user": _public_user(user), "suspicious": suspicious}


def verify_totp(user_id: int, code: str) -> bool:
    """Check a 6-digit authenticator code for a user."""
    import pyotp

    code = (code or "").strip().replace(" ", "")
    if not code.isdigit():
        return False
    with db_connection() as conn:
        row = conn.execute(
            "SELECT totp_secret FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    if row is None or not row["totp_secret"]:
        return False
    return pyotp.TOTP(row["totp_secret"]).verify(code, valid_window=1)


def enable_totp(user_id: int, secret: str, username: str = "") -> None:
    if not (secret or "").strip():
        raise ValueError("Missing 2FA secret.")
    with db_connection() as conn:
        conn.execute(
            "UPDATE users SET totp_secret = ?, totp_enabled = 1 WHERE id = ?",
            (secret.strip(), user_id),
        )
        _write_audit(conn, username, "2FA_ENABLED", f"user id {user_id}")


def disable_totp(user_id: int, username: str = "") -> None:
    with db_connection() as conn:
        conn.execute(
            "UPDATE users SET totp_secret = NULL, totp_enabled = 0 WHERE id = ?",
            (user_id,),
        )
        _write_audit(conn, username, "2FA_DISABLED", f"user id {user_id}")


def get_user_security(user_id: int):
    with db_connection() as conn:
        return conn.execute(
            """
            SELECT id, username, role, totp_enabled, face_login_enabled,
                   fingerprint_enabled, last_login_at, last_login_ip,
                   failed_attempts, locked_until
            FROM users WHERE id = ?
            """,
            (user_id,),
        ).fetchone()


def list_login_attempts(limit: int = 100, failures_only: bool = False):
    query = "SELECT * FROM login_attempts"
    if failures_only:
        query += " WHERE success = 0"
    query += " ORDER BY id DESC LIMIT ?"
    with db_connection() as conn:
        return conn.execute(query, (int(limit),)).fetchall()


# ---------------------------------------------------------------------------
# Notifications (teacher alerts + parent/guardian messages)
# ---------------------------------------------------------------------------
def _push(
    conn,
    session_id,
    event_type: str,
    message: str,
    audience: str = "teacher",
    student_id=None,
    channel: str = "in_app",
    recipient=None,
    status: str = "new",
) -> None:
    conn.execute(
        """
        INSERT INTO notifications (
            session_id, event_type, message, audience, student_id,
            channel, recipient, status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            session_id,
            event_type,
            message,
            audience,
            student_id,
            channel,
            recipient,
            status,
        ),
    )


def _push_parent(
    conn, student_id, session_id, event_type: str, message: str
) -> str | None:
    """Store a guardian message on the same connection. Returns channel."""
    student = conn.execute(
        "SELECT guardian_contact FROM students WHERE id = ?", (student_id,)
    ).fetchone()
    contact = (student["guardian_contact"] or "").strip() if student else ""
    if not contact:
        return None
    channel = "email" if "@" in contact else "sms"
    _push(
        conn,
        session_id,
        event_type,
        message,
        audience="parent",
        student_id=student_id,
        channel=channel,
        recipient=contact,
    )
    return channel


def _push_student(
    conn, student_id, session_id, event_type: str, message: str
) -> str | None:
    """Store a message for the student on the same connection. Returns channel."""
    student = conn.execute(
        "SELECT student_contact FROM students WHERE id = ?", (student_id,)
    ).fetchone()
    contact = (student["student_contact"] or "").strip() if student else ""
    if not contact:
        return None
    channel = "email" if "@" in contact else "sms"
    _push(
        conn,
        session_id,
        event_type,
        message,
        audience="student",
        student_id=student_id,
        channel=channel,
        recipient=contact,
    )
    return channel


def push_student_notification(
    student_id: int,
    session_id,
    event_type: str,
    message: str,
    recipient: str | None = None,
) -> str | None:
    """Send a message to the student. Returns the channel used, or None."""
    with db_connection() as conn:
        if recipient:
            contact = recipient.strip()
            channel = "email" if "@" in contact else "sms"
            _push(
                conn,
                session_id,
                event_type,
                message,
                audience="student",
                student_id=student_id,
                channel=channel,
                recipient=contact,
            )
            return channel
        return _push_student(conn, student_id, session_id, event_type, message)


def push_notification(
    session_id,
    event_type: str,
    message: str,
    audience: str = "teacher",
    student_id=None,
    channel: str = "in_app",
    recipient=None,
) -> None:
    with db_connection() as conn:
        _push(
            conn,
            session_id,
            event_type,
            message,
            audience=audience,
            student_id=student_id,
            channel=channel,
            recipient=recipient,
        )


def push_parent_notification(
    student_id: int,
    session_id,
    event_type: str,
    message: str,
    recipient: str | None = None,
) -> str | None:
    """Send a message to the guardian. Returns the channel used, or None.

    No email/SMS provider is configured by default, so the message is stored
    in-app (the Notifications page). If the guardian contact contains '@' it is
    tagged as email so the optional SMTP sender can deliver it later.
    """
    with db_connection() as conn:
        student = conn.execute(
            "SELECT name, guardian_contact FROM students WHERE id = ?", (student_id,)
        ).fetchone()
        if student is None:
            return None
        contact = (recipient or student["guardian_contact"] or "").strip()
        if not contact and not recipient:
            return None
        channel = "email" if "@" in contact else ("sms" if contact else "in_app")
        _push(
            conn,
            session_id,
            event_type,
            message,
            audience="parent",
            student_id=student_id,
            channel=channel,
            recipient=contact or None,
        )
        return channel


def list_notifications(
    unread_only: bool = False,
    limit: int = 25,
    audience: str | None = None,
    student_id: int | None = None,
):
    clauses = []
    params = []
    if unread_only:
        clauses.append("is_read = 0")
    if audience:
        if audience == "teacher":
            clauses.append("audience IN ('teacher', 'admin')")
        else:
            clauses.append("audience = ?")
            params.append(audience)
    if student_id is not None:
        clauses.append("student_id = ?")
        params.append(student_id)
    query = "SELECT * FROM notifications"
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY id DESC LIMIT ?"
    params.append(int(limit))
    with db_connection() as conn:
        return conn.execute(query, params).fetchall()


def count_unread_notifications(audience: str | None = None) -> int:
    query = "SELECT COUNT(*) AS c FROM notifications WHERE is_read = 0"
    params = []
    if audience:
        if audience == "teacher":
            query += " AND audience IN ('teacher', 'admin')"
        else:
            query += " AND audience = ?"
            params.append(audience)
    with db_connection() as conn:
        return conn.execute(query, params).fetchone()["c"]


def mark_notifications_read(audience: str | None = None) -> None:
    query = "UPDATE notifications SET is_read = 1 WHERE is_read = 0"
    params = []
    if audience:
        if audience == "teacher":
            query += " AND audience IN ('teacher', 'admin')"
        else:
            query += " AND audience = ?"
            params.append(audience)
    with db_connection() as conn:
        conn.execute(query, params)


def generate_daily_summary(day: str | None = None, force: bool = False) -> dict:
    """Create a teacher summary and one parent summary per student for a day."""
    day = day or datetime.now().strftime("%Y-%m-%d")

    with db_connection() as conn:
        sessions = conn.execute(
            """
            SELECT COUNT(*) AS n FROM class_sessions WHERE date(start_time) = date(?)
            """,
            (day,),
        ).fetchone()["n"]

        totals = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN COALESCE(a.corrected_status, a.status) IN ('Present','Late') THEN 1 ELSE 0 END) AS present,
                SUM(CASE WHEN COALESCE(a.corrected_status, a.status) = 'Late' THEN 1 ELSE 0 END) AS late,
                SUM(CASE WHEN COALESCE(a.corrected_status, a.status) = 'Absent' THEN 1 ELSE 0 END) AS absent,
                SUM(a.left_early) AS left_early
            FROM attendance a
            JOIN class_sessions cs ON cs.id = a.session_id
            WHERE date(cs.start_time) = date(?)
            """,
            (day,),
        ).fetchone()

        total = totals["total"] or 0
        present = totals["present"] or 0
        late = totals["late"] or 0
        absent = totals["absent"] or 0
        left_early = totals["left_early"] or 0
        pct = round((present / total) * 100, 1) if total else 0.0

        already = conn.execute(
            """
            SELECT id FROM notifications
            WHERE event_type = 'DAILY_SUMMARY' AND audience = 'teacher'
              AND created_at LIKE ?
            LIMIT 1
            """,
            (f"{day}%",),
        ).fetchone()
        if already is None or force:
            _push(
                conn,
                None,
                "DAILY_SUMMARY",
                f"Daily summary {day}: {sessions} session(s), "
                f"{present}/{total} attended ({pct}%), late {late}, "
                f"absent {absent}, left early {left_early}.",
                audience="teacher",
            )

        per_student = conn.execute(
            """
            SELECT
                s.id, s.name, s.guardian_contact,
                COUNT(a.id) AS sessions,
                SUM(CASE WHEN COALESCE(a.corrected_status, a.status) IN ('Present','Late') THEN 1 ELSE 0 END) AS attended,
                SUM(CASE WHEN COALESCE(a.corrected_status, a.status) = 'Late' THEN 1 ELSE 0 END) AS late,
                SUM(CASE WHEN COALESCE(a.corrected_status, a.status) = 'Absent' THEN 1 ELSE 0 END) AS absent,
                SUM(a.left_early) AS left_early
            FROM attendance a
            JOIN class_sessions cs ON cs.id = a.session_id
            JOIN students s ON s.id = a.student_id
            WHERE date(cs.start_time) = date(?)
            GROUP BY s.id
            ORDER BY s.roll_number
            """,
            (day,),
        ).fetchall()

        parent_count = 0
        for row in per_student:
            if not row["guardian_contact"]:
                continue
            exists = conn.execute(
                """
                SELECT id FROM notifications
                WHERE event_type = 'DAILY_SUMMARY' AND audience = 'parent'
                  AND student_id = ? AND created_at LIKE ?
                LIMIT 1
                """,
                (row["id"], f"{day}%"),
            ).fetchone()
            if exists is not None and not force:
                continue
            message = (
                f"Daily summary for {row['name']} on {day}: attended "
                f"{row['attended'] or 0}/{row['sessions'] or 0} session(s), "
                f"late {row['late'] or 0}, absent {row['absent'] or 0}, "
                f"left early {row['left_early'] or 0}."
            )
            contact = row["guardian_contact"].strip()
            _push(
                conn,
                None,
                "DAILY_SUMMARY",
                message,
                audience="parent",
                student_id=row["id"],
                channel="email" if "@" in contact else "sms",
                recipient=contact,
            )
            parent_count += 1

    return {
        "day": day,
        "sessions": sessions,
        "total": total,
        "present": present,
        "late": late,
        "absent": absent,
        "left_early": left_early,
        "attendance_pct": pct,
        "parent_messages": parent_count,
    }


# ---------------------------------------------------------------------------
# Break management
# ---------------------------------------------------------------------------
def start_break(session_id: int, reason: str = ""):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db_connection() as conn:
        open_break = conn.execute(
            """
            SELECT id FROM session_breaks
            WHERE session_id = ? AND ended_at IS NULL
            ORDER BY id DESC LIMIT 1
            """,
            (session_id,),
        ).fetchone()
        if open_break is not None:
            return None
        cursor = conn.execute(
            "INSERT INTO session_breaks (session_id, started_at, reason) VALUES (?, ?, ?)",
            (session_id, now, (reason or "").strip()),
        )
        _push(conn, session_id, "BREAK", f"Break started at {now}")
        return {"id": cursor.lastrowid, "started_at": now}


def end_break(session_id: int):
    now_dt = datetime.now()
    now = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    with db_connection() as conn:
        row = conn.execute(
            """
            SELECT id, started_at FROM session_breaks
            WHERE session_id = ? AND ended_at IS NULL
            ORDER BY id DESC LIMIT 1
            """,
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        conn.execute(
            "UPDATE session_breaks SET ended_at = ? WHERE id = ?", (now, row["id"])
        )
        seconds = int(
            (
                now_dt - datetime.strptime(row["started_at"], "%Y-%m-%d %H:%M:%S")
            ).total_seconds()
        )
        _push(conn, session_id, "BREAK", f"Break ended at {now} ({seconds} sec)")
        return {"started_at": row["started_at"], "ended_at": now, "seconds": max(seconds, 0)}


def get_open_break(session_id: int):
    with db_connection() as conn:
        return conn.execute(
            """
            SELECT * FROM session_breaks
            WHERE session_id = ? AND ended_at IS NULL
            ORDER BY id DESC LIMIT 1
            """,
            (session_id,),
        ).fetchone()


def list_breaks(session_id: int):
    with db_connection() as conn:
        return conn.execute(
            "SELECT * FROM session_breaks WHERE session_id = ? ORDER BY id",
            (session_id,),
        ).fetchall()


# ---------------------------------------------------------------------------
# Unknown face alerts (throttled so the dashboard is not spammed)
# ---------------------------------------------------------------------------
def log_unknown_face(session_id, confidence: float, throttle_seconds: int = 30) -> bool:
    now_dt = datetime.now()
    now = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    with db_connection() as conn:
        last = conn.execute(
            """
            SELECT seen_at FROM unknown_faces
            WHERE session_id IS ?
            ORDER BY id DESC LIMIT 1
            """,
            (session_id,),
        ).fetchone()
        if last is not None:
            try:
                age = (
                    now_dt - datetime.strptime(last["seen_at"], "%Y-%m-%d %H:%M:%S")
                ).total_seconds()
                if age < throttle_seconds:
                    return False
            except ValueError:
                pass
        conn.execute(
            "INSERT INTO unknown_faces (session_id, seen_at, confidence) VALUES (?, ?, ?)",
            (session_id, now, float(confidence)),
        )
        _push(
            conn,
            session_id,
            "UNKNOWN_FACE",
            f"Unknown face detected (confidence {float(confidence):.1f})",
        )
        return True


def list_unknown_faces(session_id=None, limit: int = 50):
    with db_connection() as conn:
        if session_id is None:
            return conn.execute(
                "SELECT * FROM unknown_faces ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        return conn.execute(
            "SELECT * FROM unknown_faces WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, int(limit)),
        ).fetchall()


# ---------------------------------------------------------------------------
# Occupancy and analytics
# ---------------------------------------------------------------------------
def get_occupancy(session_id: int, window_minutes: int = 2) -> dict:
    """How many students are in the room right now (seen recently)."""
    cutoff = (
        datetime.now() - timedelta(minutes=int(window_minutes))
    ).strftime("%Y-%m-%d %H:%M:%S")
    rows = [dict(r) for r in list_session_attendance(session_id)]
    in_room = [
        r
        for r in rows
        if r["last_seen"] and r["last_seen"] >= cutoff and not r["left_early"]
    ]
    total = len(rows)
    return {
        "in_room": len(in_room),
        "total": total,
        "percent": round((len(in_room) / total) * 100, 1) if total else 0.0,
        "window_minutes": int(window_minutes),
    }


def get_session_summaries(start_date: str | None = None, end_date: str | None = None):
    """One summary row per class session (used by daily/monthly/subject reports)."""
    clauses = []
    params = []
    if start_date:
        clauses.append("date(cs.start_time) >= date(?)")
        params.append(start_date)
    if end_date:
        clauses.append("date(cs.start_time) <= date(?)")
        params.append(end_date)

    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    query = f"""
        SELECT
            cs.id AS session_id,
            cs.subject,
            cs.class_name,
            cs.start_time,
            cs.end_time,
            cs.status,
            COUNT(a.id) AS total,
            SUM(CASE WHEN COALESCE(a.corrected_status, a.status) = 'Present' THEN 1 ELSE 0 END) AS present,
            SUM(CASE WHEN COALESCE(a.corrected_status, a.status) = 'Late' THEN 1 ELSE 0 END) AS late,
            SUM(CASE WHEN COALESCE(a.corrected_status, a.status) = 'Absent' THEN 1 ELSE 0 END) AS absent,
            SUM(a.left_early) AS left_early,
            SUM(a.permitted_exit) AS permitted_exits
        FROM class_sessions cs
        LEFT JOIN attendance a ON a.session_id = cs.id
        {where}
        GROUP BY cs.id
        ORDER BY cs.start_time DESC
    """
    with db_connection() as conn:
        rows = conn.execute(query, params).fetchall()

    summaries = []
    for row in rows:
        item = dict(row)
        for key in ("present", "late", "absent", "left_early", "permitted_exits"):
            item[key] = item[key] or 0
        total = item["total"] or 0
        item["attendance_pct"] = (
            round(((item["present"] + item["late"]) / total) * 100, 1) if total else 0.0
        )
        summaries.append(item)
    return summaries


def get_student_attendance_history(
    student_id: int,
    start_date: str | None = None,
    end_date: str | None = None,
):
    """Per-session attendance history for one student (attendance history)."""
    clauses = ["a.student_id = ?"]
    params: list = [student_id]
    if start_date:
        clauses.append("date(cs.start_time) >= date(?)")
        params.append(start_date)
    if end_date:
        clauses.append("date(cs.start_time) <= date(?)")
        params.append(end_date)
    where = " WHERE " + " AND ".join(clauses)

    query = f"""
        SELECT
            cs.id AS session_id,
            cs.start_time,
            cs.end_time,
            cs.subject,
            cs.class_name,
            COALESCE(a.corrected_status, a.status) AS status,
            a.status AS original_status,
            a.first_seen,
            a.last_seen,
            a.exit_time,
            a.left_early,
            a.left_early_at,
            a.total_away_seconds,
            a.permitted_exit,
            a.manual_override,
            a.notes
        FROM attendance a
        JOIN class_sessions cs ON cs.id = a.session_id
        {where}
        ORDER BY cs.start_time DESC, cs.id DESC
    """
    with db_connection() as conn:
        rows = [dict(r) for r in conn.execute(query, params).fetchall()]

    for row in rows:
        if row.get("left_early"):
            row["status"] = "Left Early"
        row["left_early"] = bool(row.get("left_early"))
        row["permitted_exit"] = bool(row.get("permitted_exit"))
        row["manual_override"] = bool(row.get("manual_override"))
    return rows


def get_student_summary(student_id: int):
    """Attendance totals and subject breakdown for one student."""
    history = get_student_attendance_history(student_id)
    total = len(history)
    present = sum(1 for r in history if r["status"] == "Present")
    late = sum(1 for r in history if r["status"] == "Late")
    absent = sum(1 for r in history if r["status"] == "Absent")
    early = sum(1 for r in history if r["left_early"])

    subjects = {}
    for row in history:
        key = (row["subject"], row["class_name"])
        item = subjects.setdefault(
            key,
            {
                "subject": row["subject"],
                "class_name": row["class_name"],
                "sessions": 0,
                "present": 0,
                "late": 0,
                "absent": 0,
            },
        )
        item["sessions"] += 1
        if row["status"] in ("Present", "Late"):
            item["present" if row["status"] == "Present" else "late"] += 1
        else:
            item["absent"] += 1

    subject_rows = []
    for item in subjects.values():
        attended = item["present"] + item["late"]
        item["attendance_pct"] = (
            round((attended / item["sessions"]) * 100, 1) if item["sessions"] else 0.0
        )
        subject_rows.append(item)
    subject_rows.sort(key=lambda r: (r["subject"], r["class_name"]))

    attended = present + late
    return {
        "total": total,
        "present": present,
        "late": late,
        "absent": absent,
        "left_early": early,
        "attendance_pct": round((attended / total) * 100, 1) if total else 0.0,
        "subjects": subject_rows,
    }


def get_subject_summaries(start_date: str | None = None, end_date: str | None = None):
    grouped = {}
    for session in get_session_summaries(start_date, end_date):
        key = (session["subject"], session["class_name"])
        item = grouped.setdefault(
            key,
            {
                "subject": session["subject"],
                "class_name": session["class_name"],
                "sessions": 0,
                "students_total": 0,
                "present": 0,
                "late": 0,
                "absent": 0,
                "left_early": 0,
            },
        )
        item["sessions"] += 1
        item["students_total"] += session["total"]
        item["present"] += session["present"]
        item["late"] += session["late"]
        item["absent"] += session["absent"]
        item["left_early"] += session["left_early"]

    result = []
    for item in grouped.values():
        total = item["students_total"]
        item["attendance_pct"] = (
            round(((item["present"] + item["late"]) / total) * 100, 1) if total else 0.0
        )
        result.append(item)
    return sorted(result, key=lambda x: (x["subject"], x["class_name"]))


def get_period_summaries(period: str = "daily", start_date=None, end_date=None):
    """Group sessions by day or month for daily/monthly reports."""
    grouped = {}
    for session in get_session_summaries(start_date, end_date):
        key = session["start_time"][:10] if period == "daily" else session["start_time"][:7]
        item = grouped.setdefault(
            key,
            {
                "period": key,
                "sessions": 0,
                "students_total": 0,
                "present": 0,
                "late": 0,
                "absent": 0,
                "left_early": 0,
            },
        )
        item["sessions"] += 1
        item["students_total"] += session["total"]
        item["present"] += session["present"]
        item["late"] += session["late"]
        item["absent"] += session["absent"]
        item["left_early"] += session["left_early"]

    result = []
    for item in grouped.values():
        total = item["students_total"]
        item["attendance_pct"] = (
            round(((item["present"] + item["late"]) / total) * 100, 1) if total else 0.0
        )
        result.append(item)
    return sorted(result, key=lambda x: x["period"])


def list_session_events(session_id: int, limit: int = 200):
    with db_connection() as conn:
        return conn.execute(
            """
            SELECT e.event_time, e.event_type, e.message, s.name, s.roll_number
            FROM attendance_events e
            JOIN attendance a ON a.id = e.attendance_id
            JOIN students s ON s.id = a.student_id
            WHERE a.session_id = ?
            ORDER BY e.id DESC
            LIMIT ?
            """,
            (session_id, int(limit)),
        ).fetchall()

