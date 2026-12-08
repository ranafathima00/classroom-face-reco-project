"""Local login for the Streamlit app (admin / teacher / student).

Security features (Phase 7):
- Passwords are stored as PBKDF2 hashes in ``database.py``.
- Repeated wrong passwords temporarily lock the account and raise a
  "suspicious login" alert for admins.
- Optional TOTP two-factor authentication (Google Authenticator / Authy). Enable
  it on the **Security** page once you are signed in.

Default first-run account:
    username: admin
    password: admin123
"""

import cv2
import numpy as np
import streamlit as st
from PIL import Image

from database import (
    attempt_login,
    ensure_default_admin,
    get_user,
    init_db,
    record_successful_login,
    verify_totp,
)
from staff_auth import FaceLoginError, recognize_staff_frame, staff_model_status


def _pil_to_bgr(uploaded_file) -> np.ndarray:
    pil_image = Image.open(uploaded_file).convert("RGB")
    return cv2.cvtColor(np.array(pil_image), cv2.COLOR_RGB2BGR)


def _face_login_screen() -> None:
    """Passwordless login for enrolled admin/teacher faces."""
    ready, status = staff_model_status()
    if not ready:
        st.info(
            "Face login is not available yet. Sign in with a password, then "
            "enroll your face on the Security page."
        )
        return

    st.caption(
        "Look at the camera and take one photo. Face login works only for "
        "admin/teacher accounts that enabled it."
    )
    uploaded = st.camera_input("Face login photo", key="face_login_photo")
    if uploaded is None:
        return

    frame = _pil_to_bgr(uploaded)
    if not st.button("Sign in with face", type="primary"):
        return

    try:
        result = recognize_staff_frame(frame)
    except FaceLoginError as exc:
        st.error(str(exc))
        return

    if not result.get("known"):
        st.error(result.get("reason", "Face not recognised."))
        return

    account = get_user(result["user_id"])
    if account is None or not account["face_login_enabled"]:
        st.error("Face login is not enabled for this account.")
        return
    if account["role"] not in ("admin", "teacher"):
        st.error("Face login is only available for admin and teacher accounts.")
        return

    if account["totp_enabled"]:
        st.session_state["pending_2fa"] = {
            "user_id": account["id"],
            "username": account["username"],
        }
        st.rerun()

    _start_session(
        record_successful_login(account["id"], "face", "biometric")["user"]
    )


def _start_session(user: dict, suspicious: bool = False) -> None:
    st.session_state.user = user
    st.session_state.pop("pending_2fa", None)
    st.session_state["login_notice"] = (
        "New login location detected. If this was not you, change the password."
        if suspicious
        else ""
    )
    st.rerun()


def _totp_screen() -> None:
    pending = st.session_state["pending_2fa"]
    st.title("Two-factor verification")
    st.caption(
        f"Enter the 6-digit code from the authenticator app for "
        f"**{pending['username']}**."
    )
    with st.form("totp_form"):
        code = st.text_input("Authenticator code", max_chars=6)
        submitted = st.form_submit_button("Verify")
    if submitted:
        if verify_totp(pending["user_id"], code):
            _start_session(
                record_successful_login(pending["user_id"], "local", "streamlit")[
                    "user"
                ]
            )
        else:
            st.error("That code is not valid. Codes change every 30 seconds.")
    if st.button("Back to password"):
        st.session_state.pop("pending_2fa", None)
        st.rerun()


def _password_screen() -> None:
    st.title("Classroom Attendance - Login")
    st.caption(
        "Open **http://127.0.0.1:8501** (not `localhost`). "
        "First run account: **admin / admin123**. "
        "If the page looks stale, press **Ctrl+F5**."
    )
    notice = st.session_state.pop("login_notice", "")
    if notice:
        st.warning(notice)

    password_tab, face_tab = st.tabs(["Password login", "Face login"])

    with password_tab:
        with st.form("login_form"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign in")

        if submitted:
            if not username.strip() or not password.strip():
                st.warning("Enter both username and password.")
                return

            result = attempt_login(
                username, password, ip="local", user_agent="streamlit"
            )

            if result["status"] == "totp_required":
                st.session_state["pending_2fa"] = {
                    "user_id": result["user_id"],
                    "username": result["username"],
                }
                st.rerun()
            elif result["status"] == "ok":
                _start_session(result["user"], result.get("suspicious", False))
            elif result["status"] == "locked":
                st.error(
                    f"Too many failed attempts. This account is locked until "
                    f"**{result['locked_until']}**. Ask another admin to reset it "
                    "with `reset_login.py`."
                )
            else:
                left = result.get("attempts_left")
                extra = (
                    f" {left} attempt(s) left before a temporary lock." if left else ""
                )
                st.error(
                    "Wrong username or password. Use **admin / admin123**, "
                    "or run `reset_login.py` in the project folder to reset it."
                    + extra
                )

    with face_tab:
        _face_login_screen()


def require_login(roles: list[str] | None = None):
    """Show the login form until a user signs in, then return the user dict."""
    init_db()
    ensure_default_admin()

    if st.session_state.get("pending_2fa"):
        _totp_screen()
        st.stop()

    user = st.session_state.get("user")
    if user is None:
        _password_screen()
        st.stop()

    if roles and user["role"] not in roles:
        st.error("You do not have permission to open this page.")
        st.stop()

    from database import count_unread_notifications

    with st.sidebar:
        if user["role"] == "student":
            st.caption(
                f"Signed in as **{user['username']}** (student). "
                "Open **Student Dashboard** from the sidebar."
            )
            unread = count_unread_notifications(audience="student")
        else:
            st.caption(f"Signed in as **{user['username']}** ({user['role']})")
            unread = count_unread_notifications()
        if unread:
            st.caption(f"🔔 {unread} unread alert(s)")
        if st.button("Log out"):
            st.session_state.pop("user", None)
            st.rerun()
    return user
