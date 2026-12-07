"""Security page (Phase 7).

- Enable or disable TOTP two-factor authentication for your own account.
- See login attempts and suspicious-login alerts.
- Check encrypted biometric storage and migrate old photos.
- Admins can review the audit trail.
"""

import io

import pyotp
import qrcode
import streamlit as st

from auth import require_login
from biometrics import encrypt_existing_faces, encryption_status
from config import TOTP_ISSUER
from database import (
    disable_totp,
    enable_totp,
    get_user_security,
    list_audit_log,
    list_login_attempts,
    verify_totp,
    write_audit,
)


user = require_login()
security = dict(get_user_security(user["id"]))
is_admin = user["role"] == "admin"

st.title("Security")
st.caption("Two-factor login, encrypted biometrics and login monitoring.")

# ---------------------------------------------------------------------------
# Two-factor authentication
# ---------------------------------------------------------------------------
st.subheader("Two-factor authentication (TOTP)")
st.write(
    "Use Google Authenticator, Microsoft Authenticator or Authy. The code "
    "changes every 30 seconds and is asked for after your password."
)

if security["totp_enabled"]:
    st.success("Two-factor authentication is ON for your account.")
    with st.form("disable_2fa"):
        confirm = st.checkbox("I understand this makes login password-only again.")
        if st.form_submit_button("Disable 2FA", disabled=not confirm):
            disable_totp(user["id"], username=user["username"])
            st.success("2FA disabled.")
            st.rerun()
else:
    st.info("Two-factor authentication is OFF.")
    if "totp_setup_secret" not in st.session_state:
        if st.button("Start 2FA setup"):
            st.session_state["totp_setup_secret"] = pyotp.random_base32()
            st.rerun()
    else:
        secret = st.session_state["totp_setup_secret"]
        uri = pyotp.TOTP(secret).provisioning_uri(
            name=user["username"], issuer_name=TOTP_ISSUER
        )
        image = qrcode.make(uri)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        c1, c2 = st.columns([1, 2])
        c1.image(buffer.getvalue(), caption="Scan with your authenticator app")
        c2.code(secret, language="text")
        c2.caption("Or type this secret manually if the QR code cannot be scanned.")
        with st.form("enable_2fa"):
            code = st.text_input("Enter the 6-digit code to confirm", max_chars=6)
            if st.form_submit_button("Enable 2FA"):
                if pyotp.TOTP(secret).verify(code.strip(), valid_window=1):
                    enable_totp(user["id"], secret, username=user["username"])
                    st.session_state.pop("totp_setup_secret", None)
                    st.success("2FA enabled.")
                    st.rerun()
                else:
                    st.error("That code is not valid. Try the newest code.")
        if st.button("Cancel setup"):
            st.session_state.pop("totp_setup_secret", None)
            st.rerun()

if security["last_login_at"]:
    st.caption(
        f"Last login: **{security['last_login_at']}** from "
        f"**{security['last_login_ip'] or 'unknown'}**"
    )

st.divider()

# ---------------------------------------------------------------------------
# Encrypted biometric storage
# ---------------------------------------------------------------------------
st.subheader("Encrypted biometric storage")
status = encryption_status()
c1, c2, c3 = st.columns(3)
c1.metric("Encryption key", "Present" if status["key_exists"] else "Missing")
c2.metric("Photos encrypted", f"{status['encrypted']} / {status['photos']}")
c3.metric("Plaintext photos", status["plaintext"])

if status["enabled"] and status["plaintext"] == 0:
    st.success("All stored face photos are encrypted at rest (Fernet / AES).")
elif status["plaintext"]:
    st.warning(
        f"{status['plaintext']} photo(s) are still plaintext. "
        "Registering new students encrypts automatically."
    )
    if st.button("Encrypt existing photos now"):
        result = encrypt_existing_faces()
        write_audit(
            user["username"],
            "BIOMETRICS_ENCRYPTED",
            f"checked={result['checked']} encrypted={result['encrypted']}",
        )
        st.success(
            f"Checked {result['checked']} photo(s), encrypted "
            f"{result['encrypted']}, failed {result['failed']}."
        )
        st.rerun()
else:
    st.error("Encryption is disabled. Set ENCRYPT_BIOMETRICS=1 and restart the app.")

st.caption(
    f"Key file: `{status['key_path']}`. Deleting the key and the photo folder "
    "permanently destroys the face gallery."
)
st.divider()

# ---------------------------------------------------------------------------
# Login monitoring (admins only)
# ---------------------------------------------------------------------------
st.subheader("Login monitoring")
if not is_admin:
    st.caption("Only an admin can see other users' login attempts and the audit log.")
    st.stop()

failures_only = st.toggle("Failed attempts only", value=True)
attempts = list_login_attempts(limit=200, failures_only=failures_only)
if attempts:
    st.dataframe(
        [dict(row) for row in attempts],
        hide_index=True,
        width="stretch",
    )
else:
    st.caption("No login attempts recorded yet.")

st.subheader("Audit trail")
audit = list_audit_log(limit=200)
if audit:
    st.dataframe([dict(row) for row in audit], hide_index=True, width="stretch")
else:
    st.caption("No audit events yet.")

st.caption(
    "Suspicious logins also appear as alerts on the Notifications page and the "
    "Teacher Dashboard."
)
