"""Encrypted biometric storage (Phase 7).

Face photos are biometric data, so they are encrypted at rest with Fernet
(AES-128-CBC + HMAC). The key lives in ``data/face_key.key`` and is created on
first use.

Why this is safe for the demo:
- ``cv2.imread`` cannot open an encrypted file, so every reader in this project
  goes through ``load_face_image`` instead.
- Old plaintext photos still work: ``read_face_bytes`` detects a plain image and
  returns it unchanged, so existing students never break.
- ``encrypt_existing_faces`` migrates an old gallery in place.

Delete both ``data/faces`` and ``data/face_key.key`` to destroy the gallery.
"""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np

from config import ENCRYPT_BIOMETRICS, FACE_DIR, FACE_KEY_PATH

# A Fernet token is URL-safe base64 that always starts with this prefix.
_FERNET_PREFIX = b"gAAAAA"


def _load_key() -> bytes:
    """Return the Fernet key, creating it on first use."""
    FACE_KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
    if FACE_KEY_PATH.exists():
        return FACE_KEY_PATH.read_bytes().strip()

    from cryptography.fernet import Fernet

    key = Fernet.generate_key()
    FACE_KEY_PATH.write_bytes(key)
    try:
        # Best effort on Windows: hide the key from other users where possible.
        os.chmod(FACE_KEY_PATH, 0o600)
    except OSError:
        pass
    return key


def _fernet():
    from cryptography.fernet import Fernet

    return Fernet(_load_key())


def is_encrypted_bytes(data: bytes) -> bool:
    return data.startswith(_FERNET_PREFIX)


def is_encrypted(path: Path) -> bool:
    try:
        with open(path, "rb") as handle:
            return is_encrypted_bytes(handle.read(len(_FERNET_PREFIX)))
    except OSError:
        return False


def encrypt_bytes(data: bytes) -> bytes:
    return _fernet().encrypt(data)


def decrypt_bytes(data: bytes) -> bytes:
    return _fernet().decrypt(data)


def encrypt_file(path: Path) -> bool:
    """Encrypt one photo in place. Returns True if it changed."""
    path = Path(path)
    if not path.exists() or is_encrypted(path):
        return False
    raw = path.read_bytes()
    if is_encrypted_bytes(raw):
        return False
    path.write_bytes(encrypt_bytes(raw))
    return True


def decrypt_file(path: Path) -> bool:
    """Decrypt one photo in place (used by the recovery tool)."""
    path = Path(path)
    if not path.exists() or not is_encrypted(path):
        return False
    path.write_bytes(decrypt_bytes(path.read_bytes()))
    return True


def encrypt_face_files(paths) -> int:
    """Encrypt a list of saved photo paths. Returns how many were changed."""
    if not ENCRYPT_BIOMETRICS:
        return 0
    changed = 0
    for path in paths:
        try:
            if encrypt_file(Path(path)):
                changed += 1
        except Exception:
            # Never fail a registration because encryption hiccuped.
            continue
    return changed


def encrypt_existing_faces() -> dict:
    """Migrate every plaintext photo under data/faces to encrypted form."""
    if not FACE_DIR.exists():
        return {"checked": 0, "encrypted": 0, "failed": 0}
    checked = encrypted = failed = 0
    for path in FACE_DIR.rglob("*.jpg"):
        checked += 1
        try:
            if encrypt_file(path):
                encrypted += 1
        except Exception:
            failed += 1
    return {"checked": checked, "encrypted": encrypted, "failed": failed}


def read_face_bytes(path: Path) -> bytes:
    """Read a photo, decrypting it when needed. Plain photos pass through."""
    raw = Path(path).read_bytes()
    if is_encrypted_bytes(raw):
        return decrypt_bytes(raw)
    return raw


def load_face_image(path: Path):
    """Read a (possibly encrypted) photo as a BGR OpenCV image."""
    try:
        raw = read_face_bytes(path)
    except Exception:
        return None
    buffer = np.frombuffer(raw, dtype=np.uint8)
    if buffer.size == 0:
        return None
    return cv2.imdecode(buffer, cv2.IMREAD_COLOR)


def encryption_status() -> dict:
    """Summary used by the Security page."""
    enabled = bool(ENCRYPT_BIOMETRICS) and FACE_KEY_PATH.exists()
    total = encrypted = 0
    if FACE_DIR.exists():
        for path in FACE_DIR.rglob("*.jpg"):
            total += 1
            if is_encrypted(path):
                encrypted += 1
    return {
        "enabled": enabled,
        "key_exists": FACE_KEY_PATH.exists(),
        "key_path": FACE_KEY_PATH,
        "photos": total,
        "encrypted": encrypted,
        "plaintext": total - encrypted,
    }
