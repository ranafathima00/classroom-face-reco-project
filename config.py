"""Central settings for the Classroom Face Attendance project.

Beginner note:
Keep configurable values in ONE place. When you want to change the camera,
minimum number of registration photos, or late limit later, edit this file.
"""

from pathlib import Path
import os
import re


# ---------------------------------------------------------------------------
# Folders and files
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
FACE_DIR = DATA_DIR / "faces"
# Tests can point this at a temporary file with ATTENDANCE_DB.
DB_PATH = Path(os.environ.get("ATTENDANCE_DB") or (DATA_DIR / "attendance.db"))

# Encrypted biometric storage: face crops are encrypted at rest with Fernet.
# Delete data/face_key.key together with the photos to destroy the gallery.
FACE_KEY_PATH = DATA_DIR / "face_key.key"
ENCRYPT_BIOMETRICS = os.environ.get("ENCRYPT_BIOMETRICS", "1") not in ("0", "false", "False")

# Consent / retention defaults (days). 0 means "keep until withdrawn".
RETENTION_DAYS = int(os.environ.get("BIOMETRIC_RETENTION_DAYS", "365"))

# Login protection.
MAX_LOGIN_ATTEMPTS = int(os.environ.get("MAX_LOGIN_ATTEMPTS", "5"))
LOGIN_WINDOW_MINUTES = int(os.environ.get("LOGIN_WINDOW_MINUTES", "10"))
LOCK_MINUTES = int(os.environ.get("LOCK_MINUTES", "5"))
TOTP_ISSUER = "ClassroomFaceAttendance"

# Visible build marker shown in the site header/footer, so it is obvious which
# version of the interface the browser is currently serving.
APP_VERSION = "1.0.0"
APP_BUILD = "2026-12-09"

# Suggested classes shown in the Class dropdowns. Users can still type a
# different class name, and any class already in the database is kept.
CLASS_OPTIONS = (
    "CSE-ICSB",
    "CSE-A",
    "CSE-B",
    "CSE-AIML",
    "MECH",
    "CIVIL",
    "BIOTECHNOLOGY",
)


def class_options(*extra: str) -> list[str]:
    """Return the standard classes plus any extra/existing class names."""
    options = list(CLASS_OPTIONS)
    for name in extra:
        clean = name.strip() if isinstance(name, str) else ""
        if clean and clean not in options:
            options.append(clean)
    return options

# Optional email delivery for parent notifications (blank = in-app only).
SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("SMTP_FROM", SMTP_USER)

# Database backend. "sqlite" is the default and is fully tested on this laptop.
# Set the environment variable DB_BACKEND=mysql to use MySQL instead (see
# MYSQL_MIGRATION.md). SQLite remains the fallback so the demo never breaks.
DB_BACKEND = os.environ.get("DB_BACKEND", "sqlite").strip().lower()

MYSQL_CONFIG = {
    "host": os.environ.get("MYSQL_HOST", "127.0.0.1"),
    "port": int(os.environ.get("MYSQL_PORT", "3306")),
    "user": os.environ.get("MYSQL_USER", "root"),
    "password": os.environ.get("MYSQL_PASSWORD", ""),
    "database": os.environ.get("MYSQL_DATABASE", "classroom_attendance"),
}

# Recognition model files (generated automatically)
MODEL_PATH = DATA_DIR / "lbph_model.yml"
LABELS_PATH = DATA_DIR / "lbph_labels.json"

# Fingerprint / Windows Hello (WebAuthn) login for admin & teacher accounts.
# Browsers reject WebAuthn on an IP address, so fingerprint login must be opened
# at http://localhost:8501 (password and face login work on 127.0.0.1 too).
# Override with environment variables if you host it on another HTTPS domain.
WEBAUTHN_RP_ID = os.environ.get("WEBAUTHN_RP_ID", "localhost")
WEBAUTHN_RP_NAME = os.environ.get("WEBAUTHN_RP_NAME", "Classroom Attendance")
WEBAUTHN_ORIGIN = os.environ.get("WEBAUTHN_ORIGIN", "http://localhost:8501")

# Staff (admin/teacher) face login files.
STAFF_FACE_DIR = DATA_DIR / "staff_faces"
STAFF_MODEL_PATH = DATA_DIR / "staff_lbph_model.yml"
STAFF_LABELS_PATH = DATA_DIR / "staff_lbph_labels.json"
STAFF_MIN_FACES = 3
STAFF_FACE_CONFIDENCE_MAX = 65.0

# LBPH gives a confidence number: LOWER is better.
# Anything above this is labelled Unknown. Lower the number to be stricter.
# Raised from 70 to 90 after leave-one-out testing: live webcam frames score
# systematically worse than the stored registration crops, and 70 rejected
# ~two thirds of genuine faces while still showing zero wrong names at the
# strong-match settings below.
LBPH_CONFIDENCE_MAX = float(os.environ.get("LBPH_CONFIDENCE_MAX", "90"))

# Wrong-name protection: the best student must beat the second-best student by
# at least this much confidence. If two students look equally close, the face
# is shown as "Unknown" instead of guessing a name. Raise to be stricter.
# Original value was 15, which rejected the wrong identity but also threw away
# most genuine live frames. 14 keeps the zero-wrong guarantee found by testing
# while rejecting the one borderline wrong case at 13.4.
LBPH_MARGIN = float(os.environ.get("LBPH_MARGIN", "14"))

# Strong-match bypass: when the winning student is this close (confidence at or
# below this value) a clear match is accepted without needing the full margin,
# because live webcam frames always leave a nearby second place. Set to 0 to
# disable the bypass.
# Raised to 70 (from 50) after live testing with 11 registered students: real
# webcam frames score ~58-67 and were being rejected as ambiguous even though
# the same students match cleanly on stored photos. The strong-margin guard
# below still blocks near-ties.
LBPH_STRONG_MATCH = float(os.environ.get("LBPH_STRONG_MATCH", "70"))

# Even a strong match must be separated from the runner-up by at least this
# much confidence. This stops a near-perfect tie (e.g. 49.0 vs 49.4) from being
# accepted just because both numbers are low. Set to 0 to allow exact ties.
# Kept at 6 so a real best-match can win, but close look-alikes remain Unknown.
LBPH_STRONG_MARGIN = float(os.environ.get("LBPH_STRONG_MARGIN", "6"))

# "Left early" detection: once a missing student's exit alert is this many
# extra minutes old, they are marked Left Early (class end does it too).
EARLY_EXIT_EXTRA_MINUTES = 2

# Sleep and body-movement monitoring (OpenCV only, no extra packages).
# Sleep is raised when a recognised student's eyes are not found AND their
# face barely moves for this many seconds. Normal blinking is far shorter.
SLEEP_ALERT_SECONDS = int(os.environ.get("SLEEP_ALERT_SECONDS", "10"))
# Low body movement is raised when the face stays almost still this long.
LOW_MOVEMENT_ALERT_SECONDS = int(os.environ.get("LOW_MOVEMENT_ALERT_SECONDS", "60"))
# Mean pixel difference between two face crops (0-255 scale) above this value
# counts as movement. Raise it if a shaky camera causes false "awake" results.
MOVEMENT_ACTIVE_THRESHOLD = float(
    os.environ.get("MOVEMENT_ACTIVE_THRESHOLD", "3.0")
)
# Do not repeat the same sleep/movement notification for a student more often
# than this. The live alert still appears in the page immediately.
ATTENTION_NOTIFICATION_THROTTLE_SECONDS = int(
    os.environ.get("ATTENTION_NOTIFICATION_THROTTLE_SECONDS", "300")
)


# ---------------------------------------------------------------------------
# Webcam / registration defaults
# ---------------------------------------------------------------------------
CAMERA_INDEX = 0          # 0 is usually the built-in laptop camera
MIN_PHOTOS = 5            # teacher requirement: 5-10 photos
MAX_PHOTOS = 10
DEFAULT_PHOTOS = 10
AUTO_CAPTURE_DELAY = 0.8  # seconds between automatic captures

# Multi-camera support: list of OpenCV camera indexes. Usually 0 is the built-in
# laptop camera and 1, 2, ... are USB/IP cameras. Override without editing code:
#   set CAMERA_INDICES=0,1,2
_camera_env = os.environ.get("CAMERA_INDICES", "").strip()
CAMERA_INDICES = (
    [int(part) for part in _camera_env.split(",") if part.strip().isdigit()]
    if _camera_env
    else [CAMERA_INDEX]
)
if not CAMERA_INDICES:
    CAMERA_INDICES = [CAMERA_INDEX]
CAMERA_PROBE_MAX_INDEX = int(os.environ.get("CAMERA_PROBE_MAX_INDEX", "4"))

# ---------------------------------------------------------------------------
# CO2 / classroom environment monitoring (IoT)
# ---------------------------------------------------------------------------
# Healthy rooms stay under ~1000 ppm. Above 1500 ppm ventilation is needed.
CO2_WARN_PPM = float(os.environ.get("CO2_WARN_PPM", "1000"))
CO2_DANGER_PPM = float(os.environ.get("CO2_DANGER_PPM", "1500"))
CO2_ROOM = os.environ.get("CO2_ROOM", "Classroom")
# Optional HTTP sensor. Expected JSON: {"ppm": 850, "temperature_c": 24.1,
# "humidity_pct": 45}. Leave blank to use manual entry or the demo simulator.
CO2_IOT_URL = os.environ.get("CO2_IOT_URL", "")


# ---------------------------------------------------------------------------
# Roll number safety
# ---------------------------------------------------------------------------
# We use the roll number as a folder name. Only allow simple characters so a
# student cannot accidentally create strange paths.
ROLL_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,50}$")


def normalise_roll_number(value: str) -> str:
    """Return a clean roll number or raise a friendly ValueError."""
    roll = (value or "").strip()
    if not ROLL_PATTERN.fullmatch(roll):
        raise ValueError(
            "Roll number may contain only letters, numbers, '-' and '_' "
            "(maximum 50 characters)."
        )
    return roll


def relative_to_base(path: Path) -> str:
    """Store paths relative to the project folder, not as C:\\Users\\... paths."""
    return path.resolve().relative_to(BASE_DIR).as_posix()


def absolute_from_relative(relative_path: str) -> Path:
    """Turn a stored relative path back into a usable Windows path."""
    return (BASE_DIR / relative_path).resolve()
