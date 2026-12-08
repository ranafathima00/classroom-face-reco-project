"""Privacy page (Phase 8).

Consent management, withdrawal, and biometric retention/deletion.
Attendance records are kept after withdrawal (they are not biometric data),
but the face photos and their database rows are removed.
"""

import streamlit as st

from auth import require_login
from config import RETENTION_DAYS
from database import (
    get_consent_overview,
    list_consent_events,
    purge_expired_biometrics,
    record_consent,
    update_student_contacts,
    withdraw_consent,
)


user = require_login(roles=["admin", "teacher"])
is_admin = user["role"] == "admin"

st.title("Privacy and Consent")
st.caption(
    "Biometric data is only stored with consent and can be withdrawn at any time."
)

overview = [dict(row) for row in get_consent_overview()]

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
total = len(overview)
consented = sum(1 for row in overview if row["consent_given"])
withdrawn = sum(1 for row in overview if row["biometric_deleted_at"])
c1, c2, c3 = st.columns(3)
c1.metric("Students", total)
c2.metric("Consent on file", consented)
c3.metric("Biometrics deleted", withdrawn)

st.info(
    f"Retention policy: biometric photos are reviewed after **{RETENTION_DAYS} "
    "days** (configurable with `BIOMETRIC_RETENTION_DAYS`)."
)

if overview:
    st.subheader("Consent register")
    st.dataframe(overview, hide_index=True, width="stretch")
else:
    st.caption("No students registered yet.")

st.divider()

# ---------------------------------------------------------------------------
# Manage one student
# ---------------------------------------------------------------------------
st.subheader("Manage consent")
if not overview:
    st.stop()

labels = {
    f"{row['name']} ({(row['student_code'] or row['roll_number'])}) - "
    f"{'consent' if row['consent_given'] else 'withdrawn'}": row
    for row in overview
}
choice = st.selectbox("Student", list(labels.keys()))
student = labels[choice]

with st.expander("Edit guardian / student contact details"):
    st.caption(
        "Contacts are used for parent and student notifications. Existing "
        "students registered before Phase 9 need their contacts added here."
    )
    with st.form("edit_contacts_form"):
        guardian_name = st.text_input(
            "Guardian name", value=student["guardian_name"] or ""
        )
        guardian_contact = st.text_input(
            "Guardian email/phone", value=student["guardian_contact"] or ""
        )
        student_contact = st.text_input(
            "Student email/phone", value=student["student_contact"] or ""
        )
        if st.form_submit_button("Save contacts"):
            update_student_contacts(
                student["id"],
                guardian_name=guardian_name,
                guardian_contact=guardian_contact,
                student_contact=student_contact,
                username=user["username"],
            )
            st.success("Contact details updated.")
            st.rerun()

col_a, col_b = st.columns(2)

with col_a:
    st.markdown("**Record consent**")
    with st.form("record_consent_form"):
        note = st.text_input(
            "Note",
            value=student["consent_note"] or "Guardian signed consent form",
        )
        if st.form_submit_button("Record consent"):
            record_consent(student["id"], note=note, username=user["username"])
            st.success(f"Consent recorded for {student['name']}.")
            st.rerun()

with col_b:
    st.markdown("**Withdraw consent and delete biometrics**")
    st.caption(
        "This deletes the student's face photos permanently. Rebuild the "
        "recognition model afterwards. Attendance history is kept."
    )
    with st.form("withdraw_consent_form"):
        reason = st.text_input("Reason", value="Guardian request")
        confirm = st.checkbox("I understand the photos will be deleted.")
        if st.form_submit_button("Withdraw and delete", disabled=not confirm):
            result = withdraw_consent(
                student["id"], note=reason, username=user["username"]
            )
            st.success(
                f"Consent withdrawn for {result['name']}. Deleted "
                f"{result['deleted_files']} photo(s); {result['missing_files']} "
                "were already missing."
            )
            st.warning("Rebuild the recognition model on the Recognition page.")
            st.rerun()

st.divider()

# ---------------------------------------------------------------------------
# Retention purge
# ---------------------------------------------------------------------------
st.subheader("Retention cleanup")
if not is_admin:
    st.caption("Only an admin can run the retention cleanup.")
else:
    st.write(
        "Deletes photos for consents older than the retention period. "
        "Run this during a maintenance window, then rebuild the model."
    )
    days = st.number_input(
        "Delete biometrics older than (days)",
        min_value=1,
        max_value=3650,
        value=int(RETENTION_DAYS) or 365,
        step=30,
    )
    if st.button("Run retention cleanup"):
        reports = purge_expired_biometrics(int(days), username=user["username"])
        if reports:
            for report in reports:
                st.write(
                    f"- {report['name']} ({report['roll_number']}): "
                    f"{report['deleted_files']} photo(s) deleted"
                )
            st.warning("Rebuild the recognition model on the Recognition page.")
        else:
            st.success("No expired consents found. Nothing was deleted.")

st.divider()

# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------
st.subheader("Consent history")
events = list_consent_events(limit=200)
if events:
    st.dataframe([dict(row) for row in events], hide_index=True, width="stretch")
else:
    st.caption("No consent events yet.")
