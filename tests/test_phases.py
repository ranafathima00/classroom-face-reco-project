"""Automated tests for the Phase 7-11 features.

Run:
    ./.venv/Scripts/python.exe -m pytest -q
"""

import pyotp

import database as db
from config import MAX_LOGIN_ATTEMPTS


def _student(
    roll="T001",
    name="Test Student",
    klass="TEST-CLASS",
    contact="parent@example.com",
    student_contact="student@example.com",
):
    return db.save_registration(
        name,
        roll,
        klass,
        [],
        guardian_name="Guardian",
        guardian_contact=contact,
        student_contact=student_contact,
        consent_given=True,
        consent_note="pytest consent",
    )


# ---------------------------------------------------------------------------
# Phase 7: login, lockout, 2FA
# ---------------------------------------------------------------------------
def test_login_lockout_and_reset():
    db.create_user("lockuser", "secret1", "teacher")

    for _ in range(MAX_LOGIN_ATTEMPTS - 1):
        result = db.attempt_login("lockuser", "wrong")
        assert result["status"] == "invalid"

    locked = db.attempt_login("lockuser", "wrong")
    assert locked["status"] == "locked"

    # Correct password is still refused while locked.
    assert db.attempt_login("lockuser", "secret1")["status"] == "locked"

    # An admin reset clears the lock.
    db.reset_password("lockuser", "secret2", "teacher")
    assert db.attempt_login("lockuser", "secret2")["status"] == "ok"


def test_two_factor_login():
    db.create_user("totpuser", "secret1", "teacher")
    user = next(u for u in db.list_users() if u["username"] == "totpuser")
    secret = pyotp.random_base32()
    db.enable_totp(user["id"], secret, username="totpuser")

    first = db.attempt_login("totpuser", "secret1")
    assert first["status"] == "totp_required"

    code = pyotp.TOTP(secret).now()
    assert db.verify_totp(user["id"], code) is True
    assert db.verify_totp(user["id"], "000000") is False

    done = db.record_successful_login(user["id"], "10.0.0.5", "pytest")
    assert done["status"] == "ok"


def test_audit_log_records_actions():
    db.create_user("audituser", "secret1", "admin")
    db.attempt_login("audituser", "secret1")
    actions = [row["action"] for row in db.list_audit_log()]
    assert "LOGIN" in actions


# ---------------------------------------------------------------------------
# Phase 8: consent and biometric deletion
# ---------------------------------------------------------------------------
def test_consent_and_withdrawal():
    student_id = _student("T010")
    row = next(r for r in db.get_consent_overview() if r["id"] == student_id)
    assert row["consent_given"] == 1
    assert row["guardian_contact"] == "parent@example.com"

    result = db.withdraw_consent(student_id, note="test withdrawal", username="tester")
    assert result["name"] == "Test Student"

    row = next(r for r in db.get_consent_overview() if r["id"] == student_id)
    assert row["consent_given"] == 0
    assert row["biometric_deleted_at"] is not None

    events = [e["action"] for e in db.list_consent_events(student_id)]
    assert "CONSENT_GIVEN" in events
    assert "CONSENT_WITHDRAWN" in events


# ---------------------------------------------------------------------------
# Phase 9: parent notifications through the attendance flow
# ---------------------------------------------------------------------------
def test_parent_notifications_on_late_and_absent():
    _student("T020", "Late Kid", contact="late@example.com")
    _student("T021", "Absent Kid", contact="absent@example.com")
    session_id = db.create_session(
        "Math", "TEST-CLASS", "2026-01-01 09:00:00", "2026-01-01 10:00:00", 5
    )

    # Arriving 10 minutes after start is late.
    result = db.mark_seen(
        session_id,
        "T020",
        "2026-01-01 09:10:00",
        5,
        "2026-01-01 09:00:00",
    )
    assert result["status"] == "Late"

    db.end_session(session_id)

    parent_events = [
        row["event_type"] for row in db.list_notifications(audience="parent", limit=50)
    ]
    assert "LATE_ARRIVAL" in parent_events
    assert "ABSENT" in parent_events

    # Absent students are also alerted directly and their teacher gets a row.
    student_events = [
        row["event_type"] for row in db.list_notifications(audience="student", limit=50)
    ]
    assert "ABSENT" in student_events
    teacher_events = [
        row["event_type"] for row in db.list_notifications(audience="teacher", limit=50)
    ]
    assert "ABSENT" in teacher_events


def test_left_early_creates_parent_message():
    _student("T030", "Leaver", contact="leave@example.com")
    session_id = db.create_session(
        "Science", "TEST-CLASS", "2026-01-01 09:00:00", "2026-01-01 10:00:00", 5
    )
    db.mark_seen(
        session_id, "T030", "2026-01-01 09:00:00", 5, "2026-01-01 09:00:00"
    )
    db.mark_exit_alert(
        session_id, "T030", "2026-01-01 09:20:00", "2026-01-01 09:15:00"
    )
    assert db.mark_left_early(session_id, "T030", "2026-01-01 09:30:00")

    events = [
        row["event_type"] for row in db.list_notifications(audience="parent", limit=50)
    ]
    assert "LEFT_EARLY" in events
    assert "EXIT_ALERT" in events


def test_daily_summary_counts():
    _student("T040", "Summary Kid", contact="summary@example.com")
    session_id = db.create_session(
        "English", "TEST-CLASS", "2026-02-02 09:00:00", "2026-02-02 10:00:00", 5
    )
    db.mark_seen(
        session_id, "T040", "2026-02-02 09:00:00", 5, "2026-02-02 09:00:00"
    )
    summary = db.generate_daily_summary("2026-02-02")
    assert summary["sessions"] >= 1
    assert summary["present"] >= 1
    assert summary["parent_messages"] >= 1


# ---------------------------------------------------------------------------
# Phase 10: occupancy
# ---------------------------------------------------------------------------
def test_occupancy_after_seen():
    _student("T050", "Present Kid")
    session_id = db.create_session(
        "Art", "TEST-CLASS", "2026-03-03 09:00:00", "2026-03-03 10:00:00", 5
    )
    db.mark_seen(
        session_id, "T050", "2026-03-03 09:00:00", 5, "2026-03-03 09:00:00"
    )
    occupancy = db.get_occupancy(session_id, window_minutes=60 * 24 * 365)
    assert occupancy["total"] == 1
    assert occupancy["in_room"] == 1

# ---------------------------------------------------------------------------
# Checklist additions: student ID, exit time, attendance history
# ---------------------------------------------------------------------------
def test_student_code_and_history():
    student_id = db.save_registration(
        "Code Student", "C001", "CSE-A", [], student_code="SID-001",
        consent_given=True, consent_note="pytest",
    )
    rows = [dict(r) for r in db.list_students()]
    assert any(r["student_code"] == "SID-001" for r in rows)

    # duplicate student code rejected
    try:
        db.save_registration("Other", "C002", "CSE-A", [], student_code="SID-001", consent_given=True)
        assert False, "expected duplicate student_code error"
    except Exception as exc:
        assert "already" in str(exc).lower()

    # update student code
    db.update_student(student_id, "Code Student", "C001", "CSE-A", student_code="SID-001X")
    rows = [dict(r) for r in db.list_students()]
    assert any(r["student_code"] == "SID-001X" for r in rows)

    # history + exit time
    session_id = db.create_session("Maths", "CSE-A", "2026-01-01 09:00:00", "2026-01-01 10:00:00", 10)
    db.mark_seen(session_id, "C001", "2026-01-01 09:05:00", 10, "2026-01-01 09:00:00")
    db.mark_exit_alert(session_id, "C001", "2026-01-01 09:30:00", "2026-01-01 09:20:00")
    report = db.get_session_report(session_id)
    assert report[0]["exit_time"] == "2026-01-01 09:20:00"

    history = db.get_student_attendance_history(student_id)
    assert len(history) == 1
    assert history[0]["subject"] == "Maths"
    assert history[0]["exit_time"] == "2026-01-01 09:20:00"

def test_student_dashboard_account_and_summary():
    sid = db.save_registration(
        "Dashboard Student", "D001", "CSE-A", [], student_code="SID-DASH",
        student_contact="dash@example.com",
        consent_given=True, consent_note="pytest",
    )
    account_id = db.create_user("dashstudent", "pass1", "student", student_id=sid)
    assert account_id

    result = db.attempt_login("dashstudent", "pass1")
    assert result["status"] == "ok"
    assert result["user"]["role"] == "student"
    assert result["user"]["student_id"] == sid

    db.create_session(
        "Physics", "CSE-A", "2026-02-01 09:00:00", "2026-02-01 10:00:00", 10
    )
    summary = db.get_student_summary(sid)
    assert summary["total"] == 1
    assert summary["absent"] == 1

    # A student can only have one login account.
    try:
        db.create_user("dashstudent2", "pass1", "student", student_id=sid)
        assert False, "expected already-linked error"
    except ValueError as exc:
        assert "already" in str(exc).lower()

    # Student messages are isolated by student id.
    db.push_student_notification(sid, None, "TEST", "hello")
    rows = db.list_notifications(audience="student", student_id=sid, limit=10)
    assert any(r["message"] == "hello" for r in rows)

def test_staff_face_login_enrollment_rows():
    db.create_user("faceadmin", "pass1", "admin")
    user = next(u for u in db.list_users() if u["username"] == "faceadmin")
    assert user["face_login_enabled"] == 0

    db.set_face_login(user["id"], True, username="faceadmin")
    assert db.get_user(user["id"])["face_login_enabled"] == 1

    db.add_staff_face(user["id"], "data/staff_faces/fake.jpg")
    assert db.count_staff_faces(user["id"]) == 1
    assert len(db.list_staff_faces(user["id"])) == 1

    paths = db.delete_staff_faces(user["id"])
    assert paths == ["data/staff_faces/fake.jpg"]
    assert db.count_staff_faces(user["id"]) == 0
    assert db.get_user(user["id"])["face_login_enabled"] == 0


def test_fingerprint_login_credential_rows():
    db.create_user("fpadmin", "pass1", "admin")
    user = next(u for u in db.list_users() if u["username"] == "fpadmin")
    assert user["fingerprint_enabled"] == 0

    db.add_webauthn_credential(
        user["id"], "cred-abc", b"public-key", 0, label="Test fingerprint"
    )
    assert db.count_webauthn_credentials(user["id"]) == 1
    row = db.get_webauthn_credential("cred-abc")
    assert row["public_key"] == b"public-key"

    db.update_webauthn_use("cred-abc", 7)
    assert db.get_webauthn_credential("cred-abc")["sign_count"] == 7

    db.set_fingerprint_login(user["id"], True, username="fpadmin")
    assert db.get_user(user["id"])["fingerprint_enabled"] == 1
    assert db.get_user_by_username("fpadmin")["id"] == user["id"]

    removed = db.delete_webauthn_credentials(user["id"])
    assert removed == 1
    assert db.count_webauthn_credentials(user["id"]) == 0
    assert db.get_user(user["id"])["fingerprint_enabled"] == 0


def test_pwa_manifest_and_shell():
    import pwa_app

    manifest = pwa_app.MANIFEST
    assert manifest["name"] == "Classroom Attendance"
    assert manifest["start_url"] == "/"
    assert manifest["scope"] == "/"
    assert manifest["display"] == "standalone"
    sizes = {icon["sizes"] for icon in manifest["icons"]}
    assert {"192x192", "512x512"} <= sizes

    html = pwa_app._index_html()
    assert 'rel="manifest"' in html
    assert "/manifest.webmanifest" in html
    assert "/sw.js" in html
    assert html.count("</head>") == 1
