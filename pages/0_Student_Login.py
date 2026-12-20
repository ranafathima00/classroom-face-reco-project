"""Quick sign-in page for students, teachers and admins.

Users enter their username and password and are taken to the dashboard for
their role. Face and fingerprint login stay on the main login screen.
"""

import streamlit as st

from auth import _client_context, _start_session
from database import attempt_login, init_db


STUDENT_PAGE = "pages/11_Student_Dashboard.py"
STAFF_PAGE = "pages/6_Teacher_Dashboard.py"


init_db()

# Already signed in? Skip the form and open the right dashboard.
_current_user = st.session_state.get("user")
if _current_user:
    target = (
        STUDENT_PAGE
        if _current_user.get("role") == "student"
        else STAFF_PAGE
    )
    st.switch_page(target)

st.title("Sign in")
st.caption(
    "Students, teachers and admins can sign in here. "
    "You will be taken to the right dashboard automatically."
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
            role = result["user"]["role"]
            _start_session(result["user"], result.get("suspicious", False))
            st.switch_page(STUDENT_PAGE if role == "student" else STAFF_PAGE)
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
