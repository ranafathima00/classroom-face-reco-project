"""Phase 6: attendance with exit/return alerts.

Adds:
- missing alert when a present student is not seen for N minutes
- return detection + time away
- permitted exit (no alert)
- break pause
- class-end stops alerts
- camera error shown as error (no missing marks)
"""

from datetime import datetime, timedelta
import time

import cv2
import numpy as np
import streamlit as st
from PIL import Image

from auth import require_login
from config import EARLY_EXIT_EXTRA_MINUTES
from database import (
    clear_left_early,
    end_break,
    end_session,
    get_active_session,
    get_open_break,
    list_session_attendance,
    log_unknown_face,
    mark_exit_alert,
    mark_left_early,
    mark_seen,
    push_notification,
    set_permitted_exit,
    start_break,
)
from face_capture import FaceCapture
from recognition import RecognitionError, draw_results, ensure_model, recognize_frame


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def play_beep():
    # Server-side beep on Windows; safe no-op elsewhere.
    try:
        import winsound

        winsound.Beep(1200, 700)
    except Exception:
        pass


require_login(roles=["admin", "teacher"])

st.title("Phase 6 - Attendance + Exit Alerts")
st.caption("Marks attendance and alerts when a present student goes missing.")

ready, status = ensure_model()
if ready:
    st.success(status)
else:
    st.warning(status)

active = get_active_session()
active = dict(active) if active else None
if not active:
    st.warning("No active class session. Start one in Phase4 Attendance page.")
    st.stop()

st.info(
    f"Active session #{active['id']}: {active['subject']} / {active['class_name']} | "
    f"Start {active['start_time']} | End {active['end_time']} | "
    f"Late limit {active['late_limit_minutes']} min | Missing alert {active['missing_alert_minutes']} min"
)

# Controls
control1, control2, control3 = st.columns(3)
open_break = get_open_break(active["id"])
break_on = open_break is not None
if break_on:
    control1.warning(f"On break since {open_break['started_at']}")
    if control1.button("End break"):
        info = end_break(active["id"])
        if info:
            st.success(f"Break ended. Duration: {info['seconds']} sec.")
        st.rerun()
else:
    if control1.button("Start break (pause alerts)"):
        start_break(active["id"], "Teacher break")
        st.success("Break started. Alerts are paused.")
        st.rerun()
sound_on = control2.toggle("Sound alert", value=True)
if control3.button("End class session"):
    flagged = end_session(active["id"])
    message = "Class ended. Alerts stopped."
    if flagged:
        names = ", ".join(f"{f['name']} ({f['roll_number']})" for f in flagged)
        message += f" {len(flagged)} student(s) marked Left Early: {names}."
    st.success(message)
    st.rerun()

rows = [dict(r) for r in list_session_attendance(active["id"])]
rolls = [r["roll_number"] for r in rows]
if rolls:
    selected_roll = st.selectbox("Select student for permitted exit", rolls)
    p1, p2 = st.columns(2)
    if p1.button("Mark permitted exit"):
        set_permitted_exit(active["id"], selected_roll, True)
        st.success(f"{selected_roll} marked as permitted exit.")
        st.rerun()
    if p2.button("Clear permitted exit"):
        set_permitted_exit(active["id"], selected_roll, False)
        st.success(f"{selected_roll} permitted exit cleared.")
        st.rerun()

    p3, p4 = st.columns(2)
    if p3.button("Mark selected student as Left Early"):
        info = mark_left_early(active["id"], selected_roll)
        if info:
            st.success(f"{info['name']} ({selected_roll}) marked Left Early.")
        else:
            st.warning("This student has not been seen yet or is already marked Left Early.")
        st.rerun()
    if p4.button("Clear Left Early"):
        clear_left_early(active["id"], selected_roll)
        st.success(f"Left Early cleared for {selected_roll}.")
        st.rerun()

max_frames = st.number_input("Frames to run", min_value=10, max_value=1000, value=180, step=10)
run = st.button("Start monitored attendance scan")

frame_slot = st.empty()
alert_slot = st.empty()
msg_slot = st.empty()

if run:
    camera = FaceCapture()
    try:
        camera.start()
        recent = []
        alerts = []
        missing_limit = int(active["missing_alert_minutes"]) * 60
        extra_limit = int(EARLY_EXIT_EXTRA_MINUTES) * 60
        for i in range(1, int(max_frames) + 1):
            frame = camera.read_frame()  # if camera fails, exception => camera error shown
            results = recognize_frame(frame)
            frame_slot.image(cv2.cvtColor(draw_results(frame, results), cv2.COLOR_BGR2RGB), channels="RGB", caption=f"Frame {i}")

            seen_now = now_str()
            seen_rolls = set()
            unknown = [r for r in results if not r["known"]]
            if unknown and log_unknown_face(active["id"], max(r["confidence"] for r in unknown)):
                alerts.append("UNKNOWN FACE: an unregistered person is in the camera view.")
                alert_slot.error("\n\n".join(alerts[-5:]))
                if sound_on:
                    play_beep()
            for r in results:
                if not r["known"]:
                    continue
                seen_rolls.add(r["roll_number"])
                info = mark_seen(active["id"], r["roll_number"], seen_now, int(active["late_limit_minutes"]), active["start_time"])
                if info and info.get("first_time"):
                    recent.append(f"{seen_now} - {info['name']} ({info['roll_number']}) {info['status']}")
                if info and info.get("returned"):
                    recent.append(f"{seen_now} - {info['name']} ({info['roll_number']}) RETURNED after {info.get('away_seconds', 0)} sec")

            # Exit alert check (only for students already seen/present, not permitted, not on break).
            if not break_on:
                rows_now = [dict(r) for r in list_session_attendance(active["id"])]
                fmt = "%Y-%m-%d %H:%M:%S"
                now_dt = datetime.strptime(seen_now, fmt)
                for r in rows_now:
                    if not r["first_seen"] or r["permitted_exit"]:
                        continue
                    if r["roll_number"] in seen_rolls:
                        continue
                    last_seen = datetime.strptime(r["last_seen"], fmt)
                    away = (now_dt - last_seen).total_seconds()
                    if away >= missing_limit:
                        created = mark_exit_alert(active["id"], r["roll_number"], seen_now, r["last_seen"])
                        if created:
                            msg = f"ALERT: {r['name']}, Roll No {r['roll_number']} has been missing since {r['last_seen']}"
                            alerts.append(msg)
                            alert_slot.error("\n\n".join(alerts[-5:]))
                            if sound_on:
                                play_beep()

                    # Left Early: the exit alert is old and there is still no return.
                    if r["last_alert"] and not r["left_early"]:
                        returned_after = r["last_return"] and r["last_return"] > r["last_alert"]
                        if not returned_after:
                            alert_age = (now_dt - datetime.strptime(r["last_alert"], fmt)).total_seconds()
                            if alert_age >= extra_limit:
                                info = mark_left_early(active["id"], r["roll_number"], seen_now)
                                if info:
                                    alerts.append(
                                        f"LEFT EARLY: {r['name']} (Roll No {r['roll_number']}) "
                                        f"left at {r['last_alert']} and did not return."
                                    )
                                    alert_slot.error("\n\n".join(alerts[-5:]))
                                    if sound_on:
                                        play_beep()

            if recent:
                msg_slot.success("Events:\n" + "\n".join(recent[-10:]))
            time.sleep(0.2)

        msg_slot.info("Monitored scan finished. Alerts stop when scan ends or class ends.")
    except RuntimeError as exc:
        # Camera errors must be shown as camera errors, not missing alerts.
        push_notification(active["id"], "CAMERA_ERROR", f"Camera error during monitoring: {exc}")
        st.error(f"Camera error (students were NOT marked missing): {exc}")
        st.toast("Camera failure recorded on the dashboard.", icon="⚠️")
    except Exception as exc:
        st.error(f"Error: {exc}")
    finally:
        try:
            camera.stop()
        except Exception:
            pass

st.subheader("Attendance table")
rows = [dict(r) for r in list_session_attendance(active["id"])]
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
        f"Left Early happens automatically when a student has an exit alert for "
        f"more than {active['missing_alert_minutes']} + {EARLY_EXIT_EXTRA_MINUTES} minutes, "
        "and again for anyone still missing when you end the class."
    )
else:
    st.warning("No students found for this class.")
