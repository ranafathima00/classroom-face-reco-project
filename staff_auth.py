"""Face login (biometric) for admin and teacher accounts.

This is separate from student attendance recognition:
- Students have their own attendance model (`recognition.py`).
- Staff have a small LBPH model that maps a face to a login account.

Enrollment photos are encrypted at rest with the same Fernet key used for
student photos. Face login is optional and always has password fallback.
"""

import json
import uuid
from datetime import datetime

import cv2
import numpy as np

from biometrics import encrypt_face_files, load_face_image
from config import (
    STAFF_FACE_CONFIDENCE_MAX,
    STAFF_FACE_DIR,
    STAFF_LABELS_PATH,
    STAFF_MODEL_PATH,
    absolute_from_relative,
    relative_to_base,
)
from database import add_staff_face, db_connection
from face_capture import FaceCapture
from recognition import _augment, _prepare_gray


class FaceLoginError(Exception):
    """Friendly error shown on the login/security pages."""


_DETECTOR = None


def get_detector() -> FaceCapture:
    global _DETECTOR
    if _DETECTOR is None:
        _DETECTOR = FaceCapture()
    return _DETECTOR


def save_staff_face(user_id: int, crop) -> str:
    """Save and encrypt one enrollment crop. Returns the relative path."""
    folder = STAFF_FACE_DIR / f"user_{user_id}"
    folder.mkdir(parents=True, exist_ok=True)
    filename = f"staff_{user_id}_{uuid.uuid4().hex[:10]}.jpg"
    path = folder / filename
    if not cv2.imwrite(str(path), crop):
        raise FaceLoginError("Could not save the face photo.")
    encrypt_face_files([path])
    relative = relative_to_base(path)
    add_staff_face(user_id, relative)
    return relative


def delete_staff_face_files(relative_paths) -> int:
    removed = 0
    for relative in relative_paths:
        try:
            absolute_from_relative(relative).unlink(missing_ok=True)
            removed += 1
        except OSError:
            pass
    return removed


def staff_model_status() -> tuple[bool, str]:
    if not STAFF_MODEL_PATH.exists() or not STAFF_LABELS_PATH.exists():
        return False, "No staff face model yet. Enroll faces and train it."
    try:
        meta = json.loads(STAFF_LABELS_PATH.read_text(encoding="utf-8"))
        return True, f"Staff face model ready with {len(meta.get('labels', {}))} account(s)."
    except Exception:
        return False, "Staff face model files are damaged. Please retrain."


def train_staff_model() -> dict:
    """Train one LBPH model for every staff account with enrolled faces."""
    if not hasattr(cv2, "face") or not hasattr(cv2.face, "LBPHFaceRecognizer_create"):
        raise FaceLoginError(
            "LBPH is not available. Install opencv-contrib-python."
        )

    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT u.id, u.username, u.role, f.file_path
            FROM staff_face_images f
            JOIN users u ON u.id = f.user_id
            WHERE u.role IN ('admin', 'teacher')
            ORDER BY u.id, f.id
            """
        ).fetchall()

    if not rows:
        raise FaceLoginError("No staff face photos enrolled yet.")

    images = []
    labels = []
    accounts = {}
    missing = []
    for row in rows:
        path = absolute_from_relative(row["file_path"])
        image = load_face_image(path)
        if image is None:
            missing.append(f"{row['username']}: {row['file_path']}")
            continue
        prepared = _prepare_gray(image)
        for variant in _augment(prepared):
            images.append(variant)
            labels.append(row["id"])
        accounts[row["id"]] = {
            "user_id": row["id"],
            "username": row["username"],
            "role": row["role"],
        }

    if not images:
        raise FaceLoginError("Enrolled staff photos could not be read. Re-enroll.")

    model = cv2.face.LBPHFaceRecognizer_create()
    model.train(images, np.array(labels, dtype=np.int32))
    STAFF_MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    model.save(str(STAFF_MODEL_PATH))

    meta = {
        "backend": "LBPH",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "threshold": STAFF_FACE_CONFIDENCE_MAX,
        "labels": {str(k): v for k, v in accounts.items()},
    }
    STAFF_LABELS_PATH.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {"images": len(images), "accounts": len(accounts), "missing": missing}


def recognize_staff_frame(frame) -> dict:
    """Match one face to an admin/teacher account.

    Returns a dict with known, username, role, confidence and reason.
    """
    if not STAFF_MODEL_PATH.exists() or not STAFF_LABELS_PATH.exists():
        raise FaceLoginError(
            "Face login is not set up yet. Sign in with your password and enroll "
            "your face on the Security page."
        )

    faces = get_detector().detect_faces(frame)
    if len(faces) == 0:
        return {"known": False, "reason": "No face detected. Look at the camera."}
    if len(faces) > 1:
        return {"known": False, "reason": "Only one face should be in the frame."}

    crop, bbox = faces[0]
    model = cv2.face.LBPHFaceRecognizer_create()
    model.read(str(STAFF_MODEL_PATH))
    try:
        meta = json.loads(STAFF_LABELS_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        raise FaceLoginError(f"Could not read staff face labels: {exc}") from exc

    label, confidence = model.predict(_prepare_gray(crop))
    account = meta.get("labels", {}).get(str(label))
    threshold = float(meta.get("threshold", STAFF_FACE_CONFIDENCE_MAX))
    known = account is not None and float(confidence) <= threshold
    return {
        "known": known,
        "user_id": account["user_id"] if account else None,
        "username": account["username"] if account else None,
        "role": account["role"] if account else None,
        "confidence": round(float(confidence), 1),
        "bbox": bbox,
        "reason": (
            "Face matched."
            if known
            else "Face not recognised. Try better light or sign in with a password."
        ),
    }
