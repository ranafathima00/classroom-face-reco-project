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

from config import (
    LBPH_CONFIDENCE_MAX,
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

    for row in rows:
        path = absolute_from_relative(row["file_path"])
        if not path.exists():
            missing.append(f"{row['roll_number']}: {row['file_path']}")
            continue

        image = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if image is None:
            missing.append(f"{row['roll_number']}: unreadable {path.name}")
            continue

        images.append(_prepare_gray(image))
        labels.append(row["id"])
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


def recognize_frame(frame):
    """Recognise all faces in one BGR frame.

    Returns a list of result dicts:
      known, name, roll_number, class_name, confidence, bbox
    """
    model, meta = _load_model_and_meta()
    threshold = float(meta.get("threshold", LBPH_CONFIDENCE_MAX))
    labels = meta.get("labels", {})

    results = []
    for crop, bbox in get_detector().detect_faces(frame):
        label, confidence = model.predict(_prepare_gray(crop))
        student = labels.get(str(label))

        if student is None or confidence > threshold:
            results.append(
                {
                    "known": False,
                    "label": "Unknown",
                    "name": "Unknown",
                    "roll_number": "-",
                    "class_name": "-",
                    "confidence": round(float(confidence), 1),
                    "bbox": bbox,
                }
            )
        else:
            results.append(
                {
                    "known": True,
                    "label": student["name"],
                    "name": student["name"],
                    "roll_number": student["roll_number"],
                    "class_name": student["class_name"],
                    "confidence": round(float(confidence), 1),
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
        text = f"{result['label']} ({result['confidence']:.0f})"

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
