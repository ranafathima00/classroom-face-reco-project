"""SQLite database layer.

This file is the ONLY place that talks to the database. Later modules
(recognition, attendance, reports) will call these functions instead of
writing their own SQL.
"""

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from config import BASE_DIR, DB_PATH, DATA_DIR, relative_to_base


@contextmanager
def db_connection():
    """Open a connection, commit on success, roll back on error, always close."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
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
            SELECT a.id FROM attendance a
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

