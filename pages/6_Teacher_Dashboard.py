"""Teacher Dashboard: live class overview and alerts in one place."""

from datetime import datetime

import pandas as pd
import streamlit as st

from auth import require_login
from database import (
    count_unread_notifications,
    get_active_session,
    get_occupancy,
    list_notifications,
    list_session_attendance,
    list_session_events,
    list_unknown_faces,
    mark_notifications_read,
)


user = require_login(roles=["admin", "teacher"])

st.title("Teacher Dashboard")
st.caption("Occupancy, alerts and today's activity at a glance.")

active = get_active_session()
active = dict(active) if active else None

# ---------------------------------------------------------------------------
# Occupancy
# ---------------------------------------------------------------------------
st.subheader("Classroom occupancy")
if active:
    occ = get_occupancy(active["id"], window_minutes=2)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("In room now", occ["in_room"])
    c2.metric("Total students", occ["total"])
    c3.metric("Occupancy", f"{occ['percent']}%")
    c4.metric("Seen within", f"{occ['window_minutes']} min")
    st.caption(
        f"Active session #{active['id']}: {active['subject']} / {active['class_name']} "
        f"({active['start_time']} to {active['end_time']})"
    )
    rows = [dict(r) for r in list_session_attendance(active["id"])]
    if rows:
        counts = {"Present": 0, "Late": 0, "Left Early": 0, "Absent": 0}
        for r in rows:
            if r["left_early"]:
                counts["Left Early"] += 1
            elif r["status"] in counts:
                counts[r["status"]] += 1
            else:
                counts["Absent"] += 1
        chart_col, list_col = st.columns([1, 2])
        with chart_col:
            st.caption("Live attendance breakdown")
            chart = pd.DataFrame(
                {"Students": list(counts.values())}, index=list(counts.keys())
            )
            st.bar_chart(chart, height=220)
        with list_col:
            st.dataframe(
                [
                    {
                        "Roll": r["roll_number"],
                        "Name": r["name"],
                        "Status": "Left Early" if r["left_early"] else r["status"],
                        "Last seen": r["last_seen"],
                    }
                    for r in rows
                ],
                hide_index=True,
                width="stretch",
            )
else:
    st.info("No active class session. Start one in Phase 4 - Attendance.")

st.divider()

# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------
st.subheader("Instant notifications")
unread = count_unread_notifications(audience="teacher")
n1, n2, n3 = st.columns([1, 2, 2])
n1.metric("Unread alerts", unread)
if unread and n2.button("Mark all as read"):
    mark_notifications_read(audience="teacher")
    st.rerun()
if n3.button("Refresh now"):
    st.rerun()

notifications = [
    dict(r) for r in list_notifications(limit=25, audience="teacher")
]
if notifications:
    st.dataframe(
        [
            {
                "Time": n["created_at"],
                "Type": n["event_type"],
                "Message": n["message"],
                "Read": "Yes" if n["is_read"] else "No",
            }
            for n in notifications
        ],
        hide_index=True,
        width="stretch",
    )
else:
    st.caption("No notifications yet.")

st.divider()

# ---------------------------------------------------------------------------
# Unknown faces and events
# ---------------------------------------------------------------------------
left, right = st.columns(2)

with left:
    st.subheader("Unknown faces")
    unknown = [
        dict(r)
        for r in list_unknown_faces(active["id"] if active else None, limit=20)
    ]
    if unknown:
        st.dataframe(
            [
                {"Time": u["seen_at"], "Confidence": round(u["confidence"], 1)}
                for u in unknown
            ],
            hide_index=True,
            width="stretch",
        )
    else:
        st.caption("No unknown faces detected.")

with right:
    st.subheader("Activity timeline")
    if active:
        events = [dict(r) for r in list_session_events(active["id"], limit=25)]
        if events:
            icons = {
                "ENTRY": "🟢",
                "RETURN": "🔵",
                "EXIT_ALERT": "🟠",
                "CLASS_END": "🔴",
            }
            for event in events:
                icon = icons.get(event["event_type"], "⚪")
                st.markdown(
                    f"{icon} `{event['event_time']}` **{event['name']}** "
                    f"({event['roll_number']}) - {event['event_type']}"
                )
        else:
            st.caption("No events in this session yet.")
    else:
        st.caption("Start a session to see events.")

st.divider()

# ---------------------------------------------------------------------------
# Quick links
# ---------------------------------------------------------------------------
st.subheader("Quick links")
st.markdown(
    "- [Attendance](/Phase4_Attendance)\n"
    "- [Exit alerts](/Phase6_ExitAlerts)\n"
    "- [Reports](/Phase7_Report)\n"
    "- [Analytics](/Analytics)\n"
    "- [Privacy and consent](/Privacy)\n"
    "- [Notifications](/Notifications)\n"
    "- [Security](/Security)"
)

st.caption(f"Signed in as {user['username']} ({user['role']}) - {datetime.now().strftime('%Y-%m-%d %H:%M')}")
