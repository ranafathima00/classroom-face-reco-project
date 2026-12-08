"""Security page (Phase 7).

- Enable or disable TOTP two-factor authentication for your own account.
- See login attempts and suspicious-login alerts.
- Check encrypted biometric storage and migrate old photos.
- Admins can review the audit trail.
"""

import io

import cv2
import numpy as np
import pyotp
import qrcode
import streamlit as st
from PIL import Image

from auth import require_login
from biometrics import encrypt_existing_faces, encryption_status
from config import STAFF_MIN_FACES, TOTP_ISSUER
from database import (
    count_staff_faces,
    delete_staff_faces,
    disable_totp,
    enable_totp,
    get_user_security,
    list_audit_log,
    list_login_attempts,
    list_staff_faces,
    set_face_login,
    verify_totp,
    write_audit,
)
from staff_auth import (
    delete_staff_face_files,
    get_detector,
    save_staff_face,
    staff_model_status,
    train_staff_model,
)


user = require_login(roles=["admin", "teacher"])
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
# Face login (biometric)
# ---------------------------------------------------------------------------
st.subheader("Face login (biometrics)")
st.write(
    "Enroll your face so you can sign in as an admin/teacher without typing a "
    "password. Password login always remains available as a fallback."
)

enrolled = count_staff_faces(user["id"])
model_ready, model_message = staff_model_status()
f1, f2, f3 = st.columns(3)
f1.metric("Enrolled photos", enrolled)
f2.metric("Minimum needed", STAFF_MIN_FACES)
f3.metric("Face model", "Ready" if model_ready else "Not trained")
st.caption(model_message)


def _pil_to_bgr(uploaded_file) -> np.ndarray:
    pil_image = Image.open(uploaded_file).convert("RGB")
    return cv2.cvtColor(np.array(pil_image), cv2.COLOR_RGB2BGR)


uploaded = st.camera_input("Add an enrollment photo", key="staff_face_enroll")
if uploaded is not None:
    frame = _pil_to_bgr(uploaded)
    crop, face_count, bbox = get_detector().detect_one_face(frame)
    if face_count == 1:
        st.image(crop, channels="BGR", caption="Face to enroll", width=180)
    else:
        st.warning("Show exactly one face in good light.")
    if st.button("Add this face photo", disabled=(face_count != 1)):
        try:
            save_staff_face(user["id"], crop)
            st.success("Enrollment photo saved and encrypted.")
            st.rerun()
        except Exception as exc:
            st.error(str(exc))

if enrolled < STAFF_MIN_FACES:
    st.info(
        f"Add {STAFF_MIN_FACES - enrolled} more photo(s), then train the face "
        "model and enable face login."
    )
else:
    if st.button("Train staff face model"):
        try:
            report = train_staff_model()
            set_face_login(user["id"], True, username=user["username"])
            st.success(
                f"Model trained from {report['images']} samples for "
                f"{report['accounts']} account(s). Face login enabled."
            )
            st.rerun()
        except Exception as exc:
            st.error(str(exc))

if security["face_login_enabled"]:
    st.success("Face login is ON for your account.")
    if st.button("Disable face login"):
        set_face_login(user["id"], False, username=user["username"])
        st.success("Face login disabled. Password login still works.")
        st.rerun()
else:
    st.info("Face login is OFF for your account.")
    if enrolled >= STAFF_MIN_FACES and model_ready:
        if st.button("Enable face login"):
            set_face_login(user["id"], True, username=user["username"])
            st.success("Face login enabled.")
            st.rerun()
    else:
        st.caption("Enroll enough photos and train the model to enable it.")

with st.expander("Enrolled photos and removal"):
    faces = [dict(r) for r in list_staff_faces(user["id"])]
    if faces:
        st.dataframe(faces, hide_index=True, width="stretch")
    else:
        st.caption("No enrollment photos yet.")
    if faces and st.button("Remove all enrolled face photos"):
        paths = delete_staff_faces(user["id"])
        removed = delete_staff_face_files(paths)
        st.success(
            f"Removed {removed} photo(s) and disabled face login for your account."
        )
        st.rerun()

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
