"""Fingerprint / Windows Hello login for admin and teacher accounts.

This uses the Web Authentication (WebAuthn) standard with the device's
**platform authenticator**. On a laptop with a fingerprint reader, Windows
Hello asks for the fingerprint; if no fingerprint is enrolled, Windows Hello
PIN is used instead. Phones use Face ID / fingerprint.

The private key never leaves the device. We store only the public key and a
signature counter in `staff_webauthn_credentials`, and verify every login
assertion with the `webauthn` library.
"""

from __future__ import annotations

import os

import streamlit as st
import streamlit.components.v1 as components
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes
from webauthn.helpers.structs import (
    AuthenticatorAttachment,
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from config import BASE_DIR, WEBAUTHN_ORIGIN, WEBAUTHN_RP_ID, WEBAUTHN_RP_NAME
from database import (
    add_webauthn_credential,
    get_webauthn_credential,
    list_webauthn_credentials,
    update_webauthn_use,
)


class FingerprintError(Exception):
    """Friendly error shown in the UI."""


_COMPONENT_DIR = BASE_DIR / "components" / "webauthn"
_component = components.declare_component(
    "fingerprint_login", path=str(_COMPONENT_DIR)
)

_ALLOWED_RP_IDS = {WEBAUTHN_RP_ID, "localhost", "127.0.0.1"}
_ALLOWED_ORIGINS = {
    WEBAUTHN_ORIGIN,
    "http://localhost:8501",
    "http://127.0.0.1:8501",
}


def _rp_and_origin(payload: dict) -> tuple[str, str]:
    """Trust the browser host only when it is one of our known origins."""
    rp_id = (payload or {}).get("rp_host") or WEBAUTHN_RP_ID
    origin = (payload or {}).get("origin") or WEBAUTHN_ORIGIN
    if rp_id not in _ALLOWED_RP_IDS:
        rp_id = WEBAUTHN_RP_ID
    if origin not in _ALLOWED_ORIGINS:
        origin = WEBAUTHN_ORIGIN
    return rp_id, origin


def _new_challenge() -> bytes:
    return os.urandom(32)


def begin_registration(user) -> tuple[str, bytes]:
    """Return WebAuthn creation options (JSON) and the challenge to keep."""
    challenge = _new_challenge()
    existing = list_webauthn_credentials(user["id"])
    exclude = [
        PublicKeyCredentialDescriptor(id=base64url_to_bytes(row["credential_id"]))
        for row in existing
    ]
    options = generate_registration_options(
        rp_id=WEBAUTHN_RP_ID,
        rp_name=WEBAUTHN_RP_NAME,
        user_id=str(user["id"]).encode("utf-8"),
        user_name=user["username"],
        user_display_name=user["username"],
        challenge=challenge,
        authenticator_selection=AuthenticatorSelectionCriteria(
            authenticator_attachment=AuthenticatorAttachment.PLATFORM,
            user_verification=UserVerificationRequirement.REQUIRED,
            resident_key=ResidentKeyRequirement.DISCOURAGED,
        ),
        exclude_credentials=exclude or None,
    )
    return options_to_json(options), challenge


def finish_registration(user, payload: dict, challenge: bytes) -> str:
    """Verify the enrollment and save the credential. Returns the credential id."""
    if not payload.get("ok"):
        raise FingerprintError(payload.get("error") or "Fingerprint enrollment failed.")
    rp_id, origin = _rp_and_origin(payload)
    try:
        verified = verify_registration_response(
            credential=payload["credential"],
            expected_challenge=challenge,
            expected_rp_id=rp_id,
            expected_origin=origin,
            require_user_presence=True,
            require_user_verification=True,
        )
    except Exception as exc:
        raise FingerprintError(f"Could not verify the fingerprint: {exc}") from exc

    from webauthn.helpers import bytes_to_base64url

    credential_id = bytes_to_base64url(verified.credential_id)
    if get_webauthn_credential(credential_id) is not None:
        raise FingerprintError("This fingerprint is already enrolled.")
    add_webauthn_credential(
        user["id"],
        credential_id,
        verified.credential_public_key,
        verified.sign_count,
        label="Windows Hello",
    )
    return credential_id


def begin_authentication(user) -> tuple[str, bytes] | None:
    """Return WebAuthn request options (JSON) and challenge, or None."""
    credentials = list_webauthn_credentials(user["id"])
    if not credentials:
        return None
    challenge = _new_challenge()
    options = generate_authentication_options(
        rp_id=WEBAUTHN_RP_ID,
        challenge=challenge,
        allow_credentials=[
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(row["credential_id"]))
            for row in credentials
        ],
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return options_to_json(options), challenge


def finish_authentication(payload: dict, challenge: bytes) -> dict:
    """Verify a login assertion. Returns the matched credential row."""
    if not payload.get("ok"):
        raise FingerprintError(payload.get("error") or "Fingerprint login failed.")
    credential = payload.get("credential") or {}
    stored = get_webauthn_credential(credential.get("id", ""))
    if stored is None:
        raise FingerprintError("This fingerprint is not enrolled in the system.")
    rp_id, origin = _rp_and_origin(payload)
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id,
            expected_origin=origin,
            credential_public_key=stored["public_key"],
            credential_current_sign_count=stored["sign_count"],
            require_user_verification=True,
        )
    except Exception as exc:
        raise FingerprintError(
            "Fingerprint did not match. Try again or use your password."
        ) from exc
    update_webauthn_use(stored["credential_id"], verified.new_sign_count)
    return dict(stored)


def widget(mode: str, options_json: str, nonce: str, key: str):
    """Render the fingerprint button and return the device response (or None)."""
    return _component(
        mode=mode,
        options=options_json,
        nonce=nonce,
        key=key,
        default=None,
    )
