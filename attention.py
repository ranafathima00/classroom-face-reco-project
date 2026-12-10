"""Sleep and body-movement detection using only OpenCV.

Two signals are measured for every recognised student in each camera frame:

* **Eyes** - a Haar eye cascade looks in the upper half of the face. If no eye
  is found the student may be blinking, looking down, wearing a face mask, or
  sleeping. A short blink is ignored; a sustained closed-eye period is not.
* **Movement** - the mean absolute pixel difference between two consecutive
  grayscale face crops. A very low score means the student's face is almost
  still (possible sleeping or lethargy); a high score means normal movement.

The ``AttentionMonitor`` state machine is deliberately free of camera and
database code so it can be tested with plain timestamps. The UI feeds it one
observation per recognised face and turns the returned alert events into
teacher notifications.

No images are stored by this module. Only the last small grayscale face crop is
kept in memory to compare against the next frame.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from config import (
    LOW_MOVEMENT_ALERT_SECONDS,
    MOVEMENT_ACTIVE_THRESHOLD,
    SLEEP_ALERT_SECONDS,
)

# Face crops are normalised to this size before they are compared.
FACE_SAMPLE_SIZE = (100, 100)

_EYE_CASCADE = None


def load_eye_cascade():
    """Load the glasses-friendly eye cascade once and reuse it."""
    global _EYE_CASCADE
    if _EYE_CASCADE is not None:
        return _EYE_CASCADE

    cascade_dir = Path(cv2.data.haarcascades)
    for name in (
        "haarcascade_eye_tree_eyeglasses.xml",
        "haarcascade_eye.xml",
    ):
        cascade = cv2.CascadeClassifier(str(cascade_dir / name))
        if not cascade.empty():
            _EYE_CASCADE = cascade
            return _EYE_CASCADE

    raise RuntimeError(
        "Eye detection model could not be loaded. Reinstall opencv-python: "
        "pip install --force-reinstall opencv-python"
    )


def face_crop(frame, bbox):
    """Return the face rectangle from a BGR frame (or an empty array)."""
    if frame is None:
        return np.empty((0, 0, 3), dtype=np.uint8)
    x1, y1, x2, y2 = bbox
    height, width = frame.shape[:2]
    x1 = max(0, min(int(x1), width))
    x2 = max(0, min(int(x2), width))
    y1 = max(0, min(int(y1), height))
    y2 = max(0, min(int(y2), height))
    return frame[y1:y2, x1:x2]


def eyes_visible(face_bgr, cascade=None) -> bool:
    """True when at least one eye is found in the upper part of the face."""
    if face_bgr is None or getattr(face_bgr, "size", 0) == 0:
        return False

    cascade = cascade if cascade is not None else load_eye_cascade()
    gray = cv2.cvtColor(face_bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.equalizeHist(gray)
    height, width = gray.shape[:2]
    upper = gray[: max(1, int(height * 0.6)), :]

    eyes = cascade.detectMultiScale(
        upper,
        scaleFactor=1.1,
        minNeighbors=4,
        minSize=(max(10, width // 12), max(10, height // 12)),
    )
    return len(eyes) >= 1


def face_sample(face_bgr):
    """Small blurred grayscale copy used for frame differencing."""
    if face_bgr is None or getattr(face_bgr, "size", 0) == 0:
        return None
    gray = cv2.cvtColor(face_bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, FACE_SAMPLE_SIZE, interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(gray, (5, 5), 0)


def movement_score(previous, current) -> float:
    """Mean absolute difference between two face samples (0 = identical)."""
    if previous is None or current is None:
        return 0.0
    if getattr(previous, "shape", None) != getattr(current, "shape", None):
        return 0.0
    return float(cv2.absdiff(previous, current).mean())


@dataclass
class AttentionState:
    """Per-student timers kept between camera scans."""

    eyes_visible: bool = True
    movement: float = 0.0
    eyes_closed_since: datetime | None = None
    low_movement_since: datetime | None = None
    sleep_alerted: bool = False
    movement_alerted: bool = False
    sleep_seconds: float = 0.0
    low_movement_seconds: float = 0.0
    last_seen: datetime | None = None


class AttentionMonitor:
    """Track eye-closure and stillness timers for visible students.

    ``update()`` is the testable core. ``observe()`` adds the OpenCV eye and
    movement measurements before calling it.
    """

    def __init__(
        self,
        sleep_seconds: float | None = None,
        low_movement_seconds: float | None = None,
        movement_threshold: float | None = None,
    ) -> None:
        self.sleep_seconds = float(
            SLEEP_ALERT_SECONDS if sleep_seconds is None else sleep_seconds
        )
        self.low_movement_seconds = float(
            LOW_MOVEMENT_ALERT_SECONDS
            if low_movement_seconds is None
            else low_movement_seconds
        )
        self.movement_threshold = float(
            MOVEMENT_ACTIVE_THRESHOLD
            if movement_threshold is None
            else movement_threshold
        )
        self.states: dict[str, AttentionState] = {}
        self._previous_faces: dict[str, np.ndarray] = {}

    # ------------------------------------------------------------------
    # Vision helpers
    # ------------------------------------------------------------------
    def observe(
        self,
        roll_number: str,
        face_bgr,
        now: datetime | None = None,
        cascade=None,
    ) -> list[dict]:
        """Measure one face and update the state machine."""
        sample = face_sample(face_bgr)
        previous = self._previous_faces.get(roll_number)
        movement = movement_score(previous, sample)
        if sample is not None:
            self._previous_faces[roll_number] = sample

        return self.update(
            roll_number,
            eyes_visible=eyes_visible(face_bgr, cascade=cascade),
            movement=movement,
            now=now,
        )

    # ------------------------------------------------------------------
    # State machine
    # ------------------------------------------------------------------
    def update(
        self,
        roll_number: str,
        eyes_visible: bool,
        movement: float,
        now: datetime | None = None,
    ) -> list[dict]:
        """Update one observation and return alert/recovery events.

        Event types: ``SLEEP``, ``AWAKE``, ``LOW_MOVEMENT`` and ``MOVING``.
        Only ``SLEEP`` and ``LOW_MOVEMENT`` need a teacher notification.
        """
        now = now or datetime.now()
        state = self.states.setdefault(roll_number, AttentionState())
        state.eyes_visible = bool(eyes_visible)
        state.movement = float(movement)
        state.last_seen = now

        events: list[dict] = []

        # Eye-closure timer. It keeps running through short blinks, because the
        # sleep alert only fires when the timer passes the configured duration.
        if state.eyes_visible:
            state.eyes_closed_since = None
        elif state.eyes_closed_since is None:
            state.eyes_closed_since = now

        # Stillness timer.
        if state.movement > self.movement_threshold:
            state.low_movement_since = None
        elif state.low_movement_since is None:
            state.low_movement_since = now

        # Waking up clears a previous sleep alert so a later doze can alert
        # again. The event lets the page show "Awake" in the event list.
        if state.eyes_visible and state.sleep_alerted:
            state.sleep_alerted = False
            events.append(
                {
                    "type": "AWAKE",
                    "roll_number": roll_number,
                    "at": now,
                    "seconds": 0.0,
                }
            )

        # Sleep: eyes closed and face still at the same time.
        if state.eyes_closed_since is not None and state.low_movement_since is not None:
            sleep_since = max(state.eyes_closed_since, state.low_movement_since)
            state.sleep_seconds = max(0.0, (now - sleep_since).total_seconds())
            if (
                state.sleep_seconds >= self.sleep_seconds
                and not state.sleep_alerted
            ):
                state.sleep_alerted = True
                events.append(
                    {
                        "type": "SLEEP",
                        "roll_number": roll_number,
                        "at": now,
                        "seconds": state.sleep_seconds,
                    }
                )
        else:
            state.sleep_seconds = 0.0

        # Low movement: still for a long time even if the eyes are open. This
        # catches a student who is awake but not moving at all (possible
        # illness or a switched-off camera feed), and is also shown in the
        # attention table as a softer warning.
        if state.low_movement_since is not None:
            state.low_movement_seconds = max(
                0.0, (now - state.low_movement_since).total_seconds()
            )
            if (
                state.low_movement_seconds >= self.low_movement_seconds
                and not state.movement_alerted
            ):
                state.movement_alerted = True
                events.append(
                    {
                        "type": "LOW_MOVEMENT",
                        "roll_number": roll_number,
                        "at": now,
                        "seconds": state.low_movement_seconds,
                    }
                )
        else:
            state.low_movement_seconds = 0.0
            if state.movement_alerted:
                state.movement_alerted = False
                events.append(
                    {
                        "type": "MOVING",
                        "roll_number": roll_number,
                        "at": now,
                        "seconds": 0.0,
                    }
                )

        return events

    # ------------------------------------------------------------------
    # UI helpers
    # ------------------------------------------------------------------
    def forget_unseen(self, seen_rolls) -> None:
        """Drop state for students who left the camera view.

        Keeping a sleeping timer for a student who walked out of frame would
        produce a false sleep alert when they come back.
        """
        seen = set(seen_rolls)
        for roll_number in list(self.states):
            if roll_number not in seen:
                self.states.pop(roll_number, None)
                self._previous_faces.pop(roll_number, None)

    def status_label(self, state: AttentionState) -> str:
        if state.sleep_alerted:
            return "Sleeping"
        if state.movement_alerted:
            return "Low movement"
        if not state.eyes_visible:
            return "Eyes not detected"
        return "Active"

    def status_rows(self) -> list[dict]:
        """Rows for the live attention table, sorted by roll number."""
        rows = []
        for roll_number in sorted(self.states):
            state = self.states[roll_number]
            rows.append(
                {
                    "Roll No": roll_number,
                    "Eyes": "Open" if state.eyes_visible else "Not detected",
                    "Movement": round(state.movement, 1),
                    "Eyes closed (s)": int(state.sleep_seconds),
                    "Still (s)": int(state.low_movement_seconds),
                    "Status": self.status_label(state),
                }
            )
        return rows


def draw_attention(frame, results, monitor: AttentionMonitor):
    """Write the attention status under each recognised face."""
    display = frame
    for result in results:
        if not result.get("known"):
            continue
        state = monitor.states.get(result["roll_number"])
        if state is None:
            continue

        label = monitor.status_label(state)
        if label == "Sleeping":
            colour = (0, 0, 255)
        elif label in ("Low movement", "Eyes not detected"):
            colour = (0, 165, 255)
        else:
            colour = (0, 220, 0)

        x1, _y1, _x2, y2 = result["bbox"]
        cv2.putText(
            display,
            label,
            (x1 + 5, min(display.shape[0] - 6, y2 + 18)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            colour,
            2,
            cv2.LINE_AA,
        )
    return display
