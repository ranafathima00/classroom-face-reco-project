"""Phase 4/5: class session setup + Present/Late/Absent marking.

A teacher can start a session in one click, leave the page open and let the
automatic scanner recognise faces every two seconds until the end time, when
the session closes itself. A manual scan, per-camera sweep and offline queue
stay available as fallbacks. Exit/return alerts come in Phase 6.
"""

from datetime import datetime, timedelta
import time

import cv2
import numpy as np
import streamlit as st
from PIL import Image

from alert_sound import play_beep
from auth import require_login
from auto_attendance import apply_results, auto_end_due, default_session
from config import class_options
from database import (
    apply_manual_correction,
    clear_offline_queue,
    count_offline_queue,
    create_session,
    end_session,
    get_active_session,
    list_offline_queue,
    list_session_attendance,
    list_students,
    log_recognition_results,
    log_unknown_face,
    mark_seen,
    push_notification,
    queue_offline_mark,
    sync_offline_queue,
)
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

st.title("Phase 4 - Class Attendance")
st.caption(
    "Start a session in one click, then let automatic scanning mark students. "
    "Manual scan, per-camera sweep and offline marks are still available."
)

flash = st.session_state.pop("attendance_flash", "")
if flash:
    st.success(flash)
flash_error = st.session_state.pop("attendance_error", "")
if flash_error:
    st.error(flash_error)


@st.fragment(run_every=2)
def automatic_scan(cam_index: int) -> None:
    """Grab one frame every two seconds and mark every recognised student."""
    if not st.session_state.get("auto_attendance"):
        return

    live = get_active_session()
    live = dict(live) if live else None
    if not live:
        st.session_state.auto_attendance = False
        st.session_state.attendance_flash = "The session is no longer active."
        st.rerun(scope="app")
        return

    if auto_end_due(live):
        flagged = end_session(live["id"])
        st.session_state.auto_attendance = False
        message = "Class time is over. The session was ended automatically."
        if flagged:
            names = ", ".join(f"{f['name']} ({f['roll_number']})" for f in flagged)
            message += f" {len(flagged)} student(s) marked Left Early: {names}."
        st.session_state.attendance_flash = message
        st.rerun(scope="app")
        return

    camera = FaceCapture(cam_index)
    try:
        camera.start()
        frame = camera.read_frame()
        results = recognize_frame(frame)
    except Exception as exc:
        push_notification(
            live["id"], "CAMERA_ERROR", f"Automatic attendance error: {exc}"
        )
        st.session_state.auto_attendance = False
        st.session_state.attendance_error = f"Automatic scan stopped: {exc}"
        st.rerun(scope="app")
        return
    finally:
        camera.stop()

    confirm_state = st.session_state.setdefault("phase4_auto_confirm", {})
    summary = apply_results(
        live,
        results,
        username=user["username"],
        confirmation_state=confirm_state,
        required_consecutive=2,
        block_multi_face=True,
    )
    stamp = datetime.now().strftime("%H:%M:%S")
    scan = summarize_scan(results)
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Faces", summary["total"])
    m2.metric("Recognised", summary["known"])
    m3.metric("Unknown", summary["unknown"])
    m4.metric("New marks", len(summary["new"]))
    st.caption(f"Scan status: **{scan['state']}** — {scan['message']}")
    if summary.get("blocked_reason"):
        st.warning(summary["blocked_reason"])
    st.image(
        draw_results(frame, results),
        channels="BGR",
        caption=f"Automatic scan at {stamp}",
    )
    if summary["new"]:
        st.success("Marked: " + " | ".join(summary["new"]))
    elif scan["state"] == "confident_match" and not summary.get("blocked_reason"):
        st.caption("Recognised student was already marked in this session.")
    elif scan["state"] == "no_face":
        st.info("No face detected. No student name is shown and attendance is not recorded.")
    if summary["unknown"]:
        st.warning(f"{summary['unknown']} unknown/uncertain face(s) detected. Not marked as any student.")
        for r in results:
            if not r.get("known"):
                st.caption(f"Rejected: {r.get('reason','unknown')} — {r.get('explanation','')}")
        now = time.time()
        last = st.session_state.get("_phase4_auto_unknown_sound_at", 0.0)
        if now - last >= 10.0:
            st.session_state["_phase4_auto_unknown_sound_at"] = now
            play_beep()

ready, status = ensure_model()
if ready:
    st.success(status)
else:
    st.warning(status)

active = get_active_session()
active = dict(active) if active else None

st.subheader("1. Class session")
if active:
    st.info(
        f"Active session #{active['id']}: {active['subject']} / {active['class_name']} "
        f"({active['start_time']} to {active['end_time']}, late limit {active['late_limit_minutes']} min)"
    )
    if st.button("End class session"):
        st.session_state.auto_attendance = False
        flagged = end_session(active["id"])
        message = "Session ended. Alerts/marking should stop for ended sessions."
        if flagged:
            names = ", ".join(f"{f['name']} ({f['roll_number']})" for f in flagged)
            message += f" {len(flagged)} student(s) marked Left Early: {names}."
        st.session_state.attendance_flash = message
        st.rerun()
else:
    classes = sorted(
        {str(row["class_name"]) for row in list_students() if row["class_name"]}
    )
    class_choices = class_options(
        *classes, st.session_state.get("auto_quick_class", "")
    )
    default_class = classes[0] if classes else "CSE-A"
    st.markdown("**One-click automatic attendance**")
    st.caption(
        "Starts now, scans every two seconds and ends itself when the duration "
        "is over. Pick a registered class so students match."
    )
    q1, q2, q3, q4 = st.columns(4)
    quick_subject = q1.text_input("Subject", value="Lecture", key="auto_quick_subject")
    quick_class = q2.selectbox(
        "Class",
        class_choices,
        index=(
            class_choices.index(default_class)
            if default_class in class_choices
            else 0
        ),
        key="auto_quick_class",
        accept_new_options=True,
    )
    quick_duration = q3.number_input(
        "Duration (minutes)",
        min_value=15,
        max_value=240,
        value=60,
        step=15,
        key="auto_quick_duration",
    )
    quick_late = q4.number_input(
        "Late limit (minutes)",
        min_value=0,
        max_value=60,
        value=10,
        step=1,
        key="auto_quick_late",
    )
    if st.button(
        "Start automatic attendance",
        type="primary",
        key="auto_quick_start",
    ):
        settings = default_session(
            subject=quick_subject,
            class_name=quick_class,
            duration_minutes=int(quick_duration),
            late_limit_minutes=int(quick_late),
        )
        try:
            session_id = create_session(**settings)
        except Exception as exc:
            st.error(f"Could not start session: {exc}")
        else:
            st.session_state.auto_attendance = True
            st.session_state.attendance_flash = (
                f"Session #{session_id} started for {settings['class_name']}. "
                "Automatic scanning is on."
            )
            st.rerun()

    with st.expander("Or configure the session manually"):
        manual_class_choices = class_options(*classes)
        with st.form("session_form"):
            subject = st.text_input("Subject", value="DBMS")
            class_name = st.selectbox(
                "Class name (must match registered students)",
                manual_class_choices,
                index=(
                    manual_class_choices.index(default_class)
                    if default_class in manual_class_choices
                    else 0
                ),
                accept_new_options=True,
            )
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
                    st.session_state.auto_attendance = False
                    st.session_state.attendance_flash = (
                        f"Session #{session_id} started for {class_name}."
                    )
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not start session: {exc}")

st.subheader("2. Automatic attendance")
if not active:
    st.info("Start a session above to enable the every-two-second scanner.")
else:
    auto_labels = {
        f"Camera {index}": index for index in configured_camera_indices()
    }
    a1, a2, a3 = st.columns([1.2, 1, 1])
    auto_choice = a1.selectbox(
        "Automatic scan camera", list(auto_labels), key="auto_camera_choice"
    )
    if st.session_state.get("auto_attendance"):
        if a2.button("Stop automatic scanning", key="auto_stop"):
            st.session_state.auto_attendance = False
            st.rerun()
        if a3.button("End session now", key="auto_end"):
            st.session_state.auto_attendance = False
            flagged = end_session(active["id"])
            message = "Session ended."
            if flagged:
                names = ", ".join(
                    f"{f['name']} ({f['roll_number']})" for f in flagged
                )
                message += f" {len(flagged)} student(s) marked Left Early: {names}."
            st.session_state.attendance_flash = message
            st.rerun()
        st.info(
            f"Scanning every 2 seconds. This session ends itself at "
            f"{active['end_time']} while this tab stays open."
        )
        automatic_scan(auto_labels[auto_choice])
    else:
        if a2.button(
            "Start automatic scanning", type="primary", key="auto_start"
        ):
            st.session_state.auto_attendance = True
            st.rerun()
        a3.caption("One frame every 2 seconds")
        st.caption(
            "Automatic scanning keeps running while this page stays open. "
            "Use the manual scan below if the camera is not available."
        )

st.subheader("3. Recognize and mark attendance")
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
        scan = summarize_scan(results)
        st.image(draw_results(frame, results), channels="BGR")
        st.caption(f"Scan status: **{scan['state']}** — {scan['message']}")
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        confirm_state = st.session_state.setdefault("phase4_snapshot_confirm", {})
        summary = apply_results(
            active,
            results,
            username=user["username"],
            confirmation_state=confirm_state,
            required_consecutive=2,
            block_multi_face=True,
        )
        if scan["state"] == "no_face":
            st.warning("No face detected. No student name is shown and attendance is not recorded.")
        if scan["state"] == "multiple_faces":
            st.warning(scan["message"])
        if summary.get("blocked_reason") and scan["state"] == "confident_match":
            st.info(summary["blocked_reason"] + " Take one more clear snapshot to confirm.")
        unknown = [r for r in results if not r["known"]]
        if unknown:
            st.warning(f"Unknown/uncertain face(s) detected ({len(unknown)}). Not marked as any student.")
            play_beep()
        if summary["new"]:
            st.success("Marked: " + " | ".join(summary["new"]))
        elif scan["state"] == "confident_match" and not summary.get("blocked_reason"):
            st.caption("Recognised student was already marked in this session.")
        if results:
            with st.expander("Why these attendance decisions?"):
                for r in results:
                    decision = "Accepted (confident match)" if r["known"] else ("Rejected (ambiguous/low-confidence)" if r.get("ambiguous") else "Rejected (not enrolled/low-confidence)")
                    st.write(
                        f"**{r['name']}** — {decision} "
                        f"(confidence {r['confidence']}, threshold {r['threshold']}). "
                        f"{r.get('explanation', r.get('reason',''))}"
                    )
        else:
            st.info("No faces detected. Nothing was recorded.")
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
                scan = summarize_scan(sweep_results)
                st.image(
                    draw_results(frame, sweep_results),
                    channels="BGR",
                    caption=f"Camera {index} | {scan['state']}",
                )
                st.caption(f"Camera {index}: {scan['message']}")
                confirm_state = st.session_state.setdefault("phase4_sweep_confirm", {})
                summary = apply_results(
                    active,
                    sweep_results,
                    username=user["username"],
                    confirmation_state=confirm_state,
                    required_consecutive=2,
                    block_multi_face=True,
                )
                if summary.get("blocked_reason"):
                    st.warning(f"Camera {index}: {summary['blocked_reason']}")
                unknown = [r for r in sweep_results if not r["known"]]
                if unknown:
                    play_beep()
                for msg in summary.get("new", []):
                    sweep_messages.append(f"Camera {index}: {msg}")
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
        read_failures = 0
        max_read_failures = 8
        try:
            camera.start()
            recent = []
            for i in range(1, int(max_frames) + 1):
                try:
                    frame = camera.read_frame()
                except RuntimeError as exc:
                    # Ride out a momentary camera blip instead of aborting.
                    read_failures += 1
                    if read_failures >= max_read_failures:
                        raise
                    msg_slot.warning(
                        f"Camera blip detected - retrying ({read_failures}/{max_read_failures})..."
                    )
                    time.sleep(0.15)
                    continue
                read_failures = 0
                results = recognize_frame(frame)
                scan = summarize_scan(results)
                annotated = cv2.cvtColor(draw_results(frame, results), cv2.COLOR_BGR2RGB)
                frame_slot.image(annotated, channels="RGB", caption=f"Attendance frame {i} | {scan['state']}")
                confirm_state = st.session_state.setdefault("phase4_live_confirm", {})
                summary = apply_results(
                    active,
                    results,
                    username=user["username"],
                    confirmation_state=confirm_state,
                    required_consecutive=2,
                    block_multi_face=True,
                )
                if summary.get("blocked_reason"):
                    msg_slot.warning(summary["blocked_reason"])
                unknown = [r for r in results if not r["known"]]
                if unknown:
                    now = time.time()
                    last = st.session_state.get("_phase4_unknown_sound_at", 0.0)
                    if now - last >= 10.0:
                        st.session_state["_phase4_unknown_sound_at"] = now
                        play_beep()
                if summary["new"]:
                    recent.extend(summary["new"])
                    msg_slot.success("New entries:\n" + "\n".join(recent[-10:]))
                elif recent:
                    msg_slot.success("New entries:\n" + "\n".join(recent[-10:]))
                elif scan["state"] == "no_face":
                    msg_slot.info("No face detected. No student name is shown and attendance is not recorded.")
                elif scan["state"] == "confident_match":
                    msg_slot.info("Confident match seen. Waiting for a consecutive confirmation / already marked.")
                time.sleep(0.10)
            msg_slot.info("Scan finished. You can run again.")
        except Exception as exc:
            push_notification(active["id"], "CAMERA_ERROR", f"Camera/recognition error: {exc}")
            msg_slot.error(f"Camera/recognition error: {exc}")
            st.toast("Camera failure recorded on the dashboard.", icon="⚠️")
        finally:
            camera.stop()

st.subheader("4. Manual mark (if face recognition is not possible)")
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

st.subheader("5. Attendance table")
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
st.subheader("6. Offline attendance mode")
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
