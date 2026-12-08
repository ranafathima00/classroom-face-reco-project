"""Student dashboard: personal attendance, history and messages.

Students sign in with a linked account created by an admin on the
Manage Students page. Teachers/admins can preview any student from here.
"""

import csv
import io
from datetime import date

import streamlit as st

from auth import require_login
from database import (
    get_student,
    get_student_attendance_history,
    get_student_summary,
    list_notifications,
    list_students,
)
from reports_excel import table_xlsx
from reports_pdf import summary_pdf


def to_csv(rows) -> bytes:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


user = require_login()

st.title("Student Dashboard")

if user["role"] == "student":
    student_id = user.get("student_id")
    if not student_id:
        st.error(
            "This student account is not linked to a student record. "
            "Ask an admin to fix it on the Manage Students page."
        )
        st.stop()
else:
    students = [dict(r) for r in list_students()]
    if not students:
        st.warning("No students registered yet.")
        st.stop()
    labels = {
        f"{(r['student_code'] or r['roll_number'])} - {r['name']} ({r['class_name']})": r["id"]
        for r in students
    }
    choice = st.selectbox("Preview a student's dashboard", list(labels.keys()))
    student_id = labels[choice]
    st.caption("Teacher/admin preview mode - students only see their own data.")

student = get_student(student_id)
if student is None:
    st.error("Student record not found.")
    st.stop()

summary = get_student_summary(student_id)
history = get_student_attendance_history(student_id)

# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------
st.subheader(f"{student['name']}")
c1, c2, c3 = st.columns(3)
c1.metric("Student ID", student["student_code"] or "-")
c2.metric("Roll number", student["roll_number"])
c3.metric("Class", student["class_name"])

# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------
st.divider()
m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Sessions", summary["total"])
m2.metric("Present", summary["present"])
m3.metric("Late", summary["late"])
m4.metric("Absent", summary["absent"])
m5.metric("Attendance %", f"{summary['attendance_pct']}%")

if summary["total"]:
    st.progress(min(summary["attendance_pct"] / 100, 1.0))
else:
    st.caption("No attendance recorded yet.")

today = date.today().isoformat()
today_rows = [r for r in history if str(r["start_time"]).startswith(today)]
st.subheader("Today")
if today_rows:
    st.dataframe(today_rows, hide_index=True, width="stretch")
else:
    st.caption("No class attendance recorded for today.")

# ---------------------------------------------------------------------------
# Subject, history and messages
# ---------------------------------------------------------------------------
subject_tab, history_tab, messages_tab = st.tabs(
    ["Subject-wise", "Attendance history", "My messages"]
)

with subject_tab:
    if summary["subjects"]:
        st.dataframe(summary["subjects"], hide_index=True, width="stretch")
    else:
        st.caption("No subject attendance yet.")

with history_tab:
    if history:
        st.dataframe(history, hide_index=True, width="stretch")
        d1, d2, d3 = st.columns(3)
        d1.download_button(
            "Download history CSV",
            data=to_csv(history),
            file_name=f"my_attendance_{student['roll_number']}.csv",
            mime="text/csv",
        )
        d2.download_button(
            "Download history Excel",
            data=table_xlsx("My Attendance", history),
            file_name=f"my_attendance_{student['roll_number']}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        d3.download_button(
            "Download history PDF",
            data=summary_pdf(
                f"Attendance History - {student['name']} ({student['roll_number']})",
                history,
            ),
            file_name=f"my_attendance_{student['roll_number']}.pdf",
            mime="application/pdf",
        )
    else:
        st.caption("No attendance history yet.")

with messages_tab:
    messages = [
        dict(r)
        for r in list_notifications(
            limit=100, audience="student", student_id=student_id
        )
    ]
    if messages:
        st.dataframe(messages, hide_index=True, width="stretch")
    else:
        st.caption("No messages for this student yet.")

st.divider()
st.caption(
    "Need a correction? Ask your class teacher, who can update attendance "
    "from the Phase 7 report page."
)
