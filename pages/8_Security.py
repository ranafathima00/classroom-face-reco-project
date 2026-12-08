"""Security page (Phase 7).

- Enable or disable TOTP two-factor authentication for your own account.
- Enroll face and fingerprint / Windows Hello login for this account.
- See login attempts and suspicious-login alerts.
- Check encrypted biometric storage and migrate old photos.
- Admins can review the audit trail.
"""

import io
import secrets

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
    count_webauthn_credentials,
    delete_staff_faces,
    delete_webauthn_credentials,
    detect_tampering,
    disable_totp,
    enable_totp,
    forget_device,
    get_attendance_ledger,
    get_user_security,
    list_audit_log,
    list_db_changes,
    list_known_devices,
    list_login_attempts,
    list_staff_faces,
    list_webauthn_credentials,
    set_device_trusted,
    set_face_login,
    set_fingerprint_login,
    verify_totp,
    write_audit,
)
from permissions import can, permission_matrix, permissions_for
from staff_auth import (
    delete_staff_face_files,
    get_detector,
    save_staff_face,
    staff_model_status,
    train_staff_model,
)
from webauthn_auth import (
    begin_registration,
    finish_registration,
    widget as fingerprint_widget,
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
# Fingerprint / Windows Hello login (biometric)
# ---------------------------------------------------------------------------
st.subheader("Fingerprint login (Windows Hello)")
st.write(
    "Enroll this laptop's fingerprint reader so you can sign in as an "
    "admin/teacher without typing a password. Windows Hello asks for your "
    "fingerprint (or PIN if no fingerprint is set). Your password always works "
    "as a fallback."
)
st.caption(
    "Open this page at **http://localhost:8501** to enroll. Browsers block "
    "WebAuthn fingerprints on `127.0.0.1`."
)

notice = st.session_state.pop("fingerprint_notice", None)
if notice:
    kind, message = notice
    if kind == "error":
        st.error(message)
    else:
        st.success(message)

fingerprint_count = count_webauthn_credentials(user["id"])
g1, g2 = st.columns(2)
g1.metric("Enrolled fingerprints", fingerprint_count)
g2.metric("Fingerprint login", "ON" if security["fingerprint_enabled"] else "OFF")

pending_enroll = st.session_state.get("fingerprint_enroll_pending")
if not pending_enroll:
    if st.button("Enroll fingerprint", type="primary"):
        options_json, challenge = begin_registration(user)
        st.session_state["fingerprint_enroll_pending"] = {
            "nonce": secrets.token_hex(16),
            "challenge": challenge,
            "options": options_json,
        }
        st.rerun()
else:
    payload = fingerprint_widget(
        "register",
        pending_enroll["options"],
        pending_enroll["nonce"],
        key="fingerprint_enroll_widget",
    )
    if isinstance(payload, dict) and payload.get("nonce") == pending_enroll["nonce"]:
        st.session_state.pop("fingerprint_enroll_pending", None)
        try:
            finish_registration(user, payload, pending_enroll["challenge"])
            set_fingerprint_login(user["id"], True, username=user["username"])
            st.session_state["fingerprint_notice"] = (
                "success",
                "Fingerprint enrolled and fingerprint login enabled.",
            )
        except Exception as exc:
            st.session_state["fingerprint_notice"] = ("error", str(exc))
        st.rerun()
    if st.button("Cancel enrollment"):
        st.session_state.pop("fingerprint_enroll_pending", None)
        st.rerun()

if security["fingerprint_enabled"]:
    st.success("Fingerprint login is ON for your account.")
    if st.button("Disable fingerprint login"):
        set_fingerprint_login(user["id"], False, username=user["username"])
        st.session_state["fingerprint_notice"] = (
            "success",
            "Fingerprint login disabled. Password login still works.",
        )
        st.rerun()
else:
    st.info("Fingerprint login is OFF for your account.")
    if fingerprint_count:
        if st.button("Enable fingerprint login"):
            set_fingerprint_login(user["id"], True, username=user["username"])
            st.session_state["fingerprint_notice"] = (
                "success",
                "Fingerprint login enabled.",
            )
            st.rerun()
    else:
        st.caption("Enroll a fingerprint above to turn this on.")

with st.expander("Enrolled fingerprints and removal"):
    credential_rows = [dict(r) for r in list_webauthn_credentials(user["id"])]
    if credential_rows:
        display = [
            {
                "label": r["label"],
                "created_at": r["created_at"],
                "last_used_at": r["last_used_at"] or "-",
            }
            for r in credential_rows
        ]
        st.dataframe(display, hide_index=True, width="stretch")
    else:
        st.caption("No fingerprints enrolled yet.")
    if credential_rows and st.button("Remove all fingerprints"):
        removed = delete_webauthn_credentials(user["id"])
        st.session_state["fingerprint_notice"] = (
            "success",
            f"Removed {removed} fingerprint(s) and disabled fingerprint login.",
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
# Role-based access control
# ---------------------------------------------------------------------------
st.subheader("Role-based access control (RBAC)")
st.write(
    "Every sensitive action is checked against a named permission. This is the "
    "full matrix; your own role is highlighted in the caption below."
)
mine = permissions_for(user["role"])
st.caption(
    f"Your role **{user['role']}** has {len(mine)} permission(s): "
    + ", ".join(sorted(mine))
)
st.dataframe(permission_matrix(), hide_index=True, width="stretch")

st.divider()

# ---------------------------------------------------------------------------
# Unknown device login detection
# ---------------------------------------------------------------------------
st.subheader("Login devices")
st.write(
    "The first time an account signs in from a browser/device it is remembered. "
    "A later sign-in from a different device raises an **unknown device** alert "
    "for admins."
)
device_rows = [
    dict(row)
    for row in list_known_devices(
        user_id=None if is_admin else user["id"], limit=200
    )
]
if device_rows:
    display = [
        {
            "id": row["id"],
            "user": row.get("username") or row["user_id"],
            "device": (row["device_id"] or "")[:12],
            "ip": row["ip"],
            "trusted": "Yes" if row["trusted"] else "No",
            "first_seen": row["first_seen"],
            "last_seen": row["last_seen"],
        }
        for row in device_rows
    ]
    st.dataframe(display, hide_index=True, width="stretch")
    if can(user, "manage_devices"):
        labels = {
            f"#{row['id']} {row.get('username') or row['user_id']} "
            f"({(row['device_id'] or '')[:8]})": row
            for row in device_rows
        }
        choice = st.selectbox("Manage device", list(labels.keys()), key="device_choice")
        selected_device = labels[choice]
        d1, d2 = st.columns(2)
        if d1.button("Trust device"):
            set_device_trusted(selected_device["id"], True, username=user["username"])
            st.success("Device marked trusted.")
            st.rerun()
        if d2.button("Forget device"):
            forget_device(selected_device["id"], username=user["username"])
            st.success("Device removed. The next sign-in from it will alert again.")
            st.rerun()
    else:
        st.caption("Only an admin can trust or forget devices.")
else:
    st.caption("No login devices recorded yet.")

st.divider()

# ---------------------------------------------------------------------------
# Tamper-proof attendance logs and database-change alerts
# ---------------------------------------------------------------------------
st.subheader("Tamper-proof attendance logs")
st.write(
    "Every attendance decision is appended to a SHA-256 hash chain. Changing a "
    "stored record breaks the chain, so tampering is detectable even without a "
    "backup. Raw database changes are also recorded by triggers."
)
if can(user, "verify_integrity"):
    if st.button("Verify attendance integrity", type="primary"):
        result = detect_tampering(create_alert=True, username=user["username"])
        if result["ok"]:
            st.success(
                f"Integrity OK. {result['chain']['records']} hash-chain record(s) "
                f"verified. {result['changes_last_24h']} raw database change(s) "
                "logged in the last 24 hours."
            )
        else:
            st.error("Integrity problem detected:")
            for problem in result["problems"]:
                st.write(f"- {problem}")
        st.caption(f"Checked at {result['checked_at']}.")
else:
    st.caption("Only an admin can run the integrity check.")

if is_admin:
    with st.expander("Recent tamper-proof ledger records"):
        ledger = [dict(row) for row in get_attendance_ledger(limit=100)]
        if ledger:
            st.dataframe(
                [
                    {
                        "ledger_id": row["id"],
                        "time": row["created_at"],
                        "session": row["session_id"],
                        "student": row["name"] or row["student_id"],
                        "event": row["event"],
                        "status": row["status"],
                        "hash": (row["record_hash"] or "")[:16],
                        "prev": (row["prev_hash"] or "")[:16],
                    }
                    for row in ledger
                ],
                hide_index=True,
                width="stretch",
            )
        else:
            st.caption(
                "No ledger records yet. Mark attendance to start the hash chain."
            )
    with st.expander("Raw database change log (trigger evidence)"):
        changes = [dict(row) for row in list_db_changes(limit=100)]
        if changes:
            st.dataframe(changes, hide_index=True, width="stretch")
        else:
            st.caption("No database changes recorded yet.")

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
