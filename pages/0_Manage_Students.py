"""Manage registered students.

Use this page to review students and delete broken/old registrations.
Deleting a student removes their database rows and saved face photos.
"""

import streamlit as st

from auth import require_login
from config import class_options
from database import (
    create_user,
    delete_student,
    delete_user,
    list_students,
    list_users,
    update_student,
)
from recognition import ensure_model, model_status, reset_model


user = require_login(roles=["admin", "teacher"])

st.title("Manage Students")
st.caption("Review registered students. Delete broken entries before re-registering.")

ready, status = model_status()
st.info(status)

rows = [dict(r) for r in list_students()]

if not rows:
    st.warning("No students registered yet.")
    st.stop()

st.dataframe(rows, hide_index=True, width="stretch")

st.subheader("Edit a student")
if user["role"] != "admin":
    st.info("Only an admin account can edit student ID, roll number and class.")
else:
    edit_options = {
        f"{r['student_code'] or r['roll_number']} - {r['name']} ({r['class_name']})": r
        for r in rows
    }
    edit_choice = st.selectbox("Select student to edit", list(edit_options.keys()))
    selected = edit_options[edit_choice]
    with st.form("edit_student_form"):
        edit_name = st.text_input("Name", value=selected["name"])
        edit_roll = st.text_input("Roll number", value=selected["roll_number"])
        edit_code = st.text_input("Student ID", value=selected["student_code"] or "")
        current_class = selected["class_name"] or ""
        class_choices = class_options(current_class)
        edit_class = st.selectbox(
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
                selected["id"],
                edit_name,
                edit_roll,
                edit_class,
                student_code=edit_code,
                username=user["username"],
            )
            st.success(f"Updated {edit_name.strip()} ({edit_roll.strip()}).")
            st.rerun()
        except Exception as exc:
            st.error(str(exc))

st.subheader("Delete a student")
if user["role"] != "admin":
    st.info("Only an admin account can delete students.")
else:
    options = {
        f"{r['roll_number']} - {r['name']} ({r['class_name']})": r["id"] for r in rows
    }
    choice = st.selectbox("Select student", list(options.keys()))
    confirm = st.checkbox("I understand this will delete the student's photos and DB records.")

    if st.button("Delete selected student", type="primary", disabled=not confirm):
        try:
            report = delete_student(options[choice])
            reset_model()
            ensure_model(force=True)
            st.success(
                f"Deleted {report['name']} ({report['roll_number']}). "
                f"Removed files: {report['deleted_files']}, missing files: {report['missing_files']}. "
                "The recognition model was rebuilt without them."
            )
            st.rerun()
        except Exception as exc:
            st.error(str(exc))

# ---------------------------------------------------------------------------
# Admin user management (admin only)
# ---------------------------------------------------------------------------
st.divider()
st.subheader("Login accounts")
if user["role"] != "admin":
    st.caption("Only an admin account can manage logins.")
else:
    users = [dict(r) for r in list_users()]
    st.dataframe(users, hide_index=True, width="stretch")

    with st.form("create_user_form"):
        new_username = st.text_input("New username")
        new_password = st.text_input("New password (min 4 characters)", type="password")
        new_role = st.selectbox("Role", ["teacher", "admin", "student"])
        new_student_id = None
        if new_role == "student":
            student_labels = {
                f"{(r['student_code'] or r['roll_number'])} - {r['name']} ({r['class_name']})": r["id"]
                for r in rows
            }
            linked = st.selectbox("Linked student", list(student_labels.keys()))
            new_student_id = student_labels[linked]
        created = st.form_submit_button("Create account")
    if created:
        try:
            create_user(
                new_username,
                new_password,
                new_role,
                student_id=new_student_id,
            )
            st.success(f"Account '{new_username}' created as {new_role}.")
            st.rerun()
        except Exception as exc:
            st.error(str(exc))

    if users:
        user_options = {
            f"{u['username']} ({u['role']})": u["id"] for u in users
        }
        to_delete = st.selectbox("Delete an account", list(user_options.keys()))
        if st.button("Delete selected account"):
            try:
                delete_user(user_options[to_delete])
                st.success(f"Deleted account {to_delete}.")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))
