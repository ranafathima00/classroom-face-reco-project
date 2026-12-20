"""Local face recognition engine (OpenCV LBPH).

face_recognition could not be installed here because dlib has no wheel for
Python 3.13 on Windows and needs Visual C++ to build. So this project uses the
OpenCV LBPH fallback, which works on a normal CPU laptop.

The model is built automatically. `ensure_model()` trains it when the stored
model is missing or out of date, so recognition pages no longer need a separate
"build model" step.

LBPH notes for beginners:
- It learns from the 5-10 crops saved during registration.
- `predict()` returns a confidence number: LOWER is better.
- Anything above config.LBPH_CONFIDENCE_MAX is shown as "Unknown".
"""

import hashlib
import json
from datetime import datetime

import cv2
import numpy as np

from biometrics import load_face_image
from config import (
    LBPH_CONFIDENCE_MAX,
    LBPH_MARGIN,
    LBPH_STRONG_MARGIN,
    LBPH_STRONG_MATCH,
    LABELS_PATH,
    MODEL_PATH,
    absolute_from_relative,
)
from database import db_connection
from face_capture import FaceCapture


class RecognitionError(Exception):
    """Friendly error shown in the UI when the model is missing/broken."""


_DETECTOR = None

# Bump this whenever the training pipeline changes (augmentation, preprocessing,
# model type). It is mixed into ``_face_signature`` so an existing model is
# rebuilt automatically instead of silently keeping old training behaviour.
AUGMENTATION_VERSION = "2"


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
    """Make the model tolerate real webcam conditions.

    LBPH is very sensitive to small changes, so each registration photo is
    expanded into several training samples that mimic a live laptop camera:

    * mirror (front camera flips the scene)
    * brighter / darker lighting
    * small in-plane rotations (head tilt)
    * small zoom in/out (student leans towards/away from the camera)
    * slight blur (focus hunting)
    * mild sensor noise (cheap webcams in low light)

    The noise is drawn from a fixed seed so a given photo always produces the
    same samples. That keeps training reproducible and lets ``_face_signature``
    stay stable between runs.
    """
    out = [
        gray,
        cv2.flip(gray, 1),
        cv2.convertScaleAbs(gray, alpha=1.15, beta=10),
        cv2.convertScaleAbs(gray, alpha=0.85, beta=-10),
    ]

    height, width = gray.shape[:2]
    centre = (width / 2.0, height / 2.0)

    # Head tilt: small rotations either way.
    for angle in (-8.0, 8.0):
        matrix = cv2.getRotationMatrix2D(centre, angle, 1.0)
        out.append(
            cv2.warpAffine(
                gray, matrix, (width, height), borderMode=cv2.BORDER_REPLICATE
            )
        )

    # Leaning towards / away from the camera: small zoom.
    for scale in (0.90, 1.10):
        matrix = cv2.getRotationMatrix2D(centre, 0.0, scale)
        out.append(
            cv2.warpAffine(
                gray, matrix, (width, height), borderMode=cv2.BORDER_REPLICATE
            )
        )

    # Slight out-of-focus blur.
    out.append(cv2.GaussianBlur(gray, (3, 3), 0))

    # Mild, fixed-seed sensor noise.
    rng = np.random.default_rng(12345)
    noise = rng.normal(0.0, 8.0, gray.shape)
    out.append(np.clip(gray.astype(np.int16) + noise, 0, 255).astype(np.uint8))

    return out


def model_status() -> tuple[bool, str]:
    if not MODEL_PATH.exists() or not LABELS_PATH.exists():
        return False, (
            "Model not built yet. It is created automatically when you open a "
            "recognition page after registering students."
        )
    try:
        meta = json.loads(LABELS_PATH.read_text(encoding="utf-8"))
        count = len(meta.get("labels", {}))
        return True, f"Model ready with {count} recognised student(s)."
    except Exception:
        return False, "Model files are damaged. They will be rebuilt automatically."


def _face_signature() -> str:
    """Fingerprint the registered face files so the model can detect changes."""
    with db_connection() as conn:
        rows = conn.execute(
            "SELECT id, file_path FROM face_images ORDER BY id"
        ).fetchall()

    digest = hashlib.sha256()
    digest.update(f"augmentation-{AUGMENTATION_VERSION}".encode("utf-8"))
    for row in rows:
        path = absolute_from_relative(row["file_path"])
        digest.update(str(row["id"]).encode("utf-8"))
        digest.update(str(row["file_path"]).encode("utf-8"))
        try:
            stat = path.stat()
        except OSError:
            digest.update(b"missing")
        else:
            digest.update(str(stat.st_size).encode("utf-8"))
            digest.update(str(stat.st_mtime_ns).encode("utf-8"))
    return digest.hexdigest()


def _face_image_count() -> int:
    with db_connection() as conn:
        row = conn.execute("SELECT COUNT(*) AS total FROM face_images").fetchone()
    return int(row["total"]) if row is not None else 0


def reset_model() -> None:
    """Remove the stored model so deleted biometrics are never recognised."""
    for path in (MODEL_PATH, LABELS_PATH):
        try:
            path.unlink()
        except FileNotFoundError:
            continue
    _MODEL_CACHE.update({"mtime": None, "model": None, "meta": None})
    _STUDENT_MODELS.update({"mtime": None, "models": None})


def ensure_model(force: bool = False) -> tuple[bool, str]:
    """Build the model when it is missing or the registered photos changed.

    Returns ``(ready, message)``. This is safe to call on every recognition
    page load: an up-to-date model is reused without retraining.
    """
    try:
        ensure_lbph_available()
    except RecognitionError as exc:
        return False, str(exc)

    if not force and MODEL_PATH.exists() and LABELS_PATH.exists():
        try:
            meta = json.loads(LABELS_PATH.read_text(encoding="utf-8"))
            if meta.get("signature") and meta["signature"] == _face_signature():
                count = len(meta.get("labels", {}))
                return True, f"Model ready with {count} recognised student(s)."
        except Exception:
            pass

    try:
        report = train_model()
    except RecognitionError as exc:
        if _face_image_count() == 0:
            reset_model()
        return False, str(exc)
    except Exception as exc:
        return False, f"Could not build the recognition model: {exc}"

    return True, (
        f"Recognition model built from {report['photos']} photo(s) for "
        f"{report['students']} student(s)."
    )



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
        "signature": _face_signature(),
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
        raise RecognitionError(
            "Model not built yet. Register students and open a recognition "
            "page; the model builds automatically."
        )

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


def classify_match(
    best_confidence: float,
    second_confidence: float | None,
    *,
    threshold: float,
    margin: float,
    strong_match: float,
    strong_margin: float = 0.0,
) -> dict:
    """Decide whether one face is a confident, unambiguous match.

    This is the single place that encodes the recognition rules, so the live
    pages and the tests share exactly the same behaviour.

    Rules (in order):

    1. Threshold — anything worse than ``threshold`` is ``Unknown``. This keeps
       genuinely unknown people from being given a student's name.
    2. Strong-match bypass — if the winning confidence is at or below
       ``strong_match`` AND it beats the runner-up by at least ``strong_margin``,
       the face is accepted without needing the larger ``margin``. Live frames
       leave a nearby second place, so demanding the full margin here would
       throw away correct names. The small separation floor still rejects a
       near-perfect tie such as 49.0 vs 49.4.
    3. Ambiguity margin — the best student must beat the second-best by at
       least ``margin`` points. If two students look almost identical we refuse
       to guess.

    Returns a dict with ``known``, ``ambiguous`` and a human ``reason``.
    """
    if best_confidence > threshold:
        return {
            "known": False,
            "ambiguous": False,
            "reason": (
                f"confidence {best_confidence:.0f} is worse than the "
                f"threshold {threshold:.0f}"
            ),
        }

    gap = None
    if second_confidence is not None:
        gap = second_confidence - best_confidence

    if best_confidence <= strong_match and (gap is None or gap >= strong_margin):
        return {
            "known": True,
            "ambiguous": False,
            "reason": "accepted (strong match)",
        }

    if gap is not None and gap < margin:
        return {
            "known": False,
            "ambiguous": True,
            "reason": "ambiguous match (two students looked almost identical)",
        }

    return {"known": True, "ambiguous": False, "reason": "accepted"}


def summarize_scan(results: list[dict]) -> dict:
    """Return clear UI-facing scan status.

    States (separate on purpose):
    - no_face: no face detected at all.
    - confident_match: at least one confident enrolled-student match.
    - not_enrolled: face detected but did not confidently match an enrolled student.
    - ambiguous_or_low_confidence: face detected but match is ambiguous/too weak.
    - multiple_faces: more than one face detected (attendance should not guess).
    """
    total = len(results)
    confident = [r for r in results if r.get("status") == "confident_match" or r.get("known")]
    ambiguous = [r for r in results if r.get("status") == "ambiguous_low_confidence" or (r.get("ambiguous") and not r.get("known"))]
    not_enrolled = [r for r in results if not r.get("known") and r not in ambiguous]
    if total == 0:
        return {
            "state": "no_face",
            "message": "No face detected. No student name is shown and attendance is not recorded.",
            "can_mark": False,
        }
    if total > 1:
        return {
            "state": "multiple_faces",
            "message": "Multiple faces detected. Show one face at a time so the system does not mark the wrong student.",
            "can_mark": False,
        }
    if confident:
        r = confident[0]
        return {
            "state": "confident_match",
            "message": f"Confident match: {r.get('name')} ({r.get('roll_number')}).",
            "can_mark": True,
        }
    if ambiguous:
        r = ambiguous[0]
        return {
            "state": "ambiguous_or_low_confidence",
            "message": f"Face detected but match is ambiguous or low-confidence. Not marked. Reason: {r.get('reason','unknown')}.",
            "can_mark": False,
        }
    r = not_enrolled[0] if not_enrolled else results[0]
    return {
        "state": "not_enrolled",
        "message": f"Face detected but not enrolled / not a confident match. Not marked. Reason: {r.get('reason','unknown')}.",
        "can_mark": False,
    }


def resolve_duplicate_faces(matches: list[dict]) -> list[dict]:
    """Stop one student from being assigned to two faces in the same frame.

    A person cannot appear twice in one photo, so if two detected faces both
    resolve to the same student we keep the more confident one (lower LBPH
    confidence) and demote the other face to ``Unknown``.
    """
    best_by_student: dict[int, int] = {}
    for index, match in enumerate(matches):
        if not match.get("known"):
            continue
        student_id = match.get("student_id")
        if student_id is None:
            continue
        incumbent = best_by_student.get(student_id)
        if incumbent is None or (
            match["confidence"] < matches[incumbent]["confidence"]
        ):
            best_by_student[student_id] = index

    keep = set(best_by_student.values())
    for index, match in enumerate(matches):
        if match.get("known") and index not in keep:
            student_id = match.get("student_id")
            match.update(
                {
                    "known": False,
                    "ambiguous": False,
                    "label": "Unknown",
                    "name": "Unknown",
                    "roll_number": "-",
                    "class_name": "-",
                    "reason": (
                        "duplicate match (the same student already matched "
                        "another face in this frame)"
                    ),
                    "explanation": (
                        "Rejected because this student was already matched to a "
                        "different, more confident face in the same frame. A "
                        "person cannot appear twice at once."
                    ),
                }
            )
    return matches


def recognize_frame(frame):
    """Recognise all faces in one BGR frame.

    Each detected face is matched independently. Returns a list of result dicts:
      known, ambiguous, name, roll_number, class_name, confidence, bbox
    """
    model, meta = _load_model_and_meta()
    student_models = _load_student_models()
    threshold = float(LBPH_CONFIDENCE_MAX)
    margin = float(LBPH_MARGIN)
    strong_match = float(LBPH_STRONG_MATCH)
    strong_margin = float(LBPH_STRONG_MARGIN)
    labels = meta.get("labels", {})

    matches = []
    for crop, bbox in get_detector().detect_faces(frame):
        prepared = _prepare_gray(crop)
        label, confidence = model.predict(prepared)
        student = labels.get(str(label))
        second_confidence = None

        # Compare every student's own model and reject near-ties.
        if student_models:
            scores = sorted(
                (float(m.predict(prepared)[1]), student_id)
                for student_id, m in student_models.items()
            )
            best_confidence, best_id = scores[0]
            confidence = best_confidence
            student = labels.get(str(best_id))
            if len(scores) > 1:
                second_confidence = scores[1][0]

        if student is None:
            reason = "no registered student matched"
            known, ambiguous = False, False
            explanation = (
                "Rejected because the face did not match any registered student."
            )
        else:
            decision = classify_match(
                float(confidence),
                second_confidence,
                threshold=threshold,
                margin=margin,
                strong_match=strong_match,
                strong_margin=strong_margin,
            )
            known, ambiguous, reason = (
                decision["known"],
                decision["ambiguous"],
                decision["reason"],
            )
            if known:
                explanation = (
                    f"Face matched {student['name']} ({student['roll_number']}) "
                    f"with confidence {confidence:.0f}, which is within the "
                    f"threshold of {threshold:.0f}"
                )
                if reason.startswith("accepted (strong"):
                    explanation += " and is a strong enough match to skip the ambiguity check."
                else:
                    explanation += " and clearly ahead of the next best match."
            elif ambiguous:
                explanation = (
                    "Rejected because two different students matched almost "
                    "equally well. The system refuses to guess a name."
                )
            else:
                explanation = (
                    f"Rejected because confidence {confidence:.0f} is above the "
                    f"threshold {threshold:.0f}. The face was detected but did not "
                    "confidently match an enrolled student. Improve lighting or "
                    "re-register photos."
                )

        if not known:
            # Status is used by the UI to show separate outcomes.
            if ambiguous:
                status = "ambiguous_low_confidence"
            elif student is None or (isinstance(reason, str) and "threshold" in reason):
                status = "not_enrolled_or_low_confidence"
            else:
                status = "not_enrolled_or_low_confidence"
            matches.append(
                {
                    "known": False,
                    "ambiguous": ambiguous,
                    "status": status,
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
            matches.append(
                {
                    "known": True,
                    "ambiguous": False,
                    "status": "confident_match",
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

    return resolve_duplicate_faces(matches)


def draw_results(frame, results, show_unknown=True):
    """Draw green/red boxes and names onto a copy of the frame.

    When ``show_unknown`` is False, rejected faces are not drawn at all, so the
    view shows only recognized students (used by the live recognition page).
    """
    display = frame.copy()

    for result in results:
        if not result["known"] and not show_unknown:
            continue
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
