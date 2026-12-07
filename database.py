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

from config import BASE_DIR, DB_BACKEND, DB_PATH, DATA_DIR, relative_to_base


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
                class_name  TEXT NOT NULL,
                created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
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
                              CHECK(role IN ('admin','teacher')),
                created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );

            -- Instant notifications shown on the teacher dashboard
            CREATE TABLE IF NOT EXISTS notifications (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER,
                event_type TEXT NOT NULL,
                message    TEXT NOT NULL,
                is_read    INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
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


# ---------------------------------------------------------------------------
# Phase 1 functions: students and their registration photos
# ---------------------------------------------------------------------------
def get_student_by_roll(roll_number: str):
    """Return one student row, or None if the roll number is not registered."""
    with db_connection() as conn:
        return conn.execute(
            "SELECT * FROM students WHERE roll_number = ?", (roll_number,)
        ).fetchone()


def save_registration(
    name: str,
    roll_number: str,
    class_name: str,
    image_paths: list[Path],
) -> int:
    """Save the student and all face image paths in ONE transaction.

    If anything fails (for example duplicate roll number), nothing is saved.
    """
    relative_paths = [relative_to_base(path) for path in image_paths]

    with db_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO students (name, roll_number, class_name)
            VALUES (?, ?, ?)
            """,
            (name.strip(), roll_number.strip(), class_name.strip()),
        )
        student_id = cursor.lastrowid

        conn.executemany(
            """
            INSERT INTO face_images (student_id, file_path)
            VALUES (?, ?)
            """,
            [(student_id, path) for path in relative_paths],
        )
        return student_id


def list_students():
    """Small helper used in testing and later in the teacher dashboard."""
    with db_connection() as conn:
        return conn.execute(
            """
            SELECT s.id, s.name, s.roll_number, s.class_name,
                   COUNT(f.id) AS photo_count,
                   s.created_at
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
            SELECT a.id, a.first_seen, a.left_early, s.name, s.roll_number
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
            SELECT a.id, s.name, s.roll_number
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
            SELECT a.id, a.status, a.first_seen, s.name, s.roll_number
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
                "UPDATE attendance SET total_away_seconds = total_away_seconds + ?, last_seen = ?, left_early = 0, left_early_at = NULL WHERE id = ?",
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
            SELECT a.id, s.name FROM attendance a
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
        _push(
            conn,
            session_id,
            "EXIT_ALERT",
            f"{row['name']} ({roll_number}) missing since {missing_since}",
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
                s.class_name,
                a.status,
                a.first_seen,
                a.last_seen,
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
                "class_name": r["class_name"],
                "status": "Left Early" if r["left_early"] else (r["corrected_status"] or r["status"]),
                "base_status": r["corrected_status"] or r["status"],
                "left_early": bool(r["left_early"]),
                "left_early_at": r["left_early_at"],
                "original_status": r["status"],
                "first_seen": r["first_seen"],
                "last_seen": r["last_seen"],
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
    return {"id": row["id"], "username": row["username"], "role": row["role"]}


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
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (_hash_password(new_password.strip()), row["id"]),
        )
        return "updated"


def create_user(username: str, password: str, role: str = "teacher") -> int:
    username = (username or "").strip()
    if not username or len(password or "") < 4:
        raise ValueError("Username is required and password needs at least 4 characters.")
    if role not in ("admin", "teacher"):
        raise ValueError("Role must be 'admin' or 'teacher'.")
    with db_connection() as conn:
        try:
            cursor = conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                (username, _hash_password(password), role),
            )
        except Exception as exc:
            if isinstance(exc, sqlite3.IntegrityError) or "Duplicate" in str(exc):
                raise ValueError("That username already exists.") from exc
            raise
        return cursor.lastrowid


def list_users():
    with db_connection() as conn:
        return conn.execute(
            "SELECT id, username, role, created_at FROM users ORDER BY username"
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
# Notifications (instant alerts shown on the teacher dashboard)
# ---------------------------------------------------------------------------
def _push(conn, session_id, event_type: str, message: str) -> None:
    conn.execute(
        "INSERT INTO notifications (session_id, event_type, message) VALUES (?, ?, ?)",
        (session_id, event_type, message),
    )


def push_notification(session_id, event_type: str, message: str) -> None:
    with db_connection() as conn:
        _push(conn, session_id, event_type, message)


def list_notifications(unread_only: bool = False, limit: int = 25):
    query = "SELECT * FROM notifications"
    if unread_only:
        query += " WHERE is_read = 0"
    query += " ORDER BY id DESC LIMIT ?"
    with db_connection() as conn:
        return conn.execute(query, (int(limit),)).fetchall()


def count_unread_notifications() -> int:
    with db_connection() as conn:
        return conn.execute(
            "SELECT COUNT(*) AS c FROM notifications WHERE is_read = 0"
        ).fetchone()["c"]


def mark_notifications_read() -> None:
    with db_connection() as conn:
        conn.execute("UPDATE notifications SET is_read = 1 WHERE is_read = 0")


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

