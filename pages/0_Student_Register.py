"""Student self-registration.

Students can create their own login without waiting for an admin. The account is
linked to a new student record so the Student Dashboard works immediately.
Face enrolment is still handled by an admin/teacher from Manage Students.
"""

import streamlit as st

from auth import _start_session
from config import class_options, normalise_roll_number
from database import (
    _hash_password,
    db_connection,
    get_user,
    init_db,
    write_audit,
)


init_db()

st.title("Student self-registration")
st.caption(
    "Create your own student login. You will be taken straight to your "
    "Student Dashboard after sign-up."
)

with st.form("student_self_register_form"):
    name = st.text_input("Full name")
    roll_number = st.text_input("Roll number")
    class_name = st.selectbox("Class", class_options())
    username = st.text_input("Username")
    password = st.text_input("Password (minimum 4 characters)", type="password")
    confirm_password = st.text_input("Confirm password", type="password")
    submitted = st.form_submit_button("Create my login", type="primary")


if submitted:
    clean_name = (name or "").strip()
    clean_roll = normalise_roll_number(roll_number or "")
    clean_username = (username or "").strip()
    clean_class = (class_name or "").strip()

    if not all([clean_name, clean_roll, clean_class, clean_username, password]):
        st.error("Fill in every field.")
    elif (password or "").strip() != (confirm_password or "").strip():
        st.error("The passwords do not match.")
    elif len(password or "") < 4:
        st.error("The password needs at least 4 characters.")
    else:
        try:
            with db_connection() as conn:
                existing_student = conn.execute(
                    "SELECT id FROM students WHERE roll_number = ?", (clean_roll,)
                ).fetchone()
                if existing_student is not None:
                    raise ValueError(
                        "That roll number is already registered. "
                        "Ask the admin if you need it changed."
                    )

                existing_user = conn.execute(
                    "SELECT id FROM users WHERE username = ?", (clean_username,)
                ).fetchone()
                if existing_user is not None:
                    raise ValueError("That username is already taken.")

                student_cursor = conn.execute(
                    "INSERT INTO students (name, roll_number, class_name) "
                    "VALUES (?, ?, ?)",
                    (clean_name, clean_roll, clean_class),
                )
                student_id = student_cursor.lastrowid

                user_cursor = conn.execute(
                    "INSERT INTO users "
                    "(username, password_hash, role, student_id) "
                    "VALUES (?, ?, 'student', ?)",
                    (clean_username, _hash_password(password.strip()), student_id),
                )
                user_id = user_cursor.lastrowid

            write_audit(
                clean_username,
                "STUDENT_SELF_REGISTER",
                f"roll_number={clean_roll}, class={clean_class}",
            )
            st.success("Your login is ready. Opening your dashboard...")
            _start_session(dict(get_user(user_id)))
        except ValueError as exc:
            st.error(str(exc))
        except Exception as exc:
            st.error(f"Could not create the account: {exc}")
