"""Notifications page (Phase 9).

Teacher alerts, parent/guardian messages and the daily summary.
Messages are always stored in the app. Email delivery is optional: set
SMTP_HOST / SMTP_USER / SMTP_PASSWORD / SMTP_FROM to enable it.
"""

from datetime import date

import streamlit as st

from auth import require_login
from config import SMTP_HOST
from database import (
    EMERGENCY_TYPES,
    count_active_emergencies,
    generate_daily_summary,
    list_emergency_alerts,
    list_notifications,
    list_students,
    mark_notifications_read,
    push_parent_notification,
    push_student_notification,
    resolve_emergency,
    trigger_emergency,
)
from permissions import can


user = require_login(roles=["admin", "teacher"])

st.title("Notifications")
st.caption("Emergency alerts, teacher alerts, guardian and student messages, and daily summaries.")

if SMTP_HOST:
    st.success(f"Email delivery is configured via {SMTP_HOST}.")
else:
    st.info(
        "Email delivery is not configured, so messages are stored in the app "
        "only. Set `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD` and `SMTP_FROM` "
        "to enable sending."
    )

emergency_tab, teacher_tab, parent_tab, student_tab, summary_tab = st.tabs(
    [
        "🚨 Emergency alerts",
        "Teacher alerts",
        "Parent messages",
        "Student messages",
        "Daily summary",
    ]
)

# ---------------------------------------------------------------------------
# Emergency classroom alerts
# ---------------------------------------------------------------------------
with emergency_tab:
    active_count = count_active_emergencies()
    if active_count:
        st.error(f"{active_count} active emergency alert(s). Everyone sees this in the sidebar.")
    else:
        st.success("No active emergency alerts.")

    alerts = [dict(row) for row in list_emergency_alerts(limit=50)]
    if alerts:
        st.dataframe(alerts, hide_index=True, width="stretch")

        for alert in [a for a in alerts if a["status"] == "active"]:
            if can(user, "resolve_emergency") and st.button(
                f"Mark #{alert['id']} resolved", key=f"resolve_emergency_{alert['id']}"
            ):
                resolve_emergency(alert["id"], resolved_by=user["username"])
                st.success(f"Emergency #{alert['id']} resolved.")
                st.rerun()
    else:
        st.caption("No emergency alerts have been raised yet.")

    st.subheader("Raise an emergency")
    if not can(user, "raise_emergency"):
        st.caption("Your role cannot raise an emergency alert.")
    else:
        with st.form("raise_emergency_form"):
            alert_type = st.selectbox("Type", EMERGENCY_TYPES)
            location = st.text_input("Location", value="Classroom")
            message = st.text_area(
                "Message shown to everyone",
                value="Emergency in the classroom. Follow the teacher's instructions.",
            )
            if st.form_submit_button("Raise emergency alert", type="primary"):
                alert_id = trigger_emergency(
                    alert_type,
                    message.strip(),
                    raised_by=user["username"],
                    location=location.strip(),
                )
                st.success(
                    f"Emergency #{alert_id} raised. It is now shown to admins, "
                    "teachers and students."
                )
                st.rerun()

# ---------------------------------------------------------------------------
# Teacher alerts
# ---------------------------------------------------------------------------
with teacher_tab:
    unread_only = st.toggle("Unread only", value=False, key="teacher_unread")
    rows = list_notifications(
        unread_only=unread_only, limit=200, audience="teacher"
    )
    if rows:
        st.dataframe([dict(row) for row in rows], hide_index=True, width="stretch")
        if st.button("Mark teacher alerts as read"):
            mark_notifications_read(audience="teacher")
            st.rerun()
    else:
        st.caption("No teacher alerts yet.")

# ---------------------------------------------------------------------------
# Parent messages
# ---------------------------------------------------------------------------
with parent_tab:
    parent_rows = list_notifications(limit=300, audience="parent")
    if parent_rows:
        st.dataframe(
            [dict(row) for row in parent_rows],
            hide_index=True,
            width="stretch",
        )
    else:
        st.caption("No parent messages yet.")

    students = [dict(row) for row in list_students()]
    with_contact = [
        row for row in students if (row["guardian_contact"] or "").strip()
    ]
    st.subheader("Send a message")
    if not with_contact:
        st.caption(
            "Add a guardian email or phone when registering a student to send "
            "messages."
        )
    else:
        labels = {
            f"{row['name']} ({row['roll_number']}) -> {row['guardian_contact']}": row
            for row in with_contact
        }
        with st.form("send_parent_message"):
            choice = st.selectbox("Student", list(labels.keys()))
            message = st.text_area(
                "Message",
                value="Please contact the class teacher about today's attendance.",
            )
            if st.form_submit_button("Send"):
                student = labels[choice]
                channel = push_parent_notification(
                    student["id"],
                    None,
                    "MANUAL_MESSAGE",
                    message.strip(),
                )
                if channel:
                    st.success(f"Stored for delivery via {channel}.")
                else:
                    st.error("This student has no guardian contact.")
                st.rerun()

# ---------------------------------------------------------------------------
# Student messages
# ---------------------------------------------------------------------------
with student_tab:
    student_rows = list_notifications(limit=300, audience="student")
    if student_rows:
        st.dataframe(
            [dict(row) for row in student_rows],
            hide_index=True,
            width="stretch",
        )
    else:
        st.caption("No student messages yet.")

    students = [dict(row) for row in list_students()]
    with_student_contact = [
        row for row in students if (row["student_contact"] or "").strip()
    ]
    st.subheader("Send a message to a student")
    if not with_student_contact:
        st.caption(
            "Add a student email or phone when registering a student to send "
            "messages to the student."
        )
    else:
        labels = {
            f"{row['name']} ({row['roll_number']}) -> {row['student_contact']}": row
            for row in with_student_contact
        }
        with st.form("send_student_message"):
            choice = st.selectbox("Student", list(labels.keys()))
            message = st.text_area(
                "Message",
                value="Please contact the class teacher about today's attendance.",
            )
            if st.form_submit_button("Send to student"):
                student = labels[choice]
                channel = push_student_notification(
                    student["id"],
                    None,
                    "MANUAL_MESSAGE",
                    message.strip(),
                )
                if channel:
                    st.success(f"Stored for delivery via {channel}.")
                else:
                    st.error("This student has no contact stored.")
                st.rerun()

# ---------------------------------------------------------------------------
# Daily summary
# ---------------------------------------------------------------------------
with summary_tab:
    day = st.date_input("Summary date", value=date.today())
    force = st.checkbox("Create again even if a summary already exists")
    if st.button("Generate daily summary"):
        result = generate_daily_summary(day.isoformat(), force=force)
        st.success(
            f"Summary for {result['day']}: {result['sessions']} session(s), "
            f"{result['present']}/{result['total']} attended "
            f"({result['attendance_pct']}%), late {result['late']}, "
            f"absent {result['absent']}, left early {result['left_early']}. "
            f"Parent messages created: {result['parent_messages']}."
        )
        st.rerun()

    today_summaries = [
        row
        for row in list_notifications(limit=100, audience="teacher")
        if row["event_type"] == "DAILY_SUMMARY"
    ]
    if today_summaries:
        st.dataframe(
            [dict(row) for row in today_summaries],
            hide_index=True,
            width="stretch",
        )
