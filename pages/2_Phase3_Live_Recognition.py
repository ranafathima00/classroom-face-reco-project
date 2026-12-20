"""Phase 3: live multi-face recognition.

This page shows recognized faces in real time (OpenCV mode) or from browser
camera snapshots. Only recognized students are displayed; rejected faces stay
hidden but are still recorded silently for the alert dashboard.

Attendance marking / exit alerts come in later phases.
"""

import time

import cv2
import numpy as np
import streamlit as st
from PIL import Image

from alert_sound import play_beep
from auth import require_login
from database import log_recognition_results, log_unknown_face, push_notification
from face_capture import FaceCapture, configured_camera_indices, probe_cameras
from recognition import (
    RecognitionError,
    draw_results,
    ensure_model,
    recognize_frame,
    summarize_scan,
)


def pil_to_bgr(uploaded_file):
    image = Image.open(uploaded_file).convert("RGB")
    return cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)


user = require_login(roles=["admin", "teacher"])

st.title("Phase 3 - Live Multi-Face Recognition")
st.caption("Recognizes students in view. Only recognized students are shown.")

ready, status = ensure_model()
if ready:
    st.success(status)
else:
    st.warning(status)
    st.info(
        "Register at least one student on the home page, then reopen this page. "
        "The recognition model builds automatically."
    )
    st.stop()

mode = st.radio(
    "Camera source",
    ["OpenCV live camera (recommended)", "Browser camera snapshot"],
    horizontal=True,
)

st.subheader("Live view")

if mode == "Browser camera snapshot":
    st.info("Take a photo. The system will recognize the students who are in view.")
    uploaded = st.camera_input("Take a classroom photo")
    if uploaded is not None:
        frame = pil_to_bgr(uploaded)
        try:
            results = recognize_frame(frame)
        except RecognitionError as exc:
            st.error(str(exc))
            st.stop()

        known = [r for r in results if r["known"]]
        st.image(
            draw_results(frame, known),
            channels="BGR",
            caption="Recognition result",
        )
        log_recognition_results(None, results, username=user["username"])
        # Keep unknown-face alerts in the database, but do not display them here.
        unknown = [r for r in results if not r["known"]]
        if unknown:
            log_unknown_face(None, max(r["confidence"] for r in unknown))
            play_beep()

        if not results:
            st.warning("No faces detected.")
        elif not known:
            st.info("No recognized student in this photo yet. Try better lighting or face the camera.")
        else:
            st.dataframe(
                [
                    {
                        "Name": r["name"],
                        "Roll No": r["roll_number"],
                        "Class": r["class_name"],
                        "Confidence (lower=better)": r["confidence"],
                        "Threshold": r["threshold"],
                    }
                    for r in known
                ],
                hide_index=True,
                width="stretch",
            )
            with st.expander("Explainable AI: why each recognized face was accepted"):
                for r in known:
                    st.write(f"**{r['name']}** — Accepted. {r['explanation']}")

else:
    st.info(
        "This uses the laptop webcam directly through OpenCV. "
        "Click Start to run live recognition. To stop, click the browser Stop button "
        "or refresh the page. The run also stops at the frame limit."
    )

    camera_indices = configured_camera_indices()
    camera_labels = {f"Camera {index}": index for index in camera_indices}
    cam_choice = st.selectbox("Camera", list(camera_labels.keys()))
    cam_index = camera_labels[cam_choice]

    with st.expander("Multi-camera sweep (supports larger classrooms)"):
        st.caption(
            "Configure extra USB/IP cameras with the `CAMERA_INDICES` setting "
            "(for example `set CAMERA_INDICES=0,1`). A sweep grabs one frame "
            "from each camera and recognizes every face, which covers a wider room."
        )
        if st.button("Probe cameras"):
            for cam in probe_cameras():
                if cam["available"]:
                    st.success(
                        f"Camera {cam['index']} available ({cam['resolution']})."
                    )
                else:
                    st.caption(f"Camera {cam['index']} not available.")
        if st.button("Scan all cameras now"):
            sweep = []
            for index in camera_indices:
                cam = FaceCapture(index)
                try:
                    cam.start()
                    frame = cam.read_frame()
                except Exception as exc:
                    st.warning(f"Camera {index}: {exc}")
                    cam.stop()
                    continue
                cam.stop()
                try:
                    sweep_results = recognize_frame(frame)
                except RecognitionError as exc:
                    st.warning(f"Camera {index}: {exc}")
                    continue
                known = [r for r in sweep_results if r["known"]]
                st.image(
                    draw_results(frame, known),
                    channels="BGR",
                    caption=f"Camera {index}",
                )
                log_recognition_results(
                    None, sweep_results, username=user["username"]
                )
                unknown = [r for r in sweep_results if not r["known"]]
                if unknown:
                    log_unknown_face(None, max(r["confidence"] for r in unknown))
                    play_beep()
                for r in known:
                    sweep.append(
                        {
                            "Camera": index,
                            "Name": r["name"],
                            "Roll No": r["roll_number"],
                            "Class": r["class_name"],
                            "Confidence": r["confidence"],
                        }
                    )
            if sweep:
                st.dataframe(sweep, hide_index=True, width="stretch")
            else:
                st.warning("No cameras produced a usable frame.")

    col1, col2 = st.columns([1, 2])
    start = col1.button("Start live recognition")
    max_frames = col2.number_input(
        "Max frames (safety limit)", min_value=30, max_value=2000, value=300, step=30
    )

    frame_slot = st.empty()
    table_slot = st.empty()
    info_slot = st.empty()

    if start:
        camera = FaceCapture(cam_index)
        read_failures = 0
        max_read_failures = 8
        try:
            camera.start()
            seen = {}
            for frame_no in range(1, int(max_frames) + 1):
                try:
                    frame = camera.read_frame()
                except RuntimeError as exc:
                    # A momentary camera blip should not end the session.
                    read_failures += 1
                    if read_failures >= max_read_failures:
                        raise
                    info_slot.warning(
                        f"Camera blip detected - retrying ({read_failures}/{max_read_failures})..."
                    )
                    time.sleep(0.15)
                    continue
                read_failures = 0
                results = recognize_frame(frame)
                visible = [r for r in results if r["known"]]
                annotated = draw_results(frame, visible)
                annotated = cv2.cvtColor(annotated, cv2.COLOR_BGR2RGB)
                scan = summarize_scan(results)
                frame_slot.image(annotated, channels="RGB", caption=f"Live frame {frame_no} | {scan['state']}")
                info_slot.caption(f"Scan status: {scan['message']}")

                now = time.strftime("%H:%M:%S")
                unknown = [r for r in results if not r["known"]]
                if unknown:
                    # Recorded silently for the alert dashboard; never displayed.
                    log_unknown_face(None, max(r["confidence"] for r in unknown))
                    now = time.time()
                    last = st.session_state.get("_phase3_unknown_sound_at", 0.0)
                    if now - last >= 10.0:
                        st.session_state["_phase3_unknown_sound_at"] = now
                        play_beep()
                for r in results:
                    if not r["known"]:
                        continue
                    seen[r["roll_number"]] = {
                        "Name": r["name"],
                        "Roll No": r["roll_number"],
                        "Class": r["class_name"],
                        "Last seen": now,
                        "Confidence": r["confidence"],
                    }

                if seen:
                    table_slot.dataframe(
                        list(seen.values()), hide_index=True, width="stretch"
                    )
                else:
                    table_slot.info("Waiting for a recognized student...")

                if results and frame_no % 30 == 0:
                    log_recognition_results(None, results, username=user["username"])

                time.sleep(0.10)

            info_slot.info("Reached frame limit. Click Start to run again.")
        except Exception as exc:
            push_notification(None, "CAMERA_ERROR", f"Live recognition camera error: {exc}")
            info_slot.error(f"Camera/recognition error: {exc}")
        finally:
            camera.stop()

