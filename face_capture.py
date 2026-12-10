"""Webcam helpers for student registration.

Phase 1 uses OpenCV's Haar cascade to DETECT a face while taking photos.
Later we can add face_recognition (or an OpenCV LBPH fallback) for RECOGNITION.
Detection is enough for registration and avoids dlib installation problems.
"""

import time
from datetime import datetime
from pathlib import Path

import cv2

from biometrics import encrypt_file
from config import (
    CAMERA_INDEX,
    CAMERA_INDICES,
    CAMERA_PROBE_MAX_INDEX,
    ENCRYPT_BIOMETRICS,
    FACE_DIR,
    normalise_roll_number,
)


def configured_camera_indices() -> list[int]:
    """Camera indexes the app should offer (from CAMERA_INDICES)."""
    values = [int(i) for i in CAMERA_INDICES] or [int(CAMERA_INDEX)]
    return sorted(dict.fromkeys(values))


def probe_cameras(indices: list[int] | None = None) -> list[dict]:
    """Open each camera index briefly and report whether it produced a frame.

    Used by the UI so a teacher can plug in a second USB camera and see it.
    This never raises: an unavailable index is simply reported as such.
    """
    if indices is None:
        values = list(range(0, int(CAMERA_PROBE_MAX_INDEX) + 1))
    else:
        values = [int(i) for i in indices]
    results = []
    for index in values:
        entry = {"index": index, "available": False, "resolution": ""}
        cap = None
        try:
            cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
            if cap.isOpened():
                ok, frame = cap.read()
                if ok and frame is not None:
                    entry["available"] = True
                    entry["resolution"] = f"{frame.shape[1]}x{frame.shape[0]}"
        except Exception:
            pass
        finally:
            if cap is not None:
                cap.release()
        results.append(entry)
    return results


class FaceCapture:
    """Open/close the webcam, detect one face, crop it, and save it."""

    def __init__(self, camera_index: int | None = None) -> None:
        cascade_file = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        self.cascade = cv2.CascadeClassifier(str(cascade_file))
        if self.cascade.empty():
            raise RuntimeError(
                "Face detection model could not be loaded. "
                "Reinstall opencv-python: pip install --force-reinstall opencv-python"
            )
        self.camera_index = int(CAMERA_INDEX if camera_index is None else camera_index)
        self.cap = None

    # -----------------------------------------------------------------------
    # Camera lifecycle
    # -----------------------------------------------------------------------
    def start(self) -> None:
        """Open the camera. CAP_DSHOW usually works better on Windows."""
        if self.is_opened():
            return

        self.cap = cv2.VideoCapture(self.camera_index, cv2.CAP_DSHOW)
        if not self.cap.isOpened():
            self.cap.release()
            self.cap = None
            raise RuntimeError(
                f"Camera {self.camera_index} could not be opened. Close "
                "Teams/Zoom/Skype, check Windows camera privacy settings, or "
                "choose another camera index, then try again."
            )

    def is_opened(self) -> bool:
        return self.cap is not None and self.cap.isOpened()

    def stop(self) -> None:
        """Release the camera, ignoring OpenCV teardown errors.

        Releasing a DirectShow capture can raise ``cv2.error`` while the
        process is shutting down (for example when Streamlit stops a running
        fragment). The camera is already gone in that case, so the error is
        harmless and safe to swallow.
        """
        cap, self.cap = self.cap, None
        if cap is None:
            return
        try:
            cap.release()
        except cv2.error:
            pass

    def read_frame(self, attempts: int = 3, delay: float = 0.05):
        """Return one BGR frame, riding out brief camera dropouts.

        Webcams sometimes return an empty frame for a moment (USB power
        saving, a driver hiccup, or another app briefly grabbing the device).
        A single failed read should not kill a live session, so retry a few
        times and make one best-effort reconnect before giving up. Only raise
        when the camera is genuinely unresponsive.
        """
        if not self.is_opened():
            raise RuntimeError("Camera is not running.")

        attempts = max(1, int(attempts))
        for attempt in range(attempts):
            ok, frame = self.cap.read()
            if ok and frame is not None:
                return frame
            if attempt < attempts - 1:
                time.sleep(delay)

        # Still no frame: the USB device may have re-enumerated, so reconnect
        # once and retry before declaring the camera dead.
        if self._reconnect():
            ok, frame = self.cap.read()
            if ok and frame is not None:
                return frame

        raise RuntimeError(
            "Camera stopped responding. Check the USB/webcam connection."
        )

    def _reconnect(self) -> bool:
        """Release and reopen the camera. Best-effort; never raises."""
        cap, self.cap = self.cap, None
        if cap is not None:
            try:
                cap.release()
            except cv2.error:
                pass
        try:
            self.start()
        except Exception:
            return False
        return self.is_opened()

    # -----------------------------------------------------------------------
    # Face detection and saving
    # -----------------------------------------------------------------------
    def detect_faces(self, frame):
        """Detect ALL faces in a frame.

        Returns a list of (crop, bbox) pairs. Each crop is 200x200 BGR.
        Used by live recognition for several students at once.
        """
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = self.cascade.detectMultiScale(
            gray,
            scaleFactor=1.1,
            minNeighbors=5,
            minSize=(80, 80),
        )

        results = []
        for x, y, w, h in faces:
            # Add padding so the whole face (chin/forehead) is included.
            padding = int(0.25 * max(w, h))
            x1 = max(0, x - padding)
            y1 = max(0, y - padding)
            x2 = min(frame.shape[1], x + w + padding)
            y2 = min(frame.shape[0], y + h + padding)

            crop = frame[y1:y2, x1:x2]
            if crop.size == 0:
                continue

            crop = cv2.resize(crop, (200, 200), interpolation=cv2.INTER_AREA)
            results.append((crop, (x1, y1, x2, y2)))

        return results

    def detect_one_face(self, frame):
        """Detect exactly one face (used during registration).

        Returns (crop, face_count, bbox).
        """
        faces = self.detect_faces(frame)
        if len(faces) != 1:
            return None, len(faces), None

        crop, bbox = faces[0]
        return crop, 1, bbox

    def save_crop(self, crop, roll_number: str) -> Path:
        """Save a face crop into data/faces/<roll_number>/<timestamp>.jpg."""
        safe_roll = normalise_roll_number(roll_number)
        folder = FACE_DIR / safe_roll
        folder.mkdir(parents=True, exist_ok=True)

        filename = datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".jpg"
        path = folder / filename

        success = cv2.imwrite(
            str(path), crop, [int(cv2.IMWRITE_JPEG_QUALITY), 95]
        )
        if not success:
            raise RuntimeError(f"Could not write image: {path}")

        if ENCRYPT_BIOMETRICS:
            # Encrypt immediately so a plaintext photo never stays on disk.
            encrypt_file(path)

        return path
