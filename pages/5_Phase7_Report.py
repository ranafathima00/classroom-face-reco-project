"""Phase 7/8: attendance report, CSV export, manual correction."""

import csv
import io

import streamlit as st

from auth import require_login
from database import (
    apply_manual_correction,
    finalize_session,
    get_lecture_notes,
    get_overall_summary,
    get_session_report,
    get_student_attendance_history,
    list_breaks,
    list_session_events,
    list_sessions,
    list_students,
    set_lecture_notes,
)
from lecture_summary import generate_lecture_summary
from reports_excel import session_xlsx, table_xlsx
from reports_pdf import session_pdf, summary_pdf


def to_csv(rows) -> bytes:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


require_login(roles=["admin", "teacher"])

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
    st.download_button(
        "Download overall summary Excel",
        data=table_xlsx("Overall Attendance", overall),
        file_name="attendance_overall_summary.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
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

f1, f2 = st.columns(2)
search = f1.text_input("Search by name, roll number or student ID", "")
status_filter = f2.selectbox(
    "Status filter",
    ["All", "Present", "Late", "Absent", "Left Early"],
)

view = report
if search.strip():
    q = search.strip().lower()
    view = [
        r
        for r in report
        if q in r["name"].lower()
        or q in r["roll_number"].lower()
        or q in str(r.get("student_code") or "").lower()
    ]
if status_filter != "All":
    if status_filter == "Left Early":
        view = [r for r in view if r["left_early"]]
    else:
        view = [r for r in view if r["base_status"] == status_filter]

if not view:
    st.warning("No students match your search or status filter.")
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
    st.download_button(
        "Download Excel report",
        data=session_xlsx(selected_session, view),
        file_name=f"attendance_session_{session_id}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    present_list = [r for r in report if r["base_status"] in ("Present", "Late")]
    absent_list = [r for r in report if r["base_status"] == "Absent"]
    st.subheader("Present and absent lists")
    present_tab, absent_tab = st.tabs(
        [f"Present ({len(present_list)})", f"Absent ({len(absent_list)})"]
    )
    with present_tab:
        if present_list:
            st.dataframe(present_list, hide_index=True, width="stretch")
            st.download_button(
                "Download present list Excel",
                data=table_xlsx("Present Students", present_list),
                file_name=f"attendance_present_{session_id}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        else:
            st.caption("No present students for this session.")
    with absent_tab:
        if absent_list:
            st.dataframe(absent_list, hide_index=True, width="stretch")
            st.download_button(
                "Download absent list Excel",
                data=table_xlsx("Absent Students", absent_list),
                file_name=f"attendance_absent_{session_id}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        else:
            st.caption("No absent students for this session.")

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
        st.download_button(
            "Download Excel (all sessions)",
            data=table_xlsx("All Sessions", all_rows),
            file_name="attendance_all_sessions.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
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
# Automatic lecture summary (educational AI component)
# ---------------------------------------------------------------------------
st.divider()
st.subheader("Automatic lecture summary (AI)")
st.caption(
    "Generated from attendance, punctuality, movement and classroom CO2 data, "
    "plus your notes. It is produced locally, so it works offline."
)
notes_value = st.text_area(
    "Teacher notes for this lecture",
    value=get_lecture_notes(session_id),
    height=100,
    placeholder="Example: Covered normalisation and solved past-paper questions.",
    key=f"lecture_notes_{session_id}",
)
n1, n2 = st.columns([1, 2])
if n1.button("Save notes", key=f"save_notes_{session_id}"):
    set_lecture_notes(session_id, notes_value)
    st.success("Notes saved. The summary below uses them.")
n2.caption("The summary refreshes automatically from the latest attendance.")

try:
    summary = generate_lecture_summary(session_id, notes=notes_value)
except Exception as exc:
    st.warning(f"Could not generate the summary: {exc}")
    summary = None

if summary:
    st.markdown(f"#### {summary['title']}")
    st.write(summary["summary"])
    with st.expander("Highlights and recommendations"):
        for item in summary["highlights"]:
            st.write(f"- {item}")
        st.write("**Recommendations**")
        for item in summary["recommendations"]:
            st.write(f"- {item}")
    st.download_button(
        "Download lecture summary (Markdown)",
        data=summary["markdown"],
        file_name=f"lecture_summary_{session_id}.md",
        mime="text/markdown",
    )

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

# ---------------------------------------------------------------------------
# Per-student attendance history
# ---------------------------------------------------------------------------
st.subheader("Student attendance history")
students = [dict(r) for r in list_students()]
if not students:
    st.caption("No students registered.")
else:
    student_labels = {
        f"{(r['student_code'] or r['roll_number'])} - {r['name']} ({r['class_name']})": r["id"]
        for r in students
    }
    student_choice = st.selectbox("Student", list(student_labels.keys()), key="history_student")
    history = get_student_attendance_history(student_labels[student_choice])
    if not history:
        st.caption("No attendance history for this student yet.")
    else:
        st.dataframe(history, hide_index=True, width="stretch")
        total_h = len(history)
        present_h = sum(1 for r in history if r["status"] in ("Present", "Late"))
        absent_h = sum(1 for r in history if r["status"] == "Absent")
        early_h = sum(1 for r in history if r["left_early"])
        pct_h = round((present_h / total_h) * 100, 1) if total_h else 0.0
        h1, h2, h3, h4 = st.columns(4)
        h1.metric("Sessions", total_h)
        h2.metric("Present/Late", present_h)
        h3.metric("Absent", absent_h)
        h4.metric("Attendance %", f"{pct_h}%")
        c1, c2, c3 = st.columns(3)
        c1.download_button(
            "Download history CSV",
            data=to_csv(history),
            file_name=f"attendance_history_{student_labels[student_choice]}.csv",
            mime="text/csv",
        )
        c2.download_button(
            "Download history Excel",
            data=table_xlsx("Attendance History", history),
            file_name=f"attendance_history_{student_labels[student_choice]}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        c3.download_button(
            "Download history PDF",
            data=summary_pdf("Student Attendance History", history),
            file_name=f"attendance_history_{student_labels[student_choice]}.pdf",
            mime="application/pdf",
        )
