"""Landing page and student registration for the Classroom Face app.

Run:
    streamlit run app_streamlit.py

Then open:
    http://localhost:8501

The page combines a website-style landing page (hero, workflow, platform cards,
privacy callout, footer) with the registration form. Every feature page in
``pages/`` shares the same pastel lavender theme through ``ui_theme``.

Fingerprint (Windows Hello) login only works on localhost. Password and face
login also work on 127.0.0.1.

Two camera sources are supported:
1. Browser camera - uses st.camera_input and browser permission.
2. OpenCV laptop camera - Python grabs frames from the local webcam.
   This only works when Streamlit runs on the same laptop.
"""

import hashlib
import sqlite3
import time
from pathlib import Path

import cv2
import numpy as np
import streamlit as st
from PIL import Image

from auth import require_login
from biometrics import encrypt_face_files, load_face_image
from config import (
    APP_BUILD,
    APP_VERSION,
    DEFAULT_PHOTOS,
    MAX_PHOTOS,
    MIN_PHOTOS,
    class_options,
    normalise_roll_number,
)
from database import (
    get_overall_summary,
    get_session_summaries,
    get_student_by_roll,
    init_db,
    list_sessions,
    list_students,
    save_registration,
)
from face_capture import FaceCapture
from recognition import ensure_model, model_status
from ui_theme import (
    callout,
    feature_cards,
    hero,
    section,
    site_footer,
    site_header,
    stat_cards,
    trend_card,
    workflow,
)


st.set_page_config(
    page_title="Classroom Face Attendance - Registration",
    page_icon=str(Path(__file__).resolve().parent / "assets" / "app.png"),
    layout="wide",
)

init_db()
_user = require_login()
if _user["role"] == "student":
    st.switch_page("pages/11_Student_Dashboard.py")


@st.cache_resource
def get_detector() -> FaceCapture:
    """Load the Haar cascade once, not on every Streamlit rerun."""
    return FaceCapture()


def initialise_state() -> None:
    defaults = {
        "name_input": "",
        "roll_input": "",
        "class_input": "CSE-A",
        "target_input": DEFAULT_PHOTOS,
        "captured_paths": [],
        "last_browser_hash": None,
        "opencv_frame": None,
        "opencv_crop": None,
        "opencv_count": 0,
        "opencv_bbox": None,
        "pending_reset": False,
        "last_success": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def pil_to_bgr(uploaded_file) -> np.ndarray:
    """Convert st.camera_input image (RGB PIL) to OpenCV BGR array."""
    pil_image = Image.open(uploaded_file).convert("RGB")
    return cv2.cvtColor(np.array(pil_image), cv2.COLOR_RGB2BGR)


def remove_captured_files() -> None:
    """Delete photos ONLY when the database save failed."""
    for path in st.session_state.captured_paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    st.session_state.captured_paths = []


def clear_captured_list() -> None:
    """Forget the session list after a SUCCESSFUL save but KEEP the files."""
    st.session_state.captured_paths = []


def add_crop(crop: np.ndarray, roll_input: str) -> bool:
    """Validate roll number duplicate and save one face crop."""
    try:
        roll = normalise_roll_number(roll_input)
    except ValueError as exc:
        st.error(str(exc))
        return False

    if get_student_by_roll(roll) is not None:
        st.error(f"Roll number {roll} is already registered.")
        return False

    try:
        path = get_detector().save_crop(crop, roll)
    except Exception as exc:
        st.error(f"Could not save photo: {exc}")
        return False

    st.session_state.captured_paths.append(path)
    st.success(f"Photo saved for {roll}.")
    return True


def draw_bbox(frame: np.ndarray, count: int, bbox) -> np.ndarray:
    """Draw a green box for one face, red text for 0/many faces."""
    display = frame.copy()
    if count == 1 and bbox is not None:
        x1, y1, x2, y2 = bbox
        cv2.rectangle(display, (x1, y1), (x2, y2), (0, 220, 0), 2)
        label = "One face detected"
        colour = (0, 220, 0)
    elif count == 0:
        label = "No face detected - look at camera"
        colour = (0, 165, 255)
    else:
        label = f"{count} faces detected - show only one student"
        colour = (0, 0, 255)

    cv2.putText(
        display,
        label,
        (12, 30),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        colour,
        2,
        cv2.LINE_AA,
    )
    return display


initialise_state()

site_header(
    brand="Classroom Face",
    tagline="Attendance system",
    links=[
        ("How it works", "#workflow"),
        ("Platform", "#platform"),
        ("Register", "#registration"),
    ],
    badge=f"v{APP_VERSION} · Local-first",
)

# Clear the form for the NEXT student after a successful save.
# This must happen BEFORE widgets are created, otherwise Streamlit does not
# allow their session_state keys to be changed.
if st.session_state.pending_reset:
    clear_captured_list()  # KEEP saved photos; only clear the session list
    st.session_state.name_input = ""
    st.session_state.roll_input = ""
    st.session_state.class_input = "CSE-A"
    st.session_state.target_input = DEFAULT_PHOTOS
    st.session_state.last_browser_hash = None
    st.session_state.opencv_frame = None
    st.session_state.opencv_crop = None
    st.session_state.opencv_count = 0
    st.session_state.opencv_bbox = None
    st.session_state.pending_reset = False
    st.rerun()

# Show the success message once, after the form has been cleared.
if st.session_state.last_success:
    st.success(st.session_state.last_success)
    st.session_state.last_success = None

hero(
    title="Smart attendance,",
    highlight="powered by faces.",
    subtitle=(
        "Register students once, then let the camera do the roll call. Recognise "
        "faces live, apply late/exit rules, export reports and keep an auditable, "
        "privacy-first record of every class."
    ),
    eyebrow="Classroom Face Recognition · Attendance System",
    chips=[
        "Installable PWA",
        "Works offline",
        "Windows Hello login",
        "Hash-chain audit",
        "CO₂ monitoring",
        "Multi-camera",
    ],
    actions=[
        ("Register a student", "#registration"),
        ("Open dashboard", "/Teacher_Dashboard"),
    ],
)

# Quick dashboard
students = [dict(r) for r in list_students()]
sessions = [dict(r) for r in list_sessions()]
recognition_ready, _recognition_status = model_status()
stat_cards(
    [
        {
            "label": "Registered students",
            "value": len(students),
            "sub": "Face profiles stored on this laptop",
            "tone": "good" if students else "",
        },
        {
            "label": "Class sessions",
            "value": len(sessions),
            "sub": "Scheduled and completed lectures",
        },
        {
            "label": "Recognition status",
            "value": "Ready" if recognition_ready else "Not ready",
            "sub": "Built automatically as students register",
            "tone": "good" if recognition_ready else "bad",
        },
    ]
)

# Attendance trend across the latest sessions with real numbers.
session_summaries = get_session_summaries()
recent_sessions = list(session_summaries[:8])
recent_sessions.reverse()
series = [row["attendance_pct"] for row in recent_sessions]
labels = [str(row["start_time"])[5:16] for row in recent_sessions]
overall = get_overall_summary()
tracked = sum(row["total_sessions"] for row in overall)
attended = sum(row["attended"] for row in overall)
pulse = round((attended / tracked) * 100) if tracked else 0
trend_card(
    title="Attendance pulse",
    value=f"{pulse}%",
    caption=(
        "Overall attendance from the local ledger, plotted across the most "
        "recent class sessions."
    ),
    series=series,
    labels=labels,
    metrics=[
        ("Present", sum(row["present"] for row in overall)),
        ("Late", sum(row["late"] for row in overall)),
        ("Absent", sum(row["absent"] for row in overall)),
        ("Left early", sum(row["left_early"] for row in overall)),
        ("Sessions", len(session_summaries)),
        ("Students", len(students)),
    ],
    note="" if tracked else "Run a class session and the trend will appear here.",
)

workflow(
    "From enrolment to report in four steps",
    [
        {
            "title": "Register",
            "text": "Add a student, capture a few face photos and record guardian consent.",
        },
        {
            "title": "Train automatically",
            "text": "The recogniser rebuilds locally whenever face photos change — no cloud upload needed.",
        },
        {
            "title": "Take attendance",
            "text": "Open a class session and let the camera mark Present, Late or Absent.",
        },
        {
            "title": "Review & export",
            "text": "Check dashboards, lecture summaries and downloadable PDF/Excel reports.",
        },
    ],
    subtitle="A calm, repeatable workflow that runs entirely on this laptop.",
    eyebrow="Workflow",
    anchor="workflow",
)

feature_cards(
    "Everything in one dashboard",
    "The sidebar holds the full workflow. Start with registration on this page.",
    [
        {
            "icon": "camera",
            "title": "Live recognition",
            "text": (
                "LBPH recognition labels several faces per frame, rejects weak "
                "matches and logs the confidence behind every decision."
            ),
        },
        {
            "icon": "clipboard",
            "title": "Attendance rules",
            "text": (
                "Present, Late, Absent and Left Early come from the session clock, "
                "late limit and exit/return timeline."
            ),
        },
        {
            "icon": "bell",
            "title": "Exit & absence alerts",
            "text": (
                "Teachers and guardians are notified on exit, return, late arrival "
                "and missed lessons, with optional SMTP delivery."
            ),
        },
        {
            "icon": "document",
            "title": "Automatic summary",
            "text": (
                "Each session produces a local lecture report with attendance, "
                "punctuality, CO₂ context and follow-up recommendations."
            ),
        },
        {
            "icon": "wind",
            "title": "CO₂ & environment",
            "text": (
                "Manual, CSV or HTTP IoT readings feed ventilation alerts and "
                "classroom air-quality charts."
            ),
        },
        {
            "icon": "shield",
            "title": "Security & privacy",
            "text": (
                "Encrypted photos, RBAC, a SHA-256 attendance ledger and consent-"
                "aware retention keep biometric data local."
            ),
        },
    ],
    eyebrow="Platform",
    anchor="platform",
)

section(
    "Student registration",
    "Fill the details on the left, capture photos on the right, then save.",
    eyebrow="Get started",
    anchor="registration",
)
st.divider()

details_col, capture_col = st.columns([1, 1.25], gap="large")

with details_col:
    st.subheader("1. Student details")
    name = st.text_input("Name *", key="name_input")
    roll = st.text_input(
        "Roll number *",
        key="roll_input",
        help="Letters, numbers, '-' and '_' only.",
    )
    student_code = st.text_input(
        "Student ID",
        key="student_code_input",
        help="Optional college/university ID, e.g. 4PA24IC045. Must be unique.",
    )
    class_name = st.selectbox(
        "Class *",
        class_options(),
        key="class_input",
        accept_new_options=True,
        help="Pick a class from the list or type a new one.",
    )
    guardian_name = st.text_input(
        "Guardian name",
        key="guardian_name_input",
        help="Used on parent notifications (Phase 9).",
    )
    guardian_contact = st.text_input(
        "Guardian email or phone",
        key="guardian_contact_input",
        help=(
            "An email address enables email delivery when SMTP is configured. "
            "A phone number is stored for SMS integration."
        ),
    )
    student_contact = st.text_input(
        "Student email or phone",
        key="student_contact_input",
        help="Optional. Absent alerts are also sent to the student when set.",
    )
    consent_given = st.checkbox(
        "Guardian/student consents to face-data storage *",
        key="consent_input",
        help=(
            "Required. Consent can be withdrawn on the Privacy page, which "
            "deletes the student's face photos."
        ),
    )
    target = st.number_input(
        "Photos needed",
        min_value=MIN_PHOTOS,
        max_value=MAX_PHOTOS,
        step=1,
        key="target_input",
    )

    captured = len(st.session_state.captured_paths)
    st.write(f"**Captured:** {captured} / {target}")
    st.progress(min(captured / target, 1.0))

    if st.session_state.captured_paths:
        st.write("Captured face crops:")
        gallery = st.columns(5)
        for index, path in enumerate(st.session_state.captured_paths):
            preview = load_face_image(path)
            if preview is not None:
                gallery[index % 5].image(
                    preview, channels="BGR", caption=path.name, width=110
                )

    st.subheader("3. Save")
    can_save = (
        captured >= MIN_PHOTOS
        and bool(name.strip())
        and bool(class_name.strip())
        and consent_given
    )
    if st.button("Save student", disabled=not can_save):
        try:
            clean_roll = normalise_roll_number(roll)
        except ValueError as exc:
            st.error(str(exc))
            st.stop()

        if get_student_by_roll(clean_roll) is not None:
            st.error(f"Roll number {clean_roll} is already registered.")
            st.stop()

        try:
            student_id = save_registration(
                name.strip(),
                clean_roll,
                class_name.strip(),
                st.session_state.captured_paths,
                student_code=student_code,
                guardian_name=guardian_name,
                guardian_contact=guardian_contact,
                student_contact=student_contact,
                consent_given=consent_given,
                consent_note="Recorded during browser registration",
            )
            encrypt_face_files(st.session_state.captured_paths)
        except sqlite3.IntegrityError:
            remove_captured_files()
            st.error("A student with this roll number already exists. No photos were kept.")
            st.stop()
        except Exception as exc:
            remove_captured_files()
            st.error(f"Database error: {exc}")
            st.stop()

        # Rebuild recognition immediately so the next phase works without a manual step.
        try:
            _ready, model_message = ensure_model(force=True)
        except Exception as exc:
            model_message = f"Recognition model will rebuild automatically later ({exc})."

        # Ask the next rerun to clear inputs and temporary photos.
        st.session_state.last_success = (
            f"Saved {name.strip()} ({clean_roll}) with {captured} photos. "
            f"Database ID: {student_id}. {model_message}"
        )
        st.session_state.pending_reset = True
        st.rerun()

with capture_col:
    st.subheader("2. Capture photos")
    mode = st.radio(
        "Camera source",
        ["Browser camera (recommended)", "OpenCV laptop camera"],
        horizontal=True,
    )

    auto_capture = st.checkbox(
        "Auto-capture when face is detected",
        value=True,
        help="When enabled, a detected face is saved automatically (no extra click).",
    )

    if mode == "Browser camera (recommended)":
        st.info(
            "Your browser will ask for camera permission. Take a photo; when a face "
            "is detected it is auto-saved. Use Retake for a new pose."
        )

        uploaded = st.camera_input("Take a face photo")

        if uploaded is not None:
            frame = pil_to_bgr(uploaded)
            detector = get_detector()
            crop, count, bbox = detector.detect_one_face(frame)

            st.image(draw_bbox(frame, count, bbox), channels="BGR", caption="Camera frame")

            if count == 1:
                st.image(crop, channels="BGR", caption="Face crop to be saved", width=200)
            elif count == 0:
                st.warning("No face detected. Improve light and look at the camera.")
            else:
                st.warning("More than one face detected. Only one student at a time.")

            digest = hashlib.sha256(uploaded.getvalue()).hexdigest()
            is_new_photo = digest != st.session_state.last_browser_hash

            if auto_capture and count == 1 and is_new_photo:
                if add_crop(crop, roll):
                    st.session_state.last_browser_hash = digest
                    st.rerun()
            else:
                if st.button("Add this photo", disabled=(count != 1)):
                    if not is_new_photo:
                        st.warning(
                            "This is the same photo. Click **Retake** and take a new one."
                        )
                    elif add_crop(crop, roll):
                        st.session_state.last_browser_hash = digest
                        st.rerun()

    else:
        st.info(
            "OpenCV grabs the webcam directly from Python. This works only because "
            "you are running Streamlit locally on this laptop."
        )

        if st.button("Grab frame from OpenCV camera"):
            camera = FaceCapture()
            try:
                camera.start()
                frame = camera.read_frame()
                crop, count, bbox = camera.detect_one_face(frame)
                st.session_state.opencv_frame = frame
                st.session_state.opencv_crop = crop
                st.session_state.opencv_count = count
                st.session_state.opencv_bbox = bbox
            except Exception as exc:
                st.error(f"Camera error: {exc}")
            finally:
                camera.stop()

        if st.session_state.opencv_frame is not None:
            st.image(
                draw_bbox(
                    st.session_state.opencv_frame,
                    st.session_state.opencv_count,
                    st.session_state.opencv_bbox,
                ),
                channels="BGR",
                caption="Last frame from OpenCV camera",
            )

            if st.session_state.opencv_crop is not None:
                st.image(
                    st.session_state.opencv_crop,
                    channels="BGR",
                    caption="Face crop to be saved",
                    width=200,
                )

            if st.button(
                "Add this OpenCV photo",
                disabled=(st.session_state.opencv_crop is None),
            ):
                if add_crop(st.session_state.opencv_crop, roll):
                    # Prevent adding the exact same grabbed frame twice.
                    st.session_state.opencv_crop = None
                    st.session_state.opencv_frame = None
                    st.rerun()

        target = int(st.session_state.target_input)
        if not roll.strip():
            st.caption("Enter a roll number on the left to enable auto-capture.")
        elif st.button(f"Auto-capture photos from OpenCV camera (target {target})"):
            camera = FaceCapture()
            status = st.empty()
            progress = st.progress(0.0)
            saved_now = 0
            deadline = time.time() + 45
            try:
                camera.start()
                while len(st.session_state.captured_paths) < target and time.time() < deadline:
                    frame = camera.read_frame()
                    if frame is None:
                        time.sleep(0.2)
                        continue
                    crop, count, bbox = camera.detect_one_face(frame)
                    if count == 1 and crop is not None:
                        if add_crop(crop, roll):
                            saved_now += 1
                    captured_now = len(st.session_state.captured_paths)
                    status.info(
                        f"Auto-capture: {captured_now}/{target} photos saved "
                        f"(face detected: {'yes' if count == 1 else 'no'})"
                    )
                    progress.progress(min(captured_now / target, 1.0))
                    if captured_now >= target:
                        break
                    time.sleep(0.4)
            except Exception as exc:
                st.error(f"Camera error: {exc}")
            finally:
                camera.stop()
            if saved_now:
                st.rerun()
            elif len(st.session_state.captured_paths) < target:
                st.warning(
                    "No new photos captured. Keep one face in frame and try again."
                )

st.divider()

callout(
    "Privacy by default",
    "Face data stays on this laptop.",
    (
        "Recognition, attendance rules, summaries and reports run locally. "
        "Consent is recorded at registration, can be withdrawn at any time, and "
        "biometric retention is controlled from the Privacy page."
    ),
    points=["Encrypted photos", "Hash-chain audit", "Consent-aware retention"],
    actions=[("Open privacy controls", "/Privacy"), ("Read the security model", "/Security")],
)

site_footer(
    "Classroom Face",
    (
        "An offline-first attendance system for modern classrooms. Register once, "
        "then let local face recognition handle the roll call."
    ),
    columns=[
        (
            "Product",
            [
                ("Register a student", "/"),
                ("Live recognition", "/Phase3_Live_Recognition"),
                ("Attendance", "/Phase4_Attendance"),
                ("Reports", "/Phase7_Report"),
            ],
        ),
        (
            "Trust",
            [
                ("Security", "/Security"),
                ("Privacy", "/Privacy"),
                ("Student details", "/Student_Details"),
                ("Teacher dashboard", "/Teacher_Dashboard"),
            ],
        ),
        (
            "Start here",
            [
                ("How it works", "#workflow"),
                ("Platform", "#platform"),
                ("Registration form", "#registration"),
            ],
        ),
    ],
    note=(
        f"Build {APP_VERSION} · {APP_BUILD}. Face images stay on this laptop and "
        "are ignored by Git. The recognition model builds automatically, then "
        "you can mark a class in Phase 4."
    ),
)
