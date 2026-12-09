"""Timing and marking helpers for fully automatic attendance.

The attendance page runs a Streamlit fragment that wakes up every couple of
seconds, grabs one frame, recognises the faces and applies the normal
Present/Late rules. The pure functions here keep the timing logic testable
without opening a camera or touching the database.

Nothing in this module stores images. Face results are handled in memory and
only the usual database helpers are called through :func:`apply_results`.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable, Iterable, Mapping, Sequence

TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def parse_time(value: object) -> datetime | None:
    """Parse a ``YYYY-MM-DD HH:MM:SS`` string, returning ``None`` if invalid."""
    if isinstance(value, datetime):
        return value
    try:
        return datetime.strptime(str(value), TIME_FORMAT)
    except (TypeError, ValueError):
        return None


def default_session(
    now: datetime | None = None,
    subject: str = "Lecture",
    class_name: str = "CSE-A",
    duration_minutes: int = 60,
    late_limit_minutes: int = 10,
    missing_alert_minutes: int = 3,
) -> dict:
    """Return the settings for a quick automatic session.

    The start time is rounded down to the minute so the late window and the
    self-ending time line up with the clock the teacher sees.
    """
    start = (now or datetime.now()).replace(second=0, microsecond=0)
    end = start + timedelta(minutes=max(int(duration_minutes), 1))
    return {
        "subject": subject.strip() or "Lecture",
        "class_name": class_name.strip() or "CSE-A",
        "start_time": start.strftime(TIME_FORMAT),
        "end_time": end.strftime(TIME_FORMAT),
        "late_limit_minutes": max(int(late_limit_minutes), 0),
        "missing_alert_minutes": max(int(missing_alert_minutes), 1),
    }


def auto_end_due(
    active: Mapping[str, object] | None,
    now: datetime | None = None,
    grace_seconds: int = 0,
) -> bool:
    """Return ``True`` when the session's end time has passed.

    ``grace_seconds`` lets a scan that started just before the bell finish one
    more frame. An unreadable end time never ends a session automatically.
    """
    if not active:
        return False
    end = parse_time(active.get("end_time"))
    if end is None:
        return False
    return (now or datetime.now()) >= end + timedelta(seconds=max(grace_seconds, 0))


def known_results(results: Iterable[Mapping[str, object]]) -> list[Mapping[str, object]]:
    """Return only results the recogniser accepted as a registered student."""
    return [r for r in results if r.get("known") and r.get("roll_number")]


def unknown_results(results: Iterable[Mapping[str, object]]) -> list[Mapping[str, object]]:
    """Return results the recogniser rejected (unknown faces)."""
    return [r for r in results if not r.get("known")]


def scan_summary(results: Sequence[Mapping[str, object]]) -> dict:
    """Describe one recognition frame for the live status panel."""
    known = known_results(results)
    unknown = unknown_results(results)
    return {
        "total": len(results),
        "known": len(known),
        "unknown": len(unknown),
        "rolls": [str(r["roll_number"]) for r in known],
    }


def apply_results(
    active: Mapping[str, object],
    results: Sequence[Mapping[str, object]],
    now: datetime | None = None,
    username: str = "",
    *,
    mark_seen_fn: Callable | None = None,
    log_results_fn: Callable | None = None,
    log_unknown_fn: Callable | None = None,
) -> dict:
    """Mark known students and log one recognition frame.

    Returns ``{"total", "known", "unknown", "new", "seen"}`` where ``new`` is
    the list of human-readable messages for students marked for the first time
    in this session. Database helpers are imported lazily so tests can inject
    fakes and run without a real database.
    """
    if mark_seen_fn is None:
        from database import mark_seen as mark_seen_fn
    if log_results_fn is None:
        from database import log_recognition_results as log_results_fn
    if log_unknown_fn is None:
        from database import log_unknown_face as log_unknown_fn

    summary = scan_summary(results)
    if log_results_fn is not None:
        log_results_fn(active["id"], list(results), username=username)

    unknown = unknown_results(results)
    if unknown and log_unknown_fn is not None:
        worst = max(float(r.get("confidence", 0)) for r in unknown)
        log_unknown_fn(active["id"], worst)

    stamp = (now or datetime.now()).strftime(TIME_FORMAT)
    seen: list[dict] = []
    new: list[str] = []
    for result in known_results(results):
        info = mark_seen_fn(
            active["id"],
            str(result["roll_number"]),
            stamp,
            int(active.get("late_limit_minutes", 0)),
            str(active.get("start_time", "")),
        )
        if not info:
            continue
        seen.append(info)
        if info.get("first_time"):
            new.append(
                f"{info.get('name', result['roll_number'])} "
                f"({info.get('roll_number', result['roll_number'])}): "
                f"{info.get('status', 'Present')} at {stamp}"
            )

    return {**summary, "new": new, "seen": seen}
