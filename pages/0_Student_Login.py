"""Student-only sign-in page.

Students enter the username and password from their own account and go straight
to their Student Dashboard. Admin/teacher accounts must use the main login page.
"""

import streamlit as st

from auth import _client_context, _start_session
from database import attempt_login, init_db


init_db()

# Already signed in as a student? Skip the form.
_current_user = st.session_state.get("user")
if _current_user and _current_user.get("role") == "student":
    st.switch_page("pages/11_Student_Dashboard.py")

st.title("Student sign in")
st.caption(
    "Enter the username and password for your student account. "
    "Admin and teacher accounts should use the main login page."
)

with st.form("student_login_form"):
    username = st.text_input("Username")
    password = st.text_input("Password", type="password")
    submitted = st.form_submit_button("Sign in", type="primary")

if st.button("New student? Create your login here."):
    st.switch_page("pages/0_Student_Register.py")

if submitted:
    clean_username = (username or "").strip()
    clean_password = (password or "").strip()

    if not clean_username or not clean_password:
        st.warning("Enter both username and password.")
    else:
        result = attempt_login(clean_username, clean_password, *_client_context())
        status = result["status"]

        if status == "ok":
            if result["user"]["role"] != "student":
                st.error(
                    "This page is only for student accounts. "
                    "Use the main login page instead."
                )
            else:
                _start_session(result["user"], result.get("suspicious", False))
                st.switch_page("pages/11_Student_Dashboard.py")
        elif status == "locked":
            st.error(
                "Too many failed attempts. This account is locked until "
                f"**{result['locked_until']}**. Ask an admin to unlock it."
            )
        elif status == "totp_required":
            st.error(
                "Two-factor verification is required for this account. "
                "Use the main login page to enter your code."
            )
        else:
            left = result.get("attempts_left")
            extra = (
                f" {left} attempt(s) left before a temporary lock." if left else ""
            )
            st.error("Wrong username or password." + extra)
