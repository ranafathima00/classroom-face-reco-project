"""Phase 6: automatic exit, sleep and body-movement alerts.

The page now monitors by itself while it is open:

- one camera frame every two seconds
- Present/Late marking on first sight
- exit alert when a present student is not seen for N minutes
- return detection + time away
- automatic Left Early marking
- sleep alert when eyes stay closed and the face stays still
- low body-movement alert when the face barely changes for a long time

Permitted exits, break pause and class-end still work exactly as before.
Camera errors are shown as camera errors and never mark students missing.
"""

from datetime import datetime

import streamlit as st

from attention import (
    AttentionMonitor,
    draw_attention,
    face_crop,
)
from auth import require_login
from auto_attendance import auto_end_due
from config import (
    ATTENTION_NOTIFICATION_THROTTLE_SECONDS,
    EARLY_EXIT_EXTRA_MINUTES,
    LOW_MOVEMENT_ALERT_SECONDS,
    SLEEP_ALERT_SECONDS,
)
from database import (
    clear_left_early,
    end_break,
    end_session,
    get_active_session,
    get_open_break,
    list_session_attendance,
    log_attention_event,
    log_unknown_face,
    mark_exit_alert,
    mark_left_early,
    mark_seen,
    push_notification,
    set_permitted_exit,
    start_break,
)
from face_capture import FaceCapture, configured_camera_indices
from recognition import RecognitionError, draw_results, ensure_model, recognize_frame

TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def now_str() -> str:
    return datetime.now().strftime(TIME_FORMAT)


def play_beep():
    # Server-side beep on Windows; safe no-op elsewhere.
    try:
        import winsound

        winsound.Beep(1200, 700)
    except Exception:
        pass


def remember(key: str, message: str, limit: int = 8) -> None:
    """Keep the most recent alert/event lines in this browser session."""
    items = list(st.session_state.get(key, []))
    items.append(message)
    st.session_state[key] = items[-limit:]


def get_attention_monitor(session_id: int) -> AttentionMonitor:
    """Reuse one monitor per class session so timers survive fragment reruns."""
    cached = st.session_state.get("phase6_attention")
    if not isinstance(cached, dict) or cached.get("session_id") != session_id:
        cached = {"session_id": session_id, "monitor": AttentionMonitor()}
        st.session_state["phase6_attention"] = cached
    return cached["monitor"]


@st.fragment(run_every=2)
def automatic_monitor(cam_index: int, sound_on: bool, paused: bool) -> None:
    """Grab one frame every two seconds and apply all live rules."""
    if st.session_state.get("phase6_monitor_error"):
        return

    live = get_active_session()
    live = dict(live) if live else None
    if not live:
        # The session was ended on another page or by the automatic end time.
        st.session_state.pop("phase6_attention", None)
        st.rerun(scope="app")
        return

    if auto_end_due(live):
        flagged = end_session(live["id"])
        message = "Class time is over. The session was ended automatically."
        if flagged:
            names = ", ".join(
                f"{f['name']} ({f['roll_number']})" for f in flagged
            )
            message += f" {len(flagged)} student(s) marked Left Early: {names}."
        st.session_state["phase6_flash"] = message
        st.session_state.pop("phase6_attention", None)
        st.rerun(scope="app")
        return

    camera = FaceCapture(cam_index)
    try:
        camera.start()
        frame = camera.read_frame()
        results = recognize_frame(frame)
    except (RuntimeError, RecognitionError) as exc:
        push_notification(
            live["id"], "CAMERA_ERROR", f"Automatic monitoring error: {exc}"
        )
        st.session_state["phase6_monitor_error"] = (
            f"Automatic monitoring stopped: {exc} Students were NOT marked "
            "missing. Check the camera and press Retry."
        )
        st.rerun(scope="app")
        return
    except Exception as exc:
        push_notification(
            live["id"], "CAMERA_ERROR", f"Automatic monitoring error: {exc}"
        )
        st.session_state["phase6_monitor_error"] = (
            f"Automatic monitoring stopped: {exc}"
        )
        st.rerun(scope="app")
        return
    finally:
        camera.stop()

    now_dt = datetime.now()
    seen_now = now_dt.strftime(TIME_FORMAT)
    monitor = get_attention_monitor(live["id"])
    seen_rolls = set()

    # Unknown faces are logged, but never during a break (alerts are paused).
    unknown = [r for r in results if not r["known"]]
    if unknown and not paused:
        if log_unknown_face(
            live["id"], max(r["confidence"] for r in unknown)
        ):
            remember(
                "phase6_alerts",
                "UNKNOWN FACE: an unregistered person is in the camera view.",
            )
            if sound_on:
                play_beep()

    for result in results:
        if not result["known"]:
            continue

        roll = result["roll_number"]
        seen_rolls.add(roll)

        info = mark_seen(
            live["id"],
            roll,
            seen_now,
            int(live["late_limit_minutes"]),
            live["start_time"],
        )
        if info and info.get("first_time"):
            remember(
                "phase6_events",
                f"{seen_now} - {info['name']} ({roll}) {info['status']}",
            )
        if info and info.get("returned"):
            remember(
                "phase6_events",
                f"{seen_now} - {info['name']} ({roll}) RETURNED after "
                f"{info.get('away_seconds', 0)} sec",
            )

        if paused:
            continue

        # Sleep / body-movement observation for this recognised face.
        events = monitor.observe(
            roll,
            face_crop(frame, result["bbox"]),
            now=now_dt,
        )
        for event in events:
            if event["type"] == "SLEEP":
                message = (
                    f"SLEEP: {info['name'] if info else roll} (Roll No {roll}) "
                    f"has had eyes closed and almost no face movement for "
                    f"{int(event['seconds'])} sec."
                )
                remember("phase6_alerts", message)
                log_attention_event(
                    live["id"],
                    roll,
                    "SLEEP",
                    message,
                    throttle_seconds=ATTENTION_NOTIFICATION_THROTTLE_SECONDS,
                )
                if sound_on:
                    play_beep()
            elif event["type"] == "LOW_MOVEMENT":
                message = (
                    f"LOW MOVEMENT: {info['name'] if info else roll} "
                    f"(Roll No {roll}) has barely moved for "
                    f"{int(event['seconds'])} sec."
                )
                remember("phase6_alerts", message)
                log_attention_event(
                    live["id"],
                    roll,
                    "LOW_MOVEMENT",
                    message,
                    throttle_seconds=ATTENTION_NOTIFICATION_THROTTLE_SECONDS,
                )
                if sound_on:
                    play_beep()
            elif event["type"] == "AWAKE":
                remember(
                    "phase6_events",
                    f"{seen_now} - {roll} is awake again (eyes open).",
                )
            elif event["type"] == "MOVING":
                remember(
                    "phase6_events",
                    f"{seen_now} - {roll} is moving normally again.",
                )

    # A student who left the camera view must not keep a sleep timer.
    if paused:
        monitor.forget_unseen(set())
    else:
        monitor.forget_unseen(seen_rolls)

    # ------------------------------------------------------------------
    # Automatic exit and Left Early detection.
    # ------------------------------------------------------------------
    rows_now = [dict(r) for r in list_session_attendance(live["id"])]
    if not paused:
        missing_limit = int(live["missing_alert_minutes"]) * 60
        extra_limit = int(EARLY_EXIT_EXTRA_MINUTES) * 60
        for row in rows_now:
            if not row["first_seen"] or row["permitted_exit"]:
                continue
            if row["roll_number"] in seen_rolls:
                continue
            if not row["last_seen"]:
                continue

            last_seen = datetime.strptime(row["last_seen"], TIME_FORMAT)
            away = (now_dt - last_seen).total_seconds()
            if away >= missing_limit:
                created = mark_exit_alert(
                    live["id"],
                    row["roll_number"],
                    seen_now,
                    row["last_seen"],
                )
                if created:
                    message = (
                        f"ALERT: {row['name']}, Roll No {row['roll_number']} "
                        f"has been missing since {row['last_seen']}"
                    )
                    remember("phase6_alerts", message)
                    if sound_on:
                        play_beep()

            # Left Early: the exit alert is old and there is still no return.
            if row["last_alert"] and not row["left_early"]:
                returned_after = (
                    row["last_return"] and row["last_return"] > row["last_alert"]
                )
                if not returned_after:
                    alert_age = (
                        now_dt
                        - datetime.strptime(row["last_alert"], TIME_FORMAT)
                    ).total_seconds()
                    if alert_age >= extra_limit:
                        info = mark_left_early(
                            live["id"], row["roll_number"], seen_now
                        )
                        if info:
                            remember(
                                "phase6_alerts",
                                f"LEFT EARLY: {row['name']} "
                                f"(Roll No {row['roll_number']}) left at "
                                f"{row['last_alert']} and did not return.",
                            )
                            if sound_on:
                                play_beep()

    # ------------------------------------------------------------------
    # Live frame, counts, alerts and tables.
    # ------------------------------------------------------------------
    stamp = now_dt.strftime("%H:%M:%S")
    annotated = draw_results(frame, results)
    annotated = draw_attention(annotated, results, monitor)
    st.image(annotated, channels="BGR", caption=f"Automatic scan at {stamp}")

    sleeping = sum(
        1
        for roll in seen_rolls
        if monitor.states.get(roll) and monitor.states[roll].sleep_alerted
    )
    still = sum(
        1
        for roll in seen_rolls
        if monitor.states.get(roll) and monitor.states[roll].movement_alerted
    )
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Faces", len(results))
    m2.metric("Recognised", sum(1 for r in results if r["known"]))
    m3.metric("Sleeping", sleeping)
    m4.metric("Low movement", still)

    alerts = list(st.session_state.get("phase6_alerts", []))
    if alerts:
        st.error("\n\n".join(alerts[-5:]))
    events = list(st.session_state.get("phase6_events", []))
    if events:
        st.success("Events:\n" + "\n".join(events[-8:]))

    attention_rows = monitor.status_rows()
    st.markdown("**Live attention (recognised students)**")
    if attention_rows:
        st.dataframe(attention_rows, hide_index=True, width="stretch")
    else:
        st.caption("No recognised students in this frame.")

    if rows_now:
        present = sum(1 for r in rows_now if r["status"] == "Present")
        late = sum(1 for r in rows_now if r["status"] == "Late")
        absent = sum(1 for r in rows_now if r["status"] == "Absent")
        early = sum(1 for r in rows_now if r["left_early"])
        st.write(
            f"**Present:** {present}  |  **Late:** {late}  |  "
            f"**Absent:** {absent}  |  **Left Early:** {early}"
        )
    if paused:
        st.info("Break is on. Recognition continues, but exit and attention alerts are paused.")


require_login(roles=["admin", "teacher"])

st.title("Phase 6 - Automatic Exit & Attention Alerts")
st.caption(
    "Monitors the camera automatically: exit alerts, returns, Left Early, "
    "sleep detection and low body-movement detection."
)

flash = st.session_state.pop("phase6_flash", "")
if flash:
    st.success(flash)

monitor_error = st.session_state.get("phase6_monitor_error", "")
if monitor_error:
    st.error(monitor_error)
    if st.button("Retry automatic monitoring", type="primary"):
        st.session_state.pop("phase6_monitor_error", None)
        st.rerun()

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
    f"Late limit {active['late_limit_minutes']} min | "
    f"Missing alert {active['missing_alert_minutes']} min"
)

# ---------------------------------------------------------------------------
# Session controls
# ---------------------------------------------------------------------------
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

sound_on = control2.toggle("Sound alert", value=True, key="phase6_sound")
if control3.button("End class session"):
    flagged = end_session(active["id"])
    message = "Class ended. Alerts stopped."
    if flagged:
        names = ", ".join(
            f"{f['name']} ({f['roll_number']})" for f in flagged
        )
        message += f" {len(flagged)} student(s) marked Left Early: {names}."
    st.session_state["phase6_flash"] = message
    st.session_state.pop("phase6_attention", None)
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
            st.warning(
                "This student has not been seen yet or is already marked Left Early."
            )
        st.rerun()
    if p4.button("Clear Left Early"):
        clear_left_early(active["id"], selected_roll)
        st.success(f"Left Early cleared for {selected_roll}.")
        st.rerun()

# ---------------------------------------------------------------------------
# Automatic monitoring
# ---------------------------------------------------------------------------
st.subheader("Automatic monitoring")
camera_labels = {
    f"Camera {index}": index for index in configured_camera_indices()
}
m1, m2 = st.columns([1, 1.4])
monitor_on = m1.toggle(
    "Run automatic monitoring",
    value=True,
    key="phase6_auto_monitor",
)
camera_choice = m2.selectbox(
    "Monitoring camera", list(camera_labels), key="phase6_camera"
)

st.caption(
    "Scans every 2 seconds while this page stays open. Sleep is raised after "
    f"{SLEEP_ALERT_SECONDS} sec of closed eyes + stillness; low movement after "
    f"{LOW_MOVEMENT_ALERT_SECONDS} sec with almost no face change. "
    "Exit alerts use the session's missing-alert minutes."
)

if st.button("Clear alert history"):
    st.session_state.pop("phase6_alerts", None)
    st.session_state.pop("phase6_events", None)
    st.rerun()

if monitor_on and not monitor_error:
    automatic_monitor(camera_labels[camera_choice], bool(sound_on), break_on)
elif monitor_error:
    st.warning("Automatic monitoring is paused until you press Retry above.")
else:
    st.info("Automatic monitoring is switched off. Turn it on to resume alerts.")

# ---------------------------------------------------------------------------
# Session attendance table
# ---------------------------------------------------------------------------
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
        "Left Early happens automatically when a student has an exit alert for "
        f"more than {active['missing_alert_minutes']} + "
        f"{EARLY_EXIT_EXTRA_MINUTES} minutes, and again for anyone still "
        "missing when you end the class."
    )
    if st.button("Refresh attendance table"):
        st.rerun()
else:
    st.warning("No students found for this class.")
