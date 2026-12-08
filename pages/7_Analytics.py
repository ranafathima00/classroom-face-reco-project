"""Analytics: subject-wise, daily and monthly attendance reports with CSV/PDF."""

import csv
import io
from datetime import date, timedelta

import streamlit as st

from auth import require_login
from database import (
    get_fairness_report,
    get_overall_summary,
    get_period_summaries,
    get_recent_recognition_events,
    get_recognition_performance,
    get_session_summaries,
    get_subject_summaries,
)
from reports_excel import table_xlsx
from reports_pdf import summary_pdf


def to_csv(rows) -> bytes:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def download_pair(name: str, rows, title: str, subtitle: str = "") -> None:
    if not rows:
        st.caption("Nothing to export for this range.")
        return
    c1, c2, c3 = st.columns(3)
    c1.download_button(
        f"Download {name} CSV",
        data=to_csv(rows),
        file_name=f"{name}.csv",
        mime="text/csv",
    )
    c2.download_button(
        f"Download {name} PDF",
        data=summary_pdf(title, rows, subtitle=subtitle),
        file_name=f"{name}.pdf",
        mime="application/pdf",
    )
    c3.download_button(
        f"Download {name} Excel",
        data=table_xlsx(title, rows),
        file_name=f"{name}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


require_login(roles=["admin", "teacher"])

st.title("Analytics - Subject, Daily and Monthly")
st.caption("Attendance percentage grouped by subject, day and month.")

today = date.today()
f1, f2 = st.columns(2)
start = f1.date_input("Start date", value=today - timedelta(days=30))
end = f2.date_input("End date", value=today)
start_str = start.isoformat() if start else None
end_str = end.isoformat() if end else None
range_text = f"{start_str or 'all time'} to {end_str or 'today'}"

# ---------------------------------------------------------------------------
# Overall
# ---------------------------------------------------------------------------
overall = get_overall_summary()
if overall:
    st.subheader("Overall attendance (all sessions)")
    st.dataframe(overall, hide_index=True, width="stretch")
    download_pair("overall_attendance", overall, "Overall Attendance")
else:
    st.info("No attendance data yet.")

# ---------------------------------------------------------------------------
# Subject-wise
# ---------------------------------------------------------------------------
st.subheader("Subject-wise attendance")
subjects = get_subject_summaries(start_str, end_str)
if subjects:
    st.dataframe(subjects, hide_index=True, width="stretch")
    download_pair(
        "subject_attendance",
        subjects,
        "Subject-wise Attendance",
        subtitle=range_text,
    )
else:
    st.caption("No sessions in this date range.")

# ---------------------------------------------------------------------------
# Daily
# ---------------------------------------------------------------------------
st.subheader("Daily attendance")
daily = get_period_summaries("daily", start_str, end_str)
if daily:
    st.dataframe(daily, hide_index=True, width="stretch")
    download_pair("daily_attendance", daily, "Daily Attendance", subtitle=range_text)
else:
    st.caption("No sessions in this date range.")

# ---------------------------------------------------------------------------
# Monthly
# ---------------------------------------------------------------------------
st.subheader("Monthly attendance")
monthly = get_period_summaries("monthly", start_str, end_str)
if monthly:
    st.dataframe(monthly, hide_index=True, width="stretch")
    download_pair("monthly_attendance", monthly, "Monthly Attendance", subtitle=range_text)
else:
    st.caption("No sessions in this date range.")

# ---------------------------------------------------------------------------
# Session detail
# ---------------------------------------------------------------------------
st.subheader("Session list")
sessions = get_session_summaries(start_str, end_str)
if sessions:
    st.dataframe(sessions, hide_index=True, width="stretch")
    download_pair("session_summary", sessions, "Session Summary", subtitle=range_text)
else:
    st.caption("No sessions in this date range.")

# ---------------------------------------------------------------------------
# AI model performance, fairness and explainability
# ---------------------------------------------------------------------------
st.divider()
st.subheader("AI model performance monitoring")
performance = get_recognition_performance(start_str, end_str)
p1, p2, p3, p4 = st.columns(4)
p1.metric("Decisions logged", performance["total"])
p2.metric("Accepted", performance["accepted"])
p3.metric("Rejected", performance["rejected"])
p4.metric("Acceptance rate", f"{performance['acceptance_rate']}%")
q1, q2 = st.columns(2)
q1.metric("Average confidence (accepted)", performance["avg_accepted_confidence"])
q2.metric("Average confidence (rejected)", performance["avg_rejected_confidence"])
if performance["total"] == 0:
    st.caption(
        "No recognition decisions logged yet. Open the Live Recognition or "
        "Attendance page and run one scan."
    )
else:
    st.caption(
        "Lower LBPH confidence is better. Accepted decisions should be clearly "
        "below the configured threshold; rejected ones should be above it."
    )

st.subheader("Fairness monitoring across classes")
fairness = get_fairness_report(start_str, end_str)
if fairness:
    st.dataframe(fairness, hide_index=True, width="stretch")
    st.caption(
        "A large negative gap means that class is rejected more often than the "
        "overall average. Investigate lighting or photo quality for that group."
    )
    try:
        import pandas as pd

        chart = pd.DataFrame(fairness).set_index("class_name")["acceptance_rate"]
        st.bar_chart(chart)
    except Exception:
        pass
else:
    st.caption("No class-labelled recognition decisions in this range yet.")

st.subheader("Explainable AI attendance decisions")
recent_events = [dict(row) for row in get_recent_recognition_events(limit=100)]
if recent_events:
    st.dataframe(
        [
            {
                "time": row["created_at"],
                "student": row["predicted_label"],
                "roll": row["roll_number"] or "-",
                "class": row["class_name"] or "-",
                "confidence": row["confidence"],
                "threshold": row["threshold"],
                "decision": "Accepted" if row["accepted"] else "Rejected",
                "reason": row["reason"],
                "explanation": row["explanation"],
            }
            for row in recent_events
        ],
        hide_index=True,
        width="stretch",
    )
else:
    st.caption(
        "Every scan now records why a face was accepted or rejected. Run a scan "
        "to populate this table."
    )
