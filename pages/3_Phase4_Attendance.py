"""Phase 4/5: class session setup + Present/Late/Absent marking.

Teacher starts a class session, runs recognition, and the system marks each
student Present or Late on first sight. Students not seen remain Absent.
Exit/return alerts come in Phase 6.
"""

from datetime import datetime, timedelta
import time

import cv2
import numpy as np
import streamlit as st
from PIL import Image

from auth import require_login
from database import (
    apply_manual_correction,
    clear_offline_queue,
    count_offline_queue,
    create_session,
    end_session,
    get_active_session,
    list_offline_queue,
    list_session_attendance,
    log_recognition_results,
    log_unknown_face,
    mark_seen,
    push_notification,
    queue_offline_mark,
    sync_offline_queue,
)
from face_capture import FaceCapture, configured_camera_indices, probe_cameras
from recognition import RecognitionError, draw_results, model_status, recognize_frame


def pil_to_bgr(uploaded_file):
    image = Image.open(uploaded_file).convert("RGB")
    return cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)


user = require_login(roles=["admin", "teacher"])

st.title("Phase 4 - Class Attendance")
st.caption("Set class timing, recognize students, and mark Present/Late/Absent.")

ready, status = model_status()
if ready:
    st.success(status)
else:
    st.warning(status + " Build the model in Phase 2 before recognition.")

active = get_active_session()
active = dict(active) if active else None

st.subheader("1. Class session")
if active:
    st.info(
        f"Active session #{active['id']}: {active['subject']} / {active['class_name']} "
        f"({active['start_time']} to {active['end_time']}, late limit {active['late_limit_minutes']} min)"
    )
    if st.button("End class session"):
        flagged = end_session(active["id"])
        message = "Session ended. Alerts/marking should stop for ended sessions."
        if flagged:
            names = ", ".join(f"{f['name']} ({f['roll_number']})" for f in flagged)
            message += f" {len(flagged)} student(s) marked Left Early: {names}."
        st.success(message)
        st.rerun()
else:
    with st.form("session_form"):
        subject = st.text_input("Subject", value="DBMS")
        class_name = st.text_input("Class name (must match registered students)", value="CSE-A")
        now = datetime.now().replace(second=0, microsecond=0)
        start_dt = st.text_input("Start time (YYYY-MM-DD HH:MM:SS)", value=now.strftime("%Y-%m-%d %H:%M:%S"))
        end_dt = st.text_input("End time (YYYY-MM-DD HH:MM:SS)", value=(now + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S"))
        late_limit = st.number_input("Late limit (minutes)", min_value=0, max_value=120, value=10, step=1)
        missing_alert = st.number_input("Missing alert minutes (used in Phase 6)", min_value=1, max_value=60, value=3, step=1)
        submitted = st.form_submit_button("Start class session")
        if submitted:
            try:
                # Validate format.
                datetime.strptime(start_dt, "%Y-%m-%d %H:%M:%S")
                datetime.strptime(end_dt, "%Y-%m-%d %H:%M:%S")
                session_id = create_session(subject, class_name, start_dt, end_dt, int(late_limit), int(missing_alert))
                st.success(f"Session #{session_id} started for {class_name}.")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not start session: {exc}")

st.subheader("2. Recognize and mark attendance")
if not active:
    st.warning("Start a class session first.")
    st.stop()

mode = st.radio("Camera source", ["OpenCV live camera", "Browser camera snapshot"], horizontal=True)

if mode == "Browser camera snapshot":
    uploaded = st.camera_input("Take attendance photo")
    if uploaded is not None:
        frame = pil_to_bgr(uploaded)
        try:
            results = recognize_frame(frame)
        except RecognitionError as exc:
            st.error(str(exc))
            st.stop()
        st.image(draw_results(frame, results), channels="BGR")
        log_recognition_results(
            active["id"], results, username=user["username"]
        )
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        unknown = [r for r in results if not r["known"]]
        if unknown:
            worst = max(r["confidence"] for r in unknown)
            if log_unknown_face(active["id"], worst):
                st.toast("Unknown face detected!", icon="🚨")
            st.warning(f"Unknown face detected ({len(unknown)}). The alert is on the dashboard.")
        messages = []
        for r in results:
            if not r["known"]:
                continue
            info = mark_seen(active["id"], r["roll_number"], now_str, int(active["late_limit_minutes"]), active["start_time"])
            if info and info["first_time"]:
                messages.append(f"{info['name']} ({info['roll_number']}): {info['status']} at {now_str}")
        if messages:
            st.success("Marked: " + " | ".join(messages))
        if results:
            with st.expander("Why these attendance decisions?"):
                for r in results:
                    decision = "Accepted" if r["known"] else "Rejected"
                    st.write(
                        f"**{r['name']}** — {decision} "
                        f"(confidence {r['confidence']}, threshold {r['threshold']}). "
                        f"{r['explanation']}"
                    )
        else:
            st.warning("No faces detected.")

else:
    camera_indices = configured_camera_indices()
    camera_labels = {f"Camera {index}": index for index in camera_indices}
    cam_choice = st.selectbox("Camera", list(camera_labels.keys()), key="attendance_camera")
    cam_index = camera_labels[cam_choice]

    with st.expander("Multi-camera attendance sweep"):
        st.caption(
            "Grab one frame from every configured camera and mark every face. "
            "Set `CAMERA_INDICES=0,1,...` to cover a larger classroom."
        )
        if st.button("Probe cameras", key="attendance_probe"):
            for cam in probe_cameras():
                if cam["available"]:
                    st.success(
                        f"Camera {cam['index']} available ({cam['resolution']})."
                    )
                else:
                    st.caption(f"Camera {cam['index']} not available.")
        if st.button("Scan all cameras and mark", key="attendance_sweep"):
            sweep_messages = []
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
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
                st.image(
                    draw_results(frame, sweep_results),
                    channels="BGR",
                    caption=f"Camera {index}",
                )
                log_recognition_results(
                    active["id"], sweep_results, username=user["username"]
                )
                unknown = [r for r in sweep_results if not r["known"]]
                if unknown:
                    log_unknown_face(
                        active["id"], max(r["confidence"] for r in unknown)
                    )
                for r in sweep_results:
                    if not r["known"]:
                        continue
                    info = mark_seen(
                        active["id"],
                        r["roll_number"],
                        now_str,
                        int(active["late_limit_minutes"]),
                        active["start_time"],
                    )
                    if info and info["first_time"]:
                        sweep_messages.append(
                            f"Camera {index}: {info['name']} "
                            f"({info['roll_number']}) {info['status']}"
                        )
            if sweep_messages:
                st.success("Marked: " + " | ".join(sweep_messages))
            else:
                st.info("No new students were marked by the sweep.")

    max_frames = st.number_input("Frames to run", min_value=10, max_value=1000, value=120, step=10)
    run = st.button("Start attendance scan")
    frame_slot = st.empty()
    msg_slot = st.empty()
    if run:
        camera = FaceCapture(cam_index)
        try:
            camera.start()
            recent = []
            for i in range(1, int(max_frames) + 1):
                frame = camera.read_frame()
                results = recognize_frame(frame)
                annotated = cv2.cvtColor(draw_results(frame, results), cv2.COLOR_BGR2RGB)
                frame_slot.image(annotated, channels="RGB", caption=f"Attendance frame {i}")
                now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                unknown = [r for r in results if not r["known"]]
                if unknown:
                    worst = max(r["confidence"] for r in unknown)
                    if log_unknown_face(active["id"], worst):
                        msg_slot.warning("Unknown face detected and logged.")
                first_this_frame = False
                for r in results:
                    if not r["known"]:
                        continue
                    info = mark_seen(active["id"], r["roll_number"], now_str, int(active["late_limit_minutes"]), active["start_time"])
                    if info and info["first_time"]:
                        recent.append(f"{now_str} - {info['name']} ({info['roll_number']}) {info['status']}")
                        first_this_frame = True
                if first_this_frame:
                    log_recognition_results(
                        active["id"], results, username=user["username"]
                    )
                if recent:
                    msg_slot.success("New entries:\n" + "\n".join(recent[-10:]))
                time.sleep(0.10)
            msg_slot.info("Scan finished. You can run again.")
        except Exception as exc:
            push_notification(active["id"], "CAMERA_ERROR", f"Camera/recognition error: {exc}")
            msg_slot.error(f"Camera/recognition error: {exc}")
            st.toast("Camera failure recorded on the dashboard.", icon="⚠️")
        finally:
            camera.stop()

st.subheader("3. Manual mark (if face recognition is not possible)")
rows = [dict(r) for r in list_session_attendance(active["id"])]
if rows:
    rolls = [r["roll_number"] for r in rows]
    selected = st.selectbox("Student roll number", rolls, key="manual_roll")
    manual_status = st.selectbox("Mark as", ["Present", "Late", "Absent"], key="manual_status")
    if st.button("Apply manual mark", key="manual_mark"):
        try:
            if manual_status == "Absent":
                apply_manual_correction(active["id"], selected, "Absent", "Manual mark by teacher", username=user["username"])
            else:
                now_manual = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                mark_seen(active["id"], selected, now_manual, int(active["late_limit_minutes"]), active["start_time"])
                apply_manual_correction(active["id"], selected, manual_status, "Manual mark by teacher", username=user["username"])
            st.success(f"{selected} marked {manual_status}.")
            st.rerun()
        except Exception as exc:
            st.error(str(exc))

st.subheader("4. Attendance table")
if rows:
    st.dataframe(rows, hide_index=True, width="stretch")
    present = sum(1 for r in rows if r["status"] == "Present")
    late = sum(1 for r in rows if r["status"] == "Late")
    absent = sum(1 for r in rows if r["status"] == "Absent")
    early = sum(1 for r in rows if r["left_early"])
    st.write(
        f"**Present:** {present}  |  **Late:** {late}  |  "
        f"**Absent:** {absent}  |  **Left Early:** {early}"
    )
    st.caption(
        "A student is marked **Left Early** automatically if they were seen, "
        "left (exit alert), and did not return before you end the class."
    )
else:
    st.warning("No students found for this class. Make sure the class name matches registered students.")

# ---------------------------------------------------------------------------
# Offline attendance mode
# ---------------------------------------------------------------------------
st.divider()
st.subheader("5. Offline attendance mode")
st.caption(
    "If the connection or camera server drops, save attendance marks locally "
    "here. When the connection is back, press **Sync now** to apply them with "
    "the normal Present/Late rules."
)
queued_count = count_offline_queue()
q1, q2 = st.columns(2)
q1.metric("Queued offline marks", queued_count)
q2.metric("Server connection", "Online")

if rows:
    with st.form("offline_mark_form"):
        off_roll = st.selectbox("Student roll number", [r["roll_number"] for r in rows], key="offline_roll")
        off_seen = st.text_input(
            "Seen time (YYYY-MM-DD HH:MM:SS)",
            value=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
        if st.form_submit_button("Save mark offline"):
            try:
                datetime.strptime(off_seen, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                st.error("Use the format YYYY-MM-DD HH:MM:SS.")
            else:
                queue_offline_mark(active["id"], off_roll, off_seen, "Present")
                st.success(f"{off_roll} saved to the offline queue.")
                st.rerun()

    queue_rows = [dict(r) for r in list_offline_queue(include_synced=True, limit=100)]
    if queue_rows:
        st.dataframe(queue_rows, hide_index=True, width="stretch")
        c1, c2 = st.columns(2)
        if c1.button("Sync queued marks now", type="primary"):
            result = sync_offline_queue(username=user["username"])
            st.success(
                f"Synced {result['synced']} mark(s), {result['failed']} failed."
            )
            st.rerun()
        if c2.button("Clear synced rows"):
            removed = clear_offline_queue(username=user["username"])
            st.success(f"Removed {removed} synced row(s).")
            st.rerun()
    else:
        st.caption("The offline queue is empty.")
