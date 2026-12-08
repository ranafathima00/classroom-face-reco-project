"""Phase 2 recognition engine.

face_recognition could not be installed here because dlib has no wheel for
Python 3.13 on Windows and needs Visual C++ to build. So this project uses the
OpenCV LBPH fallback, which works on a normal CPU laptop.

LBPH notes for beginners:
- It learns from the 5-10 crops saved during registration.
- `predict()` returns a confidence number: LOWER is better.
- Anything above config.LBPH_CONFIDENCE_MAX is shown as "Unknown".
"""

import json
from datetime import datetime

import cv2
import numpy as np

from biometrics import load_face_image
from config import (
    LBPH_CONFIDENCE_MAX,
    LBPH_MARGIN,
    LABELS_PATH,
    MODEL_PATH,
    absolute_from_relative,
)
from database import db_connection
from face_capture import FaceCapture


class RecognitionError(Exception):
    """Friendly error shown in the UI when the model is missing/broken."""


_DETECTOR = None


def backend_name() -> str:
    return "OpenCV LBPH (CPU fallback)"


def get_detector() -> FaceCapture:
    """Reuse one face detector instead of loading Haar cascade every call."""
    global _DETECTOR
    if _DETECTOR is None:
        _DETECTOR = FaceCapture()
    return _DETECTOR


def ensure_lbph_available() -> None:
    if not hasattr(cv2, "face") or not hasattr(cv2.face, "LBPHFaceRecognizer_create"):
        raise RecognitionError(
            "LBPH is not available. Install opencv-contrib-python:\n"
            "pip uninstall -y opencv-python\n"
            "pip install opencv-contrib-python"
        )


def _prepare_gray(image) -> np.ndarray:
    """Resize + equalise light so all training/test crops match."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    gray = cv2.resize(gray, (200, 200), interpolation=cv2.INTER_AREA)
    return cv2.equalizeHist(gray)


def _augment(gray: np.ndarray):
    """Make the model more tolerant of pose and light changes.

    One registration photo becomes four slightly different training samples:
    normal, mirrored, a little brighter, and a little darker.
    """
    return [
        gray,
        cv2.flip(gray, 1),
        cv2.convertScaleAbs(gray, alpha=1.15, beta=10),
        cv2.convertScaleAbs(gray, alpha=0.85, beta=-10),
    ]


def model_status() -> tuple[bool, str]:
    if not MODEL_PATH.exists() or not LABELS_PATH.exists():
        return False, "Model not trained yet. Click 'Build / refresh model'."
    try:
        meta = json.loads(LABELS_PATH.read_text(encoding="utf-8"))
        count = len(meta.get("labels", {}))
        return True, f"Model ready with {count} recognised student(s)."
    except Exception:
        return False, "Model files are damaged. Please rebuild."


def train_model() -> dict:
    """Train LBPH from all registered face images.

    Returns a report dict with counts and any students whose files are missing.
    """
    ensure_lbph_available()

    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT s.id, s.name, s.roll_number, s.class_name, f.file_path
            FROM face_images f
            JOIN students s ON s.id = f.student_id
            ORDER BY s.id, f.id
            """
        ).fetchall()

    images = []
    labels = []
    usable_student_ids = set()
    missing = []
    photo_count = 0

    for row in rows:
        path = absolute_from_relative(row["file_path"])
        if not path.exists():
            missing.append(f"{row['roll_number']}: {row['file_path']}")
            continue

        image = load_face_image(path)
        if image is None:
            missing.append(f"{row['roll_number']}: unreadable {path.name}")
            continue

        prepared = _prepare_gray(image)
        for variant in _augment(prepared):
            images.append(variant)
            labels.append(row["id"])
        photo_count += 1
        usable_student_ids.add(row["id"])

    if not images:
        raise RecognitionError(
            "No usable face images found. Register students with photos first "
            "(or re-register students whose files were deleted)."
        )

    model = cv2.face.LBPHFaceRecognizer_create()
    model.train(images, np.array(labels, dtype=np.int32))

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    model.save(str(MODEL_PATH))

    labels_meta = {}
    with db_connection() as conn:
        for student_id in sorted(usable_student_ids):
            student = conn.execute(
                "SELECT id, name, roll_number, class_name FROM students WHERE id = ?",
                (student_id,),
            ).fetchone()
            if student is not None:
                labels_meta[str(student["id"])] = {
                    "id": student["id"],
                    "name": student["name"],
                    "roll_number": student["roll_number"],
                    "class_name": student["class_name"],
                }

    meta = {
        "backend": "LBPH",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "threshold": LBPH_CONFIDENCE_MAX,
        "labels": labels_meta,
    }
    LABELS_PATH.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    return {
        "trained_images": len(images),
        "photos": photo_count,
        "students": len(labels_meta),
        "missing": missing,
    }


_MODEL_CACHE = {"mtime": None, "model": None, "meta": None}


def _load_model_and_meta():
    """Load model once and reuse it until the model file changes."""
    ensure_lbph_available()

    if not MODEL_PATH.exists() or not LABELS_PATH.exists():
        raise RecognitionError("Model not trained yet. Click 'Build / refresh model'.")

    mtime = (MODEL_PATH.stat().st_mtime_ns, LABELS_PATH.stat().st_mtime_ns)
    if _MODEL_CACHE["mtime"] == mtime and _MODEL_CACHE["model"] is not None:
        return _MODEL_CACHE["model"], _MODEL_CACHE["meta"]

    model = cv2.face.LBPHFaceRecognizer_create()
    model.read(str(MODEL_PATH))

    try:
        meta = json.loads(LABELS_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RecognitionError(f"Could not read label file: {exc}") from exc

    _MODEL_CACHE.update({"mtime": mtime, "model": model, "meta": meta})
    return model, meta


_STUDENT_MODELS = {"mtime": None, "models": None}


def _load_student_models():
    """One model per student, used to compare the best and second-best match.

    If two students match a face almost equally well, we show "Unknown"
    instead of confidently showing the wrong name.
    """
    _, meta = _load_model_and_meta()
    mtime = (MODEL_PATH.stat().st_mtime_ns, LABELS_PATH.stat().st_mtime_ns)
    if _STUDENT_MODELS["mtime"] == mtime and _STUDENT_MODELS["models"] is not None:
        return _STUDENT_MODELS["models"]

    labels = meta.get("labels", {})
    models = {}
    with db_connection() as conn:
        for student_id in labels:
            rows = conn.execute(
                "SELECT file_path FROM face_images WHERE student_id = ?",
                (int(student_id),),
            ).fetchall()

            samples = []
            for row in rows:
                path = absolute_from_relative(row["file_path"])
                image = load_face_image(path)
                if image is None:
                    continue
                samples.extend(_augment(_prepare_gray(image)))

            if not samples:
                continue

            model = cv2.face.LBPHFaceRecognizer_create()
            model.train(samples, np.zeros(len(samples), dtype=np.int32))
            models[int(student_id)] = model

    _STUDENT_MODELS.update({"mtime": mtime, "models": models})
    return models


def recognize_frame(frame):
    """Recognise all faces in one BGR frame.

    Returns a list of result dicts:
      known, ambiguous, name, roll_number, class_name, confidence, bbox
    """
    model, meta = _load_model_and_meta()
    student_models = _load_student_models()
    threshold = float(LBPH_CONFIDENCE_MAX)
    margin = float(LBPH_MARGIN)
    labels = meta.get("labels", {})

    results = []
    for crop, bbox in get_detector().detect_faces(frame):
        prepared = _prepare_gray(crop)
        label, confidence = model.predict(prepared)
        student = labels.get(str(label))
        ambiguous = False

        # Compare every student's own model and reject near-ties.
        if student_models:
            scores = sorted(
                (float(m.predict(prepared)[1]), student_id)
                for student_id, m in student_models.items()
            )
            best_confidence, best_id = scores[0]
            confidence = best_confidence
            student = labels.get(str(best_id))
            if len(scores) > 1 and (scores[1][0] - best_confidence) < margin:
                ambiguous = True

        known = student is not None and confidence <= threshold and not ambiguous

        if student is None:
            reason = "no registered student matched"
        elif ambiguous:
            reason = "ambiguous match (two students looked almost identical)"
        elif confidence > threshold:
            reason = (
                f"confidence {confidence:.0f} is worse than the "
                f"threshold {threshold:.0f}"
            )
        else:
            reason = "accepted"

        if known:
            explanation = (
                f"Face matched {student['name']} ({student['roll_number']}) with "
                f"confidence {confidence:.0f}, which is within the threshold of "
                f"{threshold:.0f} and clearly ahead of the next best match."
            )
        elif ambiguous:
            explanation = (
                "Rejected because two different students matched almost equally "
                "well. The system refuses to guess a name."
            )
        elif student is not None:
            explanation = (
                f"Rejected because confidence {confidence:.0f} is above the "
                f"threshold {threshold:.0f}. Improve lighting or re-register photos."
            )
        else:
            explanation = (
                "Rejected because the face did not match any registered student."
            )

        if not known:
            results.append(
                {
                    "known": False,
                    "ambiguous": ambiguous,
                    "label": "Unknown",
                    "name": "Unknown",
                    "roll_number": "-",
                    "class_name": "-",
                    "confidence": round(float(confidence), 1),
                    "threshold": round(float(threshold), 1),
                    "reason": reason,
                    "explanation": explanation,
                    "student_id": student["id"] if student is not None else None,
                    "bbox": bbox,
                }
            )
        else:
            results.append(
                {
                    "known": True,
                    "ambiguous": False,
                    "label": student["name"],
                    "name": student["name"],
                    "roll_number": student["roll_number"],
                    "class_name": student["class_name"],
                    "confidence": round(float(confidence), 1),
                    "threshold": round(float(threshold), 1),
                    "reason": reason,
                    "explanation": explanation,
                    "student_id": student["id"],
                    "bbox": bbox,
                }
            )

    return results


def draw_results(frame, results):
    """Draw green/red boxes and names onto a copy of the frame."""
    display = frame.copy()

    for result in results:
        x1, y1, x2, y2 = result["bbox"]
        colour = (0, 220, 0) if result["known"] else (0, 0, 255)
        text = f"{result['label']} ({result['confidence']:.0f}{'?' if result.get('ambiguous') else ''})"

        cv2.rectangle(display, (x1, y1), (x2, y2), colour, 2)
        cv2.rectangle(display, (x1, y1 - 30), (x2, y1), colour, cv2.FILLED)
        cv2.putText(
            display,
            text,
            (x1 + 5, y1 - 8),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )

    return display
