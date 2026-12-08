"""Phase 2 test page: build the LBPH model and test multi-face recognition.

Open this from the Streamlit sidebar after starting the app.
"""

import cv2
import numpy as np
import streamlit as st
from PIL import Image

from auth import require_login
from face_capture import FaceCapture
from recognition import (
    RecognitionError,
    backend_name,
    draw_results,
    model_status,
    recognize_frame,
    train_model,
)


def pil_to_bgr(uploaded_file):
    image = Image.open(uploaded_file).convert("RGB")
    return cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)


require_login(roles=["admin", "teacher"])

st.title("Phase 2 - Face Recognition Test")
st.caption(f"Backend: {backend_name()} - no GPU and no dlib needed.")

ready, message = model_status()
st.info(message)

st.subheader("1. Build / refresh model")
st.write(
    "Run this after registering students or changing their photos. "
    "Students whose image files are missing are skipped and listed below."
)

if st.button("Build / refresh recognition model"):
    try:
        report = train_model()
        st.success(
            f"Trained {report['trained_images']} images for "
            f"{report['students']} student(s)."
        )
        if report["missing"]:
            st.warning(
                "Skipped missing/unreadable files:\n"
                + "\n".join(f"- {item}" for item in report["missing"])
            )
    except Exception as exc:
        st.error(str(exc))

st.subheader("2. Test recognition")

mode = st.radio(
    "Camera source",
    ["Browser camera (recommended)", "OpenCV laptop camera"],
    horizontal=True,
)


def show_results(frame):
    try:
        results = recognize_frame(frame)
    except RecognitionError as exc:
        st.error(str(exc))
        return

    st.image(draw_results(frame, results), channels="BGR", caption="Recognition result")

    if not results:
        st.warning("No faces detected.")
        return

    rows = [
        {
            "Name": item["name"],
            "Roll No": item["roll_number"],
            "Class": item["class_name"],
            "Confidence (lower=better)": item["confidence"],
        }
        for item in results
    ]
    st.dataframe(rows, hide_index=True)


if mode == "Browser camera (recommended)":
    st.info(
        "Allow camera access. Take one photo with one or more students, then "
        "click **Recognize this photo**."
    )
    uploaded = st.camera_input("Take a test photo")

    if uploaded is not None and st.button("Recognize this photo"):
        show_results(pil_to_bgr(uploaded))

else:
    st.info("OpenCV grabs one frame directly from the laptop camera.")

    if st.button("Grab frame and recognize"):
        camera = FaceCapture()
        try:
            camera.start()
            frame = camera.read_frame()
            show_results(frame)
        except Exception as exc:
            st.error(f"Camera error: {exc}")
        finally:
            camera.stop()

st.divider()
st.caption(
    "Adjust LBPH_CONFIDENCE_MAX in config.py if Unknown appears too often "
    "(lower = stricter) or strangers are matched wrongly (higher = looser)."
)
