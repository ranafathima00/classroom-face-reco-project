"""Tests for the fully automatic attendance helpers.

Run:
    ./.venv/Scripts/python.exe -m pytest -q
"""

from datetime import datetime, timedelta

from auto_attendance import apply_results, auto_end_due, default_session, scan_summary

BASE = datetime(2026, 12, 9, 9, 0, 0)


def test_default_session_rounds_and_builds_end_time():
    settings = default_session(
        now=BASE.replace(second=42, microsecond=900),
        subject="  ",
        class_name=" CSE-B ",
        duration_minutes=90,
        late_limit_minutes=15,
    )
    assert settings["subject"] == "Lecture"
    assert settings["class_name"] == "CSE-B"
    assert settings["start_time"] == "2026-12-09 09:00:00"
    assert settings["end_time"] == "2026-12-09 10:30:00"
    assert settings["late_limit_minutes"] == 15


def test_auto_end_due_handles_missing_and_invalid_times():
    active = {"end_time": "2026-12-09 09:30:00"}
    assert auto_end_due(active, now=BASE + timedelta(minutes=29, seconds=59)) is False
    assert auto_end_due(active, now=BASE + timedelta(minutes=30)) is True
    assert auto_end_due({"end_time": "not a time"}, now=BASE) is False
    assert auto_end_due({}, now=BASE) is False
    assert auto_end_due(None) is False


def test_scan_summary_splits_known_and_unknown():
    results = [
        {"known": True, "roll_number": "T001", "confidence": 80},
        {"known": True, "roll_number": "T002", "confidence": 72},
        {"known": False, "roll_number": None, "confidence": 20},
    ]
    summary = scan_summary(results)
    assert summary == {
        "total": 3,
        "known": 2,
        "unknown": 1,
        "rolls": ["T001", "T002"],
    }


def test_apply_results_marks_first_time_and_logs_unknown():
    marked = []
    logged = []
    unknown = []

    def fake_mark(session_id, roll, stamp, late_limit, start_time):
        marked.append((session_id, roll, stamp, late_limit, start_time))
        return {
            "first_time": True,
            "name": "Ada",
            "roll_number": roll,
            "status": "Present",
        }

    result = apply_results(
        {
            "id": 7,
            "late_limit_minutes": 10,
            "start_time": "2026-12-09 09:00:00",
        },
        [
            {"known": True, "roll_number": "T001", "confidence": 88},
            {"known": False, "roll_number": None, "confidence": 31},
        ],
        now=BASE,
        username="teacher",
        mark_seen_fn=fake_mark,
        log_results_fn=lambda sid, results, username="": logged.append(
            (sid, len(results), username)
        ),
        log_unknown_fn=lambda sid, confidence: unknown.append((sid, confidence)),
    )

    assert marked == [(7, "T001", "2026-12-09 09:00:00", 10, "2026-12-09 09:00:00")]
    assert result["new"] == ["Ada (T001): Present at 2026-12-09 09:00:00"]
    assert result["known"] == 1
    assert result["unknown"] == 1
    assert logged == [(7, 2, "teacher")]
    assert unknown == [(7, 31.0)]


def test_apply_results_keeps_already_marked_students_quiet():
    def fake_mark(session_id, roll, stamp, late_limit, start_time):
        return {
            "first_time": False,
            "name": "Ada",
            "roll_number": roll,
            "status": "Present",
        }

    result = apply_results(
        {"id": 7, "late_limit_minutes": 10, "start_time": "2026-12-09 09:00:00"},
        [{"known": True, "roll_number": "T001", "confidence": 88}],
        now=BASE,
        mark_seen_fn=fake_mark,
        log_results_fn=lambda sid, results, username="": None,
        log_unknown_fn=lambda sid, confidence: None,
    )
    assert result["new"] == []
    assert result["known"] == 1
