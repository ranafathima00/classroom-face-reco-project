"""Automatic lecture summary (educational AI component).

After a class session the teacher wants a short, readable summary they can paste
into a course log. This module builds that summary from the data the system
already captured:

- attendance (present / late / absent / left early),
- first and last sightings,
- exit alerts and returns,
- classroom CO2 readings for the lesson window,
- the teacher's own notes.

It is deliberately local and deterministic (no cloud/LLM dependency), so it
works offline and gives the same explanation for the same data. The wording is
template based but the selection of what matters (low attendance, many late
arrivals, poor air quality) is rule based, which is what the demo labels as the
"educational AI" summary.
"""

from __future__ import annotations

from datetime import datetime

from database import co2_stats_between, get_lecture_notes, get_session, get_session_report


def _nice_time(value: str | None) -> str:
    if not value:
        return "-"
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").strftime("%H:%M")
    except ValueError:
        return value


def generate_lecture_summary(session_id: int, notes: str | None = None) -> dict:
    """Build a summary dict for one class session.

    Returns keys: session_id, title, summary, highlights, stats, co2, notes,
    generated_at and markdown.
    """
    session = get_session(session_id)
    if session is None:
        raise ValueError(f"Session {session_id} not found.")

    report = [dict(row) for row in get_session_report(session_id)]
    teacher_notes = get_lecture_notes(session_id) if notes is None else (notes or "")

    total = len(report)
    present = sum(1 for r in report if r["base_status"] == "Present")
    late = sum(1 for r in report if r["base_status"] == "Late")
    absent = sum(1 for r in report if r["base_status"] == "Absent")
    left_early = sum(1 for r in report if r["left_early"])
    attended = present + late
    pct = round((attended / total) * 100, 1) if total else 0.0

    late_names = [r["name"] for r in report if r["base_status"] == "Late"]
    absent_names = [r["name"] for r in report if r["base_status"] == "Absent"]
    early_names = [r["name"] for r in report if r["left_early"]]
    exit_alerts = sum(1 for r in report if (r.get("exits") or "").strip())
    returns = sum(1 for r in report if (r.get("returns") or "").strip())

    seen_times = [r["first_seen"] for r in report if r.get("first_seen")]
    last_times = [r["last_seen"] for r in report if r.get("last_seen")]
    first_arrival = _nice_time(min(seen_times)) if seen_times else "-"
    last_sighting = _nice_time(max(last_times)) if last_times else "-"

    co2 = co2_stats_between(session["start_time"], session["end_time"])
    co2_note = None
    if co2["total"]:
        if co2["max_ppm"] >= 1500:
            co2_note = (
                f"CO2 reached {co2['max_ppm']:.0f} ppm during the lesson "
                f"(average {co2['avg_ppm']:.0f} ppm), which is too high. "
                "Ventilation should be improved next time."
            )
        elif co2["max_ppm"] >= 1000:
            co2_note = (
                f"CO2 peaked at {co2['max_ppm']:.0f} ppm "
                f"(average {co2['avg_ppm']:.0f} ppm). The room needed more fresh air."
            )
        else:
            co2_note = (
                f"Air quality stayed comfortable (average CO2 "
                f"{co2['avg_ppm']:.0f} ppm, peak {co2['max_ppm']:.0f} ppm)."
            )

    title = f"{session['subject']} - {session['class_name']} lecture summary"
    sentences = []
    sentences.append(
        f"The {session['subject']} class for {session['class_name']} ran from "
        f"{_nice_time(session['start_time'])} to {_nice_time(session['end_time'])}. "
        f"{attended} of {total} students attended ({pct}%), with {present} present "
        f"and {late} late; {absent} were absent."
    )
    if total:
        sentences.append(
            f"The first student arrived at {first_arrival} and the last face was "
            f"seen at {last_sighting}."
        )
    if late_names:
        sentences.append("Late arrivals: " + ", ".join(late_names) + ".")
    if absent_names:
        sentences.append("Absent: " + ", ".join(absent_names) + ".")
    if exit_alerts or left_early:
        movement = (
            f"There were {exit_alerts} exit alert(s) and {returns} return(s)."
        )
        if early_names:
            movement += " Left early: " + ", ".join(early_names) + "."
        sentences.append(movement)
    if co2_note:
        sentences.append(co2_note)
    if teacher_notes:
        sentences.append("Teacher notes: " + teacher_notes.strip())

    recommendations = []
    if total and pct < 75:
        recommendations.append(
            "Attendance was below 75%; follow up with the absent students."
        )
    if late > max(1, total * 0.25):
        recommendations.append(
            "Many students arrived late; consider restating the start time."
        )
    if co2["total"] and co2["max_ppm"] >= 1000:
        recommendations.append(
            "Improve ventilation, especially in the second half of the lesson."
        )
    if not recommendations:
        recommendations.append(
            "Attendance and punctuality were healthy; keep the current routine."
        )

    highlights = [
        f"Attendance: {attended}/{total} ({pct}%)",
        f"Present: {present} | Late: {late} | Absent: {absent}",
        f"Exit alerts: {exit_alerts} | Returns: {returns} | Left early: {left_early}",
        f"First arrival: {first_arrival} | Last sighting: {last_sighting}",
    ]
    if co2["total"]:
        highlights.append(
            f"CO2 average: {co2['avg_ppm']:.0f} ppm | peak: {co2['max_ppm']:.0f} ppm"
        )

    stats = {
        "total": total,
        "present": present,
        "late": late,
        "absent": absent,
        "left_early": left_early,
        "attendance_pct": pct,
        "exit_alerts": exit_alerts,
        "returns": returns,
        "first_arrival": first_arrival,
        "last_sighting": last_sighting,
    }

    summary_text = " ".join(sentences)
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    markdown_lines = [f"# {title}", "", f"_Generated {generated_at}_", ""]
    markdown_lines.append(summary_text)
    markdown_lines.append("")
    markdown_lines.append("## Highlights")
    markdown_lines.extend(f"- {item}" for item in highlights)
    markdown_lines.append("")
    markdown_lines.append("## Recommendations")
    markdown_lines.extend(f"- {item}" for item in recommendations)
    if teacher_notes:
        markdown_lines.extend(["", "## Teacher notes", teacher_notes.strip()])

    return {
        "session_id": int(session_id),
        "title": title,
        "summary": summary_text,
        "highlights": highlights,
        "recommendations": recommendations,
        "stats": stats,
        "co2": co2,
        "notes": teacher_notes,
        "generated_at": generated_at,
        "markdown": "\n".join(markdown_lines),
    }
