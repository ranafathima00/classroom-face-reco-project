"""Simple local login for the Streamlit app (admin / teacher).

Default first-run account:
    username: admin
    password: admin123

Everyone sees the same laptop-local app; the login is there so the report and
student management screens are not open to anyone who walks past the laptop.
"""

import streamlit as st

from database import authenticate, ensure_default_admin, init_db


def _login_screen() -> None:
    st.title("Classroom Attendance - Login")
    st.caption(
        "Open **http://127.0.0.1:8501** (not `localhost`). "
        "First run account: **admin / admin123**. "
        "If the page looks stale, press **Ctrl+F5**."
    )
    with st.form("login_form"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in")
    if submitted:
        if not username.strip() or not password.strip():
            st.warning("Enter both username and password.")
            return
        user = authenticate(username, password)
        if user is None:
            st.error(
                "Wrong username or password. Use **admin / admin123**, "
                "or run `reset_login.py` in the project folder to reset it."
            )
        else:
            st.session_state.user = user
            st.rerun()


def require_login(roles: list[str] | None = None):
    """Show the login form until a user signs in, then return the user dict."""
    init_db()
    ensure_default_admin()

    user = st.session_state.get("user")
    if user is None:
        _login_screen()
        st.stop()

    if roles and user["role"] not in roles:
        st.error("You do not have permission to open this page.")
        st.stop()

    with st.sidebar:
        st.caption(f"Signed in as **{user['username']}** ({user['role']})")
        if st.button("Log out"):
            st.session_state.pop("user", None)
            st.rerun()
    return user
