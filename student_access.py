"""Reusable student sign-in and self-registration UI.

Both the standalone pages and the combined Student Access page call these
renderers. Every widget uses a key prefix so both forms can coexist on one page.
"""

import hashlib
import sqlite3

import cv2
import numpy as np
import streamlit as st
from PIL import Image

from auth import _client_context, _start_session
from biometrics import encrypt_face_files, load_face_image
from config import MIN_PHOTOS, class_options, normalise_roll_number
from database import (
    _hash_password,
    db_connection,
    delete_student,
    get_student_by_roll,
    get_user,
    attempt_login,
    save_registration,
    write_audit,
)
from face_capture import FaceCapture
from recognition import ensure_model


CAPTURED_KEY = "selfreg_captured_paths"
HASH_KEY = "selfreg_last_hash"


@st.cache_resource
def get_detector() -> FaceCapture:
    return FaceCapture()


def _pil_to_bgr(uploaded_file):
    pil_image = Image.open(uploaded_file).convert("RGB")
    return cv2.cvtColor(np.array(pil_image), cv2.COLOR_RGB2BGR)


def _ensure_capture_state() -> None:
    if CAPTURED_KEY not in st.session_state:
        st.session_state[CAPTURED_KEY] = []
    if HASH_KEY not in st.session_state:
        st.session_state[HASH_KEY] = ""


def _remove_captured_files() -> None:
    for path in st.session_state[CAPTURED_KEY]:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    st.session_state[CAPTURED_KEY] = []


def _add_crop(crop, roll_input: str) -> bool:
    try:
        clean_roll = normalise_roll_number(roll_input)
    except ValueError as exc:
        st.error(str(exc))
        return False

    if get_student_by_roll(clean_roll) is not None:
        st.error(f"Roll number {clean_roll} is already registered.")
        return False

    try:
        path = get_detector().save_crop(crop, clean_roll)
    except Exception as exc:
        st.error(f"Could not save photo: {exc}")
        return False

    st.session_state[CAPTURED_KEY].append(path)
    st.success(f"Photo {len(st.session_state[CAPTURED_KEY])} saved.")
    return True


def render_signin(
    key_prefix: str = "signin", show_register_link: bool = True
) -> None:
    """Render the username/password sign-in form for all roles."""
    st.caption(
        "Students, teachers and admins can sign in here. "
        "You will be taken to the right dashboard automatically."
    )

    with st.form(f"{key_prefix}_form"):
        username = st.text_input("Username", key=f"{key_prefix}_username")
        password = st.text_input(
            "Password", type="password", key=f"{key_prefix}_password"
        )
        submitted = st.form_submit_button("Sign in", type="primary")

    if show_register_link and st.button(
        "New student? Register here.", key=f"{key_prefix}_to_register"
    ):
        st.switch_page("pages/0_Student_Access.py")

    if not submitted:
        return

    clean_username = (username or "").strip()
    clean_password = (password or "").strip()
    if not clean_username or not clean_password:
        st.warning("Enter both username and password.")
        return

    result = attempt_login(clean_username, clean_password, *_client_context())
    status = result["status"]

    if status == "ok":
        _start_session(result["user"], result.get("suspicious", False))
    elif status == "locked":
        st.error(
            "Too many failed attempts. This account is locked until "
            f"**{result['locked_until']}**. Ask an admin to unlock it."
        )
    elif status == "totp_required":
        st.error(
            "Two-factor verification is required for this account. "
            "Use the main login page to enter your code."
        )
    else:
        left = result.get("attempts_left")
        extra = f" {left} attempt(s) left before a temporary lock." if left else ""
        st.error("Wrong username or password." + extra)


def render_registration(
    key_prefix: str = "register", show_signin_link: bool = True
) -> None:
    """Render student self-registration with consent and face photos."""
    _ensure_capture_state()

    st.caption(
        "Create your login, give consent, and capture your face photos. "
        "You will be taken straight to your Student Dashboard."
    )

    st.subheader("1. Your details")
    name = st.text_input("Full name", key=f"{key_prefix}_name")
    roll_number = st.text_input("Roll number", key=f"{key_prefix}_roll")
    class_name = st.selectbox("Class", class_options(), key=f"{key_prefix}_class")
    username = st.text_input("Username", key=f"{key_prefix}_new_username")
    password = st.text_input(
        "Password (minimum 4 characters)",
        type="password",
        key=f"{key_prefix}_new_password",
    )
    confirm_password = st.text_input(
        "Confirm password",
        type="password",
        key=f"{key_prefix}_confirm_password",
    )
    consent_given = st.checkbox(
        "I consent to my face photos being stored for attendance *",
        key=f"{key_prefix}_consent",
        help=(
            "Required. Consent can be withdrawn later on the Privacy page, "
            "which deletes the face photos."
        ),
    )

    st.subheader("2. Face photos")
    st.info(
        "Allow camera access, take a photo with only one face visible, and "
        f"repeat until at least {MIN_PHOTOS} photos are saved. "
        "Use Retake for a new pose."
    )

    uploaded = st.camera_input("Take a face photo", key=f"{key_prefix}_camera")
    if uploaded is not None:
        frame = _pil_to_bgr(uploaded)
        crop, count, _bbox = get_detector().detect_one_face(frame)

        if count == 1:
            st.image(
                crop, channels="BGR", caption="Face crop to be saved", width=200
            )
        elif count == 0:
            st.warning("No face detected. Improve light and look at the camera.")
        else:
            st.warning("More than one face detected. Only one student at a time.")

        digest = hashlib.sha256(uploaded.getvalue()).hexdigest()
        is_new_photo = digest != st.session_state[HASH_KEY]
        if count == 1 and is_new_photo:
            if _add_crop(crop, roll_number):
                st.session_state[HASH_KEY] = digest
                st.rerun()
        elif count == 1:
            st.caption("This is the same photo. Click **Retake** and take a new one.")

    captured = len(st.session_state[CAPTURED_KEY])
    st.write(f"**Captured:** {captured} / {MIN_PHOTOS}")
    st.progress(min(captured / MIN_PHOTOS, 1.0))

    if st.session_state[CAPTURED_KEY]:
        st.write("Captured face crops:")
        gallery = st.columns(5)
        for index, path in enumerate(st.session_state[CAPTURED_KEY]):
            preview = load_face_image(path)
            if preview is not None:
                gallery[index % 5].image(
                    preview, channels="BGR", caption=path.name, width=110
                )

    st.subheader("3. Create account")
    clean_name = (name or "").strip()
    clean_username = (username or "").strip()
    clean_class = (class_name or "").strip()
    passwords_match = (password or "").strip() == (confirm_password or "").strip()
    can_submit = (
        captured >= MIN_PHOTOS
        and bool(clean_name)
        and bool(roll_number.strip())
        and bool(clean_class)
        and bool(clean_username)
        and passwords_match
        and len(password or "") >= 4
        and consent_given
    )

    if not can_submit:
        st.caption(
            f"Complete every field, enter matching passwords, give consent, "
            f"and capture at least {MIN_PHOTOS} face photos."
        )

    if st.button(
        "Create my login",
        disabled=not can_submit,
        type="primary",
        key=f"{key_prefix}_submit",
    ):
        try:
            clean_roll = normalise_roll_number(roll_number)
            if get_student_by_roll(clean_roll) is not None:
                raise ValueError(f"Roll number {clean_roll} is already registered.")

            with db_connection() as conn:
                existing_user = conn.execute(
                    "SELECT id FROM users WHERE username = ?", (clean_username,)
                ).fetchone()
            if existing_user is not None:
                raise ValueError("That username is already taken.")

            student_id = save_registration(
                clean_name,
                clean_roll,
                clean_class,
                list(st.session_state[CAPTURED_KEY]),
                consent_given=True,
                consent_note="Self-registered with face photos",
            )
            encrypt_face_files(st.session_state[CAPTURED_KEY])

            try:
                with db_connection() as conn:
                    user_cursor = conn.execute(
                        "INSERT INTO users "
                        "(username, password_hash, role, student_id) "
                        "VALUES (?, ?, 'student', ?)",
                        (
                            clean_username,
                            _hash_password(password.strip()),
                            student_id,
                        ),
                    )
                    user_id = user_cursor.lastrowid
            except Exception:
                delete_student(student_id)
                raise

            write_audit(
                clean_username,
                "STUDENT_SELF_REGISTER",
                f"roll_number={clean_roll}, class={clean_class}, photos={captured}",
            )

            try:
                _ready, model_message = ensure_model(force=True)
            except Exception as exc:
                model_message = f"Recognition model will refresh automatically ({exc})."

            st.session_state[CAPTURED_KEY] = []
            st.session_state[HASH_KEY] = ""
            st.success(
                f"Registration complete, {clean_name}. "
                f"Opening your dashboard... {model_message}"
            )
            _start_session(dict(get_user(user_id)))
        except (ValueError, sqlite3.IntegrityError) as exc:
            st.error(str(exc))
        except Exception as exc:
            st.error(f"Could not complete registration: {exc}")

    if show_signin_link and st.button(
        "Already registered? Sign in here.", key=f"{key_prefix}_to_signin"
    ):
        st.switch_page("pages/0_Student_Login.py")
