"""Classroom environment (CO2) monitoring.

CO2 is a good proxy for ventilation and concentration. This page connects the
attendance app to a classroom sensor in three ways:

1. Manual entry (works with any sensor that has a small display),
2. CSV import (for a logger that exports readings),
3. An HTTP IoT endpoint set with CO2_IOT_URL, or a built-in demo simulator.

Poor air raises a CO2_ALERT notification for admins/teachers, and the automatic
lecture summary includes the lesson's CO2 average and peak.
"""

import csv
import io
import json
import random
import urllib.request
from datetime import datetime

import pandas as pd
import streamlit as st

from auth import require_login
from config import CO2_DANGER_PPM, CO2_IOT_URL, CO2_ROOM, CO2_WARN_PPM
from database import (
    add_co2_reading,
    co2_level,
    co2_stats,
    latest_co2_reading,
    list_co2_readings,
)


user = require_login(roles=["admin", "teacher"])

st.title("Classroom Environment (CO2)")
st.caption(
    "IoT monitoring for ventilation and concentration. Values under "
    f"{CO2_WARN_PPM:.0f} ppm are healthy; above {CO2_DANGER_PPM:.0f} ppm needs "
    "immediate ventilation."
)

# ---------------------------------------------------------------------------
# Current status
# ---------------------------------------------------------------------------
latest = latest_co2_reading()
if latest is not None:
    level = co2_level(latest["ppm"])
    if level["key"] == "danger":
        st.error(
            f"Latest reading: {latest['ppm']:.0f} ppm in {latest['classroom']} "
            f"({level['label']}). {level['advice']}"
        )
    elif level["key"] == "poor":
        st.warning(
            f"Latest reading: {latest['ppm']:.0f} ppm in {latest['classroom']} "
            f"({level['label']}). {level['advice']}"
        )
    else:
        st.success(
            f"Latest reading: {latest['ppm']:.0f} ppm in {latest['classroom']} "
            f"({level['label']}). {level['advice']}"
        )
    m1, m2, m3, m4 = st.columns(4)
    stats = co2_stats(hours=8)
    m1.metric("Latest", f"{latest['ppm']:.0f} ppm")
    m2.metric("Average (8h)", f"{stats['avg_ppm']:.0f} ppm")
    m3.metric("Peak (8h)", f"{stats['max_ppm']:.0f} ppm")
    m4.metric("Readings (8h)", stats["total"])
else:
    st.info(
        "No CO2 readings yet. Add one below, import a CSV, or use the demo "
        "simulator to see how the monitoring behaves."
    )

manual_tab, csv_tab, iot_tab, history_tab = st.tabs(
    ["Manual entry", "CSV import", "IoT / sensor", "History and chart"]
)

# ---------------------------------------------------------------------------
# Manual entry
# ---------------------------------------------------------------------------
with manual_tab:
    with st.form("co2_manual_form"):
        c1, c2, c3 = st.columns(3)
        ppm = c1.number_input(
            "CO2 (ppm)", min_value=300.0, max_value=5000.0, value=800.0, step=10.0
        )
        temperature = c2.number_input(
            "Temperature (C, optional)", min_value=-20.0, max_value=60.0, value=24.0
        )
        humidity = c3.number_input(
            "Humidity (%, optional)", min_value=0.0, max_value=100.0, value=45.0
        )
        room = st.text_input("Classroom", value=CO2_ROOM)
        recorded_at = st.text_input(
            "Recorded at (YYYY-MM-DD HH:MM:SS)",
            value=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
        submitted = st.form_submit_button("Save reading", type="primary")
        if submitted:
            try:
                datetime.strptime(recorded_at, "%Y-%m-%d %H:%M:%S")
                result = add_co2_reading(
                    ppm,
                    classroom=room,
                    temperature_c=temperature,
                    humidity_pct=humidity,
                    source="manual",
                    recorded_at=recorded_at,
                    username=user["username"],
                )
                st.success(
                    f"Saved {result['ppm']:.0f} ppm ({result['level']['label']})."
                )
                st.rerun()
            except Exception as exc:
                st.error(f"Could not save reading: {exc}")

# ---------------------------------------------------------------------------
# CSV import
# ---------------------------------------------------------------------------
with csv_tab:
    st.write(
        "Upload a CSV with a `ppm` column. Optional columns: `recorded_at`, "
        "`classroom`, `temperature_c`, `humidity_pct`, `source`."
    )
    with st.form("co2_csv_form"):
        uploaded = st.file_uploader("CO2 readings CSV", type=["csv"])
        import_clicked = st.form_submit_button("Import readings")
    if import_clicked:
        if uploaded is None:
            st.warning("Choose a CSV file first.")
        else:
            text = uploaded.getvalue().decode("utf-8-sig", errors="replace")
            reader = csv.DictReader(io.StringIO(text))
            saved = 0
            skipped = 0
            errors = []
            for line_no, row in enumerate(reader, start=2):
                raw = (row.get("ppm") or "").strip()
                try:
                    value = float(raw)
                except ValueError:
                    skipped += 1
                    if len(errors) < 5:
                        errors.append(f"line {line_no}: missing/invalid ppm")
                    continue
                try:
                    add_co2_reading(
                        value,
                        classroom=(row.get("classroom") or CO2_ROOM).strip(),
                        temperature_c=float(row["temperature_c"])
                        if row.get("temperature_c")
                        else None,
                        humidity_pct=float(row["humidity_pct"])
                        if row.get("humidity_pct")
                        else None,
                        source=(row.get("source") or "csv").strip(),
                        recorded_at=(row.get("recorded_at") or "").strip() or None,
                        username=user["username"],
                        create_alert=False,
                    )
                    saved += 1
                except Exception as exc:
                    skipped += 1
                    if len(errors) < 5:
                        errors.append(f"line {line_no}: {exc}")
            st.success(f"Imported {saved} reading(s); skipped {skipped}.")
            for message in errors:
                st.caption(message)

# ---------------------------------------------------------------------------
# IoT endpoint / simulator
# ---------------------------------------------------------------------------
with iot_tab:
    st.write(
        "Connect a real sensor by setting `CO2_IOT_URL` to an HTTP endpoint that "
        "returns JSON like `{\"ppm\": 850, \"temperature_c\": 24.1, "
        "\"humidity_pct\": 45}`."
    )
    if CO2_IOT_URL:
        st.code(CO2_IOT_URL)
        if st.button("Fetch reading from IoT endpoint", type="primary"):
            try:
                with urllib.request.urlopen(CO2_IOT_URL, timeout=6) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                value = payload.get("ppm", payload.get("co2"))
                if value is None:
                    raise ValueError("JSON did not contain a ppm/co2 value.")
                result = add_co2_reading(
                    float(value),
                    classroom=(payload.get("classroom") or CO2_ROOM),
                    temperature_c=payload.get("temperature_c"),
                    humidity_pct=payload.get("humidity_pct"),
                    source="iot",
                    username=user["username"],
                )
                st.success(
                    f"Fetched {result['ppm']:.0f} ppm "
                    f"({result['level']['label']})."
                )
                st.rerun()
            except Exception as exc:
                st.error(f"IoT fetch failed: {exc}")
    else:
        st.caption("No CO2_IOT_URL is configured, so only manual/simulated data is available.")

    st.divider()
    st.write("No sensor yet? Generate a realistic demo reading:")
    if st.button("Simulate a sensor reading"):
        base = 700 + (datetime.now().minute % 12) * 25
        value = base + random.randint(-80, 520)
        if value > CO2_DANGER_PPM and random.random() < 0.5:
            value = CO2_WARN_PPM + random.randint(0, 80)
        result = add_co2_reading(
            value,
            classroom=CO2_ROOM,
            temperature_c=round(23 + random.random() * 4, 1),
            humidity_pct=round(40 + random.random() * 15, 1),
            source="simulator",
            username=user["username"],
        )
        st.success(
            f"Simulated {result['ppm']:.0f} ppm ({result['level']['label']})."
        )
        st.rerun()

# ---------------------------------------------------------------------------
# History and chart
# ---------------------------------------------------------------------------
with history_tab:
    h1, h2 = st.columns(2)
    hours = h1.slider("Show last N hours", 1, 72, 8)
    rooms = ["All"] + sorted(
        {row["classroom"] for row in list_co2_readings(limit=500)}
    )
    room_choice = h2.selectbox("Classroom", rooms)
    room_filter = None if room_choice == "All" else room_choice
    stats = co2_stats(hours=hours, classroom=room_filter)
    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Readings", stats["total"])
    s2.metric("Average", f"{stats['avg_ppm']:.0f} ppm")
    s3.metric("Peak", f"{stats['max_ppm']:.0f} ppm")
    s4.metric("Lowest", f"{stats['min_ppm']:.0f} ppm")

    rows = [dict(r) for r in list_co2_readings(limit=500, classroom=room_filter)]
    if rows:
        frame = pd.DataFrame(rows)
        frame["recorded_at"] = pd.to_datetime(frame["recorded_at"])
        frame = frame.sort_values("recorded_at")
        frame = frame.set_index("recorded_at")
        st.line_chart(frame[["ppm"]])
        st.dataframe(
            rows,
            hide_index=True,
            width="stretch",
        )
        csv_bytes = pd.DataFrame(rows).to_csv(index=False).encode("utf-8")
        st.download_button(
            "Download CO2 readings CSV",
            data=csv_bytes,
            file_name="co2_readings.csv",
            mime="text/csv",
        )
    else:
        st.caption("No readings for this filter yet.")
