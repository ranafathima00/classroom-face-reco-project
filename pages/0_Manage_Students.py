"""Manage registered students.

Use this page to review students and delete broken/old registrations.
Deleting a student removes their database rows and saved face photos.
"""

import streamlit as st

from database import delete_student, list_students
from recognition import model_status


st.title("Manage Students")
st.caption("Review registered students. Delete broken entries before re-registering.")

ready, status = model_status()
st.info(status)

rows = [dict(r) for r in list_students()]

if not rows:
    st.warning("No students registered yet.")
    st.stop()

st.dataframe(rows, hide_index=True, use_container_width=True)

st.subheader("Delete a student")
options = {
    f"{r['roll_number']} - {r['name']} ({r['class_name']})": r["id"] for r in rows
}
choice = st.selectbox("Select student", list(options.keys()))
confirm = st.checkbox("I understand this will delete the student's photos and DB records.")

if st.button("Delete selected student", type="primary", disabled=not confirm):
    try:
        report = delete_student(options[choice])
        st.success(
            f"Deleted {report['name']} ({report['roll_number']}). "
            f"Removed files: {report['deleted_files']}, missing files: {report['missing_files']}."
        )
        st.warning("If you had a trained model, rebuild it from the Phase 2 page.")
        st.rerun()
    except Exception as exc:
        st.error(str(exc))
