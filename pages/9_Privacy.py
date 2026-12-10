"""Privacy page (Phase 8).

Consent management, withdrawal, and biometric retention/deletion.
Attendance records are kept after withdrawal (they are not biometric data),
but the face photos and their database rows are removed.
"""

import streamlit as st

from auth import require_login
from config import RETENTION_DAYS
from database import (
    erase_all_face_biometrics,
    get_consent_overview,
    get_privacy_summary,
    get_retention_status,
    list_consent_events,
    maybe_auto_purge_biometrics,
    purge_expired_biometrics,
    record_consent,
    update_student_contacts,
    withdraw_consent,
)
from permissions import can
from recognition import ensure_model, reset_model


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

# ---------------------------------------------------------------------------
# Privacy-preserving face processing
# ---------------------------------------------------------------------------
privacy = get_privacy_summary()
st.subheader("Privacy-preserving face processing")
p1, p2, p3, p4 = st.columns(4)
p1.metric("Students with photos", privacy["students_with_biometrics"])
p2.metric("Student face photos", privacy["face_images"])
p3.metric("Staff face photos", privacy["staff_faces"])
p4.metric("Unknown-face images stored", privacy["unknown_images_stored"])
st.write(
    "All face detection and recognition runs on this laptop. Unknown faces are "
    "logged as a count/confidence row only, never as saved images, and every "
    "stored face crop is encrypted at rest. Withdrawing consent deletes the "
    "photos and their database rows."
)
if privacy["unknown_faces_logged"]:
    st.caption(
        f"{privacy['unknown_faces_logged']} unknown-face event(s) recorded "
        "without storing a photo."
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
        "This deletes the student's face photos permanently. The recognition "
        "model refreshes automatically. Attendance history is kept."
    )
    with st.form("withdraw_consent_form"):
        reason = st.text_input("Reason", value="Guardian request")
        confirm = st.checkbox("I understand the photos will be deleted.")
        if st.form_submit_button("Withdraw and delete", disabled=not confirm):
            result = withdraw_consent(
                student["id"], note=reason, username=user["username"]
            )
            reset_model()
            ensure_model(force=True)
            st.success(
                f"Consent withdrawn for {result['name']}. Deleted "
                f"{result['deleted_files']} photo(s); {result['missing_files']} "
                "were already missing. The recognition model was refreshed."
            )
            st.rerun()

st.divider()

# ---------------------------------------------------------------------------
# Retention purge
# ---------------------------------------------------------------------------
st.subheader("Automatic biometric deletion")
if not is_admin:
    st.caption("Only an admin can change retention cleanup.")
else:
    retention = get_retention_status(RETENTION_DAYS)
    r1, r2 = st.columns(2)
    r1.metric("Policy", f"{retention['retention_days']} days")
    r2.metric("Last automatic run", retention["last_run"] or "Never")
    st.write(
        "The app checks the retention policy automatically once per day and "
        "deletes expired face photos. You can also run it now."
    )
    if st.button("Run automatic retention check now"):
        result = maybe_auto_purge_biometrics(
            int(RETENTION_DAYS), username=user["username"]
        )
        if not result["ran"]:
            st.info(f"Cleanup skipped: {result['reason']}.")
        elif result["deleted_students"]:
            reset_model()
            ensure_model(force=True)
            st.success(
                f"Deleted biometrics for {result['deleted_students']} student(s). "
                "The recognition model was refreshed."
            )
        else:
            st.success("No expired consents found. Nothing was deleted.")
        st.rerun()

    st.write(
        "Or delete photos for consents older than a custom number of days:"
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
            reset_model()
            ensure_model(force=True)
            st.success("The recognition model was refreshed automatically.")
        else:
            st.success("No expired consents found. Nothing was deleted.")

    st.divider()
    st.subheader("Erase all stored face biometrics")
    st.caption(
        "Emergency privacy action: removes every student and staff face photo "
        "and disables staff face login. Attendance history is kept."
    )
    if can(user, "erase_biometrics"):
        with st.form("erase_all_biometrics"):
            confirm = st.checkbox(
                "I understand every stored face photo will be deleted."
            )
            if st.form_submit_button("Erase all face biometrics", disabled=not confirm):
                result = erase_all_face_biometrics(username=user["username"])
                reset_model()
                st.success(
                    f"Deleted {result['deleted_files']} photo(s); "
                    f"{result['missing_files']} were already missing. "
                    "The recognition model will rebuild when students are registered."
                )
                st.rerun()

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
