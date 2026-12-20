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


def update_confirmation_state(
    confirmation_state: dict,
    results: Sequence[Mapping[str, object]],
    *,
    required_consecutive: int = 2,
) -> set[str]:
    """Track consecutive confident scans per student.

    Returns the set of roll_numbers that have been confidently seen in
    ``required_consecutive`` consecutive scans. State is mutated in place so
    callers can keep it in ``st.session_state``.
    """
    required_consecutive = max(1, int(required_consecutive))
    confident_rolls = {
        str(r["roll_number"])
        for r in results
        if r.get("known") and r.get("roll_number")
    }
    counts: dict[str, int] = dict(confirmation_state.get("counts", {}))
    # Only keep counts for currently-confident identities; a changed/unclear
    # match resets the streak (prevents flicker from being recorded).
    counts = {roll: counts.get(roll, 0) + 1 for roll in confident_rolls}
    confirmation_state["counts"] = counts
    confirmation_state["required"] = required_consecutive
    return {roll for roll, n in counts.items() if n >= required_consecutive}


def apply_results(
    active: Mapping[str, object],
    results: Sequence[Mapping[str, object]],
    now: datetime | None = None,
    username: str = "",
    *,
    mark_seen_fn: Callable | None = None,
    log_results_fn: Callable | None = None,
    log_unknown_fn: Callable | None = None,
    confirmation_state: dict | None = None,
    required_consecutive: int = 2,
    block_multi_face: bool = False,
) -> dict:
    """Mark known students and log one recognition frame.

    Safety rules:
    - No face detected => nothing marked.
    - Multiple faces (when ``block_multi_face`` is True) => nothing marked,
      because the system must not guess which student to mark.
    - A confident identity must appear in ``required_consecutive`` consecutive
      scans before it is marked (when ``confirmation_state`` is provided).
    - Unknown faces are logged only when a face was actually detected but did
      not confidently match an enrolled student. No unknown photo/descriptor
      is saved.

    Returns ``{"total", "known", "unknown", "new", "seen", "blocked_reason"}``.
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
    blocked_reason = ""

    # Never guess when there is no face or when multiple faces are present.
    if summary["total"] == 0:
        blocked_reason = "No face detected. No attendance was recorded."
        return {**summary, "new": new, "seen": seen, "blocked_reason": blocked_reason}
    if block_multi_face and summary["total"] > 1:
        blocked_reason = (
            "Multiple faces detected. Show one face at a time so the system "
            "does not mark the wrong student."
        )
        return {**summary, "new": new, "seen": seen, "blocked_reason": blocked_reason}

    confirmed = None
    if confirmation_state is not None:
        confirmed = update_confirmation_state(
            confirmation_state, results, required_consecutive=required_consecutive
        )

    for result in known_results(results):
        roll = str(result["roll_number"])
        if confirmed is not None and roll not in confirmed:
            # Seen confidently, but not yet stable across consecutive scans.
            continue
        info = mark_seen_fn(
            active["id"],
            roll,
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

    if confirmation_state is not None and summary["known"] > 0 and not new and not seen:
        blocked_reason = "Confident match seen, waiting for another consecutive scan before marking."

    return {**summary, "new": new, "seen": seen, "blocked_reason": blocked_reason}
