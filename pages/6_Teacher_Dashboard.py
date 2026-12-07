"""Teacher Dashboard: live class overview and alerts in one place."""

from datetime import datetime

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


user = require_login()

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
unread = count_unread_notifications()
n1, n2 = st.columns([1, 3])
n1.metric("Unread alerts", unread)
if unread and n2.button("Mark all as read"):
    mark_notifications_read()
    st.rerun()

notifications = [dict(r) for r in list_notifications(limit=25)]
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
    st.subheader("Recent events")
    if active:
        events = [dict(r) for r in list_session_events(active["id"], limit=25)]
        if events:
            st.dataframe(
                [
                    {
                        "Time": e["event_time"],
                        "Student": f"{e['name']} ({e['roll_number']})",
                        "Event": e["event_type"],
                    }
                    for e in events
                ],
                hide_index=True,
                width="stretch",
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
    "- [Analytics](/Analytics)"
)

st.caption(f"Signed in as {user['username']} ({user['role']}) - {datetime.now().strftime('%Y-%m-%d %H:%M')}")
