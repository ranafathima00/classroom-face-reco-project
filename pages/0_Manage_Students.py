"""Manage registered students.

Use this page to review students and delete broken/old registrations.
Deleting a student removes their database rows and saved face photos.
"""

import streamlit as st

from auth import require_login
from config import class_options, normalise_roll_number
from database import (
    create_user,
    db_connection,
    delete_student,
    delete_user,
    get_student_by_roll,
    list_students,
    list_users,
    update_student,
    write_audit,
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


st.divider()
st.subheader("Link an unlinked student login")

if user["role"] != "admin":
    st.caption("Only an admin account can link logins to students.")
else:
    unlinked = [
        u
        for u in users
        if u["role"] == "student" and not u.get("student_id")
    ]
    if not unlinked:
        st.info("No unlinked student logins found.")
    else:
        account_labels = {
            f"{u['username']} (id {u['id']})": u["id"] for u in unlinked
        }
        chosen_account_label = st.selectbox(
            "Student login to link", list(account_labels.keys())
        )
        account_id = account_labels[chosen_account_label]
        account_username = chosen_account_label.split(" (id ")[0]

        with db_connection() as conn:
            linked_ids = {
                row["student_id"]
                for row in conn.execute(
                    "SELECT student_id FROM users WHERE student_id IS NOT NULL"
                )
            }

        link_mode = st.radio(
            "Link this login to",
            ["An existing registered student", "A new student record"],
            horizontal=True,
        )

        if link_mode == "An existing registered student":
            available = [r for r in rows if r["id"] not in linked_ids]
            if not available:
                st.info("Every registered student already has a linked login.")
                student_id = None
            else:
                student_labels = {
                    f"{(r['student_code'] or r['roll_number'])} - {r['name']} "
                    f"({r['class_name']})": r["id"]
                    for r in available
                }
                chosen_student_label = st.selectbox(
                    "Registered student", list(student_labels.keys())
                )
                student_id = student_labels[chosen_student_label]
                detail = chosen_student_label
        else:
            new_name = st.text_input("New student full name")
            new_roll = st.text_input("New student roll number")
            new_class = st.selectbox("New student class", class_options())
            detail = ""
            student_id = None
            if st.button("Create and link new student record"):
                try:
                    clean_roll = normalise_roll_number(new_roll)
                    if get_student_by_roll(clean_roll) is not None:
                        raise ValueError(
                            f"Roll number {clean_roll} is already registered."
                        )
                    if not (new_name or "").strip():
                        raise ValueError("Enter the student's full name.")

                    with db_connection() as conn:
                        cursor = conn.execute(
                            "INSERT INTO students (name, roll_number, class_name) "
                            "VALUES (?, ?, ?)",
                            ((new_name or "").strip(), clean_roll, new_class),
                        )
                        student_id = cursor.lastrowid
                        conn.execute(
                            "UPDATE users SET student_id = ? "
                            "WHERE id = ? AND role = 'student'",
                            (student_id, account_id),
                        )

                    write_audit(
                        user["username"],
                        "LINK_STUDENT_ACCOUNT",
                        f"{account_username} -> new student {clean_roll}",
                    )
                    st.success(
                        f"Linked '{account_username}' to new student "
                        f"{clean_roll}. No face photos were added."
                    )
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
                except Exception as exc:
                    st.error(f"Could not create and link the student: {exc}")

        if (
            link_mode == "An existing registered student"
            and student_id is not None
            and st.button("Link selected login")
        ):
            try:
                with db_connection() as conn:
                    conn.execute(
                        "UPDATE users SET student_id = ? "
                        "WHERE id = ? AND role = 'student'",
                        (student_id, account_id),
                    )
                write_audit(
                    user["username"],
                    "LINK_STUDENT_ACCOUNT",
                    f"{account_username} -> {detail}",
                )
                st.success(f"Linked '{account_username}' to {detail}.")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not link the account: {exc}")
