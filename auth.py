"""Local login for the Streamlit app (admin / teacher / student).

Security features (Phase 7):
- Passwords are stored as PBKDF2 hashes in ``database.py``.
- Repeated wrong passwords temporarily lock the account and raise a
  "suspicious login" alert for admins.
- Optional TOTP two-factor authentication (Google Authenticator / Authy). Enable
  it on the **Security** page once you are signed in.

First-run account:
    username: admin
    password: chosen by the project owner during setup

The default demo password must be changed before the app is exposed online.
"""

import secrets

import cv2
import numpy as np
import streamlit as st
from PIL import Image

from alert_sound import play_beep

from pathlib import Path

from database import (
    attempt_login,
    count_active_emergencies,
    ensure_default_admin,
    get_user,
    get_user_by_username,
    init_db,
    list_emergency_alerts,
    maybe_auto_purge_biometrics,
    record_successful_login,
    verify_totp,
)
from config import RETENTION_DAYS
from staff_auth import FaceLoginError, recognize_staff_frame, staff_model_status
from webauthn_auth import (
    FingerprintError,
    begin_authentication,
    finish_authentication,
    widget as fingerprint_widget,
)


def _pil_to_bgr(uploaded_file) -> np.ndarray:
    pil_image = Image.open(uploaded_file).convert("RGB")
    return cv2.cvtColor(np.array(pil_image), cv2.COLOR_RGB2BGR)


def _client_context() -> tuple[str, str]:
    """Best-effort IP and user agent for device login detection."""
    ip = "local"
    user_agent = "streamlit"
    try:
        headers = st.context.headers
        user_agent = headers.get("User-Agent") or user_agent
        forwarded = headers.get("X-Forwarded-For")
        if forwarded:
            ip = forwarded.split(",")[0].strip()
        else:
            ip = headers.get("Remote-Addr") or headers.get("X-Real-IP") or ip
    except Exception:
        pass
    return ip, user_agent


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
        return

    _start_session(
        record_successful_login(
            account["id"], *_client_context()
        )["user"]
    )


def _fingerprint_login_screen() -> None:
    """Fingerprint / Windows Hello login for admin and teacher accounts."""
    st.caption(
        "Sign in with the fingerprint reader (Windows Hello). This works only "
        "for admin/teacher accounts that enabled fingerprint login on the "
        "Security page. Your password always works as a fallback."
    )
    st.caption(
        "Fingerprint login needs **http://localhost:8501**. Browsers block "
        "WebAuthn fingerprints on `127.0.0.1`."
    )
    error = st.session_state.pop("fingerprint_login_error", "")
    if error:
        st.error(error)

    username = st.text_input("Username", key="fingerprint_username")

    if not username.strip():
        st.info("Enter your username, then touch the fingerprint sensor.")
        return

    account = get_user_by_username(username)
    if account is None:
        st.error("Unknown username.")
        return
    if account["role"] not in ("admin", "teacher"):
        st.error("Fingerprint login is only available for admin and teacher accounts.")
        return
    if not account["fingerprint_enabled"]:
        st.warning(
            "Fingerprint login is not enabled for this account. Sign in with a "
            "password and enable it on the Security page."
        )
        return

    pending = st.session_state.get("fingerprint_pending")
    if (
        not pending
        or pending.get("username") != account["username"]
        or pending.get("user_id") != account["id"]
    ):
        begun = begin_authentication(account)
        if begun is None:
            st.warning("No fingerprint is enrolled for this account yet.")
            return
        options_json, challenge = begun
        pending = {
            "username": account["username"],
            "user_id": account["id"],
            "nonce": secrets.token_hex(16),
            "challenge": challenge,
            "options": options_json,
        }
        st.session_state["fingerprint_pending"] = pending

    payload = fingerprint_widget(
        "authenticate",
        pending["options"],
        pending["nonce"],
        key="fingerprint_login_widget",
    )

    if isinstance(payload, dict) and payload.get("nonce") == pending["nonce"]:
        st.session_state.pop("fingerprint_pending", None)
        try:
            row = finish_authentication(payload, pending["challenge"])
        except FingerprintError as exc:
            st.session_state["fingerprint_login_error"] = str(exc)
            st.rerun()
            return
        if row["user_id"] != account["id"]:
            st.session_state["fingerprint_login_error"] = (
                "That fingerprint belongs to a different account."
            )
            st.rerun()
            return

        if account["totp_enabled"]:
            st.session_state["pending_2fa"] = {
                "user_id": account["id"],
                "username": account["username"],
            }
            st.rerun()
            return

        _start_session(
            record_successful_login(
                account["id"], *_client_context()
            )["user"]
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
            result = record_successful_login(
                pending["user_id"], *_client_context()
            )
            _start_session(result["user"], result.get("suspicious", False))
        else:
            st.error("That code is not valid. Codes change every 30 seconds.")
    if st.button("Back to password"):
        st.session_state.pop("pending_2fa", None)
        st.rerun()


def _password_screen() -> None:
    from ui_theme import hero

    hero(
        title="Welcome back -",
        highlight="sign in to continue.",
        subtitle=(
            "Use a password, your face or your Windows Hello fingerprint to open "
            "the attendance dashboard."
        ),
        eyebrow="Classroom Face Recognition",
        chips=["Password", "Face login", "Fingerprint (Windows Hello)"],
        image=None,
    )
    st.caption(
        "Open **http://localhost:8501** for fingerprint login. "
        "Password and face login also work on `127.0.0.1`. "
        "Ask the project owner for the admin password. "
        "If the page looks stale, press **Ctrl+F5**."
    )
    notice = st.session_state.pop("login_notice", "")
    if notice:
        st.warning(notice)

    if st.button("Student? Sign in here."):
        st.switch_page("pages/0_Student_Login.py")
    if st.button("New student? Create your own login here."):
        st.switch_page("pages/0_Student_Register.py")

    password_tab, face_tab, fingerprint_tab = st.tabs(
        ["Password login", "Face login", "Fingerprint login"]
    )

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
                username, password, *_client_context()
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
                    "Wrong username or password. Ask the project owner for the "
                    "admin password, or run `reset_login.py` in the project "
                    "folder to reset it."
                    + extra
                )

    with face_tab:
        _face_login_screen()

    with fingerprint_tab:
        _fingerprint_login_screen()


def _sidebar_logo() -> None:
    """Show the app icon at the top of the sidebar (best effort)."""
    try:
        logo_path = Path(__file__).resolve().parent / "assets" / "app.png"
        if logo_path.exists():
            st.logo(str(logo_path))
    except Exception:
        pass


def require_login(roles: list[str] | None = None):
    """Show the login form until a user signs in, then return the user dict."""
    from ui_theme import inject_theme

    # Every page loads the shared theme so the modern look is consistent.
    inject_theme()

    init_db()
    ensure_default_admin()

    # Biometric retention: run at most once per session, and at most once a
    # day inside maybe_auto_purge_biometrics(). Never let cleanup break login.
    if not st.session_state.get("_retention_checked"):
        try:
            maybe_auto_purge_biometrics(int(RETENTION_DAYS), username="system")
        except Exception:
            pass
        st.session_state["_retention_checked"] = True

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
        _sidebar_logo()
        active_emergencies = count_active_emergencies()
        if active_emergencies:
            latest = list_emergency_alerts(active_only=True, limit=1)
            detail = ""
            latest_id = active_emergencies
            if latest:
                latest_id = latest[0]["id"]
                detail = f" [{latest[0]['alert_type']}] {latest[0]['message']}"
            st.error(f"🚨 {active_emergencies} active emergency alert(s).{detail}")
            # Play a sound once per emergency so it is noticeable, but don't
            # keep beeping on every Streamlit rerun.
            if st.session_state.get("_sounded_emergency_id") != latest_id:
                st.session_state["_sounded_emergency_id"] = latest_id
                play_beep(1400, 900)
        else:
            st.session_state.pop("_sounded_emergency_id", None)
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
