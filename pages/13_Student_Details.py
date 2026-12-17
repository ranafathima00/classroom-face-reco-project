"""Student Details - pastel lavender profile page.

A single-screen student record in the style of the reference design: a serif
name on the left, a tall portrait on the right, labelled facts in
between, and Update / Log actions. Teachers and admins can pick any student;
a student account sees only its own record.
"""

import base64

import streamlit as st

from auth import require_login
from biometrics import read_face_bytes
from config import absolute_from_relative, class_options
from database import (
    get_student,
    get_student_attendance_history,
    get_student_summary,
    list_face_paths,
    list_students,
    update_student,
)
from ui_student_details import empty_card, inject_details_theme, profile_card


user = require_login()
inject_details_theme()


def _photo_uri(student_id: int) -> str:
    """Return a data URI for the first readable face photo, or an empty string."""
    for relative in list_face_paths(student_id):
        try:
            raw = read_face_bytes(absolute_from_relative(relative))
        except Exception:
            continue
        if not raw:
            continue
        if raw.startswith(b"\x89PNG\r\n\x1a\n"):
            mime = "image/png"
        elif raw[:4] == b"RIFF":
            mime = "image/webp"
        else:
            mime = "image/jpeg"
        encoded = base64.b64encode(raw).decode("ascii")
        return f"data:{mime};base64,{encoded}"
    return ""


st.session_state.setdefault("cfd_panel", "")

# ---------------------------------------------------------------------------
# Pick the student
# ---------------------------------------------------------------------------
if user["role"] == "student":
    student_id = user.get("student_id")
    if not student_id:
        st.error(
            "This student account is not linked to a student record. "
            "Ask an admin to fix it on the Manage Students page."
        )
        st.stop()
else:
    students = [dict(row) for row in list_students()]
    if not students:
        empty_card("No students registered yet. Register a student on the home page first.")
        st.stop()
    labels = {
        f"{row['student_code'] or row['roll_number']} - {row['name']} ({row['class_name']})": row["id"]
        for row in students
    }
    picker_col, _ = st.columns([1.15, 1])
    with picker_col:
        choice = st.selectbox("View student", list(labels.keys()))
    student_id = labels[choice]

student = get_student(student_id)
if student is None:
    st.error("Student record not found.")
    st.stop()

summary = get_student_summary(student_id)
paths = list_face_paths(student_id)
photo_uri = _photo_uri(student_id)

details = [
    ("Student ID", student["student_code"] or "-"),
    ("Roll number", student["roll_number"]),
    ("Class", student["class_name"]),
    (
        "Guardian",
        student["guardian_name"]
        or student["guardian_contact"]
        or student["student_contact"]
        or "-",
    ),
]

tags = []
if summary["total"]:
    tags.append(f"{summary['attendance_pct']}% attendance")
    tags.append(f"{summary['present']} of {summary['total']} sessions present")
else:
    tags.append("No attendance yet")
if paths:
    tags.append(f"{len(paths)} photos on file")
tags.append("Consent on file" if student["consent_given"] else "Consent not recorded")

if summary["total"]:
    note = (
        f"{summary['present']} present, {summary['late']} late and "
        f"{summary['absent']} absent across {summary['total']} recorded sessions."
    )
else:
    note = "Attendance will appear here after the first class session."

profile_card(
    name=student["name"],
    subtitle=f"{student['class_name']} · student record",
    details=details,
    tags=tags,
    note=note,
    photo_uri=photo_uri,
    photo_caption="Portrait on file" if photo_uri else "",
    photo_meta=f"{len(paths)} photos" if paths else "",
)

# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------
update_col, log_col, _ = st.columns([1, 1, 2.6])
with update_col:
    update_clicked = st.button(
        "Update",
        type="primary",
        width="stretch",
        disabled=user["role"] != "admin",
    )
with log_col:
    log_clicked = st.button("Log", width="stretch")

if update_clicked:
    st.session_state.cfd_panel = "" if st.session_state.cfd_panel == "update" else "update"
if log_clicked:
    st.session_state.cfd_panel = "" if st.session_state.cfd_panel == "log" else "log"

panel = st.session_state.cfd_panel

if panel == "update":
    st.subheader("Update student")
    if user["role"] != "admin":
        st.info("Only an admin account can update student details.")
    else:
        with st.form("cfd_update_form"):
            col_a, col_b = st.columns(2)
            new_name = col_a.text_input("Name", value=student["name"])
            new_roll = col_b.text_input("Roll number", value=student["roll_number"])
            new_code = col_a.text_input("Student ID", value=student["student_code"] or "")
            current_class = student["class_name"] or ""
            class_choices = class_options(current_class)
            new_class = col_b.selectbox(
                "Class",
                class_choices,
                index=(
                    class_choices.index(current_class)
                    if current_class in class_choices
                    else 0
                ),
                accept_new_options=True,
                help="Pick a class from the list or type a new one.",
            )
            saved = st.form_submit_button("Save changes")
        if saved:
            try:
                update_student(
                    student_id,
                    new_name,
                    new_roll,
                    new_class,
                    student_code=new_code,
                    username=user["username"],
                )
                st.success(f"Updated {new_name.strip()} ({new_roll.strip()}).")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))

if panel == "log":
    st.subheader("Attendance log")
    history = [dict(row) for row in get_student_attendance_history(student_id)]
    if history:
        st.dataframe(history, hide_index=True, width="stretch")
    else:
        st.caption("No attendance recorded yet.")

st.caption(
    "Student Details · portraits and attendance are visible to signed-in staff only."
)
