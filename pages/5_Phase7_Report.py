"""Phase 7/8: attendance report, CSV export, manual correction."""

import csv
import io

import streamlit as st

from auth import require_login
from database import (
    apply_manual_correction,
    finalize_session,
    get_overall_summary,
    get_session_report,
    list_breaks,
    list_session_events,
    list_sessions,
)
from reports_pdf import session_pdf, summary_pdf


def to_csv(rows) -> bytes:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


require_login()

st.title("Phase 7 - Attendance Report")
st.caption("View entry/exit/return/away details, export CSV/PDF, and apply manual corrections.")

# ---------------------------------------------------------------------------
# Overall attendance across every class session
# ---------------------------------------------------------------------------
overall = get_overall_summary()
if overall:
    st.subheader("Overall attendance (all sessions)")
    st.dataframe(overall, hide_index=True, width="stretch")
    st.download_button(
        "Download overall summary CSV",
        data=to_csv(overall),
        file_name="attendance_overall_summary.csv",
        mime="text/csv",
    )
    st.download_button(
        "Download overall summary PDF",
        data=summary_pdf("Overall Attendance Summary", overall),
        file_name="attendance_overall_summary.pdf",
        mime="application/pdf",
    )
    st.divider()

# ---------------------------------------------------------------------------
# One session
# ---------------------------------------------------------------------------
sessions = [dict(r) for r in list_sessions()]
if not sessions:
    st.warning("No class sessions found yet. Start one in Phase4 Attendance.")
    st.stop()

options = {
    f"#{s['id']} - {s['subject']} / {s['class_name']} ({s['start_time']}) [{s['status']}]": s["id"]
    for s in sessions
}
label = st.selectbox("Select session", list(options.keys()))
session_id = options[label]

report = get_session_report(session_id)
if not report:
    st.warning("No attendance rows for this session.")
    st.stop()

if st.button("Finalize session now (mark missing students as Left Early)"):
    flagged = finalize_session(session_id)
    if flagged:
        names = ", ".join(f"{f['name']} ({f['roll_number']})" for f in flagged)
        st.success(f"{len(flagged)} student(s) marked Left Early: {names}")
    else:
        st.info("No missing students to mark.")
    st.rerun()

search = st.text_input("Search by name or roll number", "")
view = report
if search.strip():
    q = search.strip().lower()
    view = [r for r in report if q in r["name"].lower() or q in r["roll_number"].lower()]

if not view:
    st.warning("No students match your search.")
else:
    st.dataframe(view, hide_index=True, width="stretch")

    total = len(view)
    present = sum(1 for r in view if r["base_status"] == "Present")
    late = sum(1 for r in view if r["base_status"] == "Late")
    absent = sum(1 for r in view if r["base_status"] == "Absent")
    early = sum(1 for r in view if r["left_early"])
    pct = round(((present + late) / total) * 100, 1) if total else 0.0
    s1, s2, s3, s4, s5 = st.columns(5)
    s1.metric("Present", present)
    s2.metric("Late", late)
    s3.metric("Absent", absent)
    s4.metric("Left Early", early)
    s5.metric("Attendance %", f"{pct}%")

    st.download_button(
        "Download CSV report",
        data=to_csv(view),
        file_name=f"attendance_session_{session_id}.csv",
        mime="text/csv",
    )
    selected_session = next(s for s in sessions if s["id"] == session_id)
    st.download_button(
        "Download PDF report",
        data=session_pdf(selected_session, view),
        file_name=f"attendance_session_{session_id}.pdf",
        mime="application/pdf",
    )

    # All sessions in one file.
    all_rows = []
    for s in sessions:
        for row in get_session_report(s["id"]):
            all_rows.append(
                {
                    "session_id": s["id"],
                    "subject": s["subject"],
                    "class_name": s["class_name"],
                    **row,
                }
            )
    if all_rows:
        st.download_button(
            "Download CSV (all sessions)",
            data=to_csv(all_rows),
            file_name="attendance_all_sessions.csv",
            mime="text/csv",
        )

# ---------------------------------------------------------------------------
# Breaks and recent events for the selected session
# ---------------------------------------------------------------------------
st.subheader("Breaks")
breaks = [dict(r) for r in list_breaks(session_id)]
if breaks:
    for b in breaks:
        if b["ended_at"]:
            st.write(f"{b['started_at']} to {b['ended_at']} - {(b['reason'] or 'break')}")
        else:
            st.write(f"{b['started_at']} to now - {(b['reason'] or 'break')} (ongoing)")
else:
    st.caption("No breaks recorded for this session.")

st.subheader("Recent events")
events = [dict(r) for r in list_session_events(session_id, limit=100)]
if events:
    st.dataframe(events, hide_index=True, width="stretch")
else:
    st.caption("No events recorded for this session.")

# ---------------------------------------------------------------------------
# Manual correction (full class list, not the filtered view)
# ---------------------------------------------------------------------------
st.subheader("Manual correction")
rolls = [r["roll_number"] for r in report]
roll = st.selectbox("Student roll number", rolls)
new_status = st.selectbox("Corrected status", ["Present", "Late", "Absent"])
note = st.text_input("Note (optional)", placeholder="Reason for correction")
if st.button("Apply correction"):
    try:
        apply_manual_correction(session_id, roll, new_status, note)
        st.success(f"Correction saved for {roll}: {new_status}")
        st.rerun()
    except Exception as exc:
        st.error(str(exc))
