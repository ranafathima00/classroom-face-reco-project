"""Automated tests for the Phase 7-11 features.

Run:
    ./.venv/Scripts/python.exe -m pytest -q
"""

import pyotp
import pytest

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


# ---------------------------------------------------------------------------
# Advanced features: emergency, devices, integrity, AI monitoring, offline,
# retention, privacy, RBAC and database-change evidence.
# ---------------------------------------------------------------------------
def test_emergency_alert_flow():
    before = db.count_active_emergencies()
    alert_id = db.trigger_emergency(
        "Fire", "Smoke in the corridor", raised_by="pytest", location="Lab 1"
    )
    assert db.count_active_emergencies() == before + 1
    active = [dict(r) for r in db.list_emergency_alerts(active_only=True)]
    assert any(r["id"] == alert_id and r["alert_type"] == "Fire" for r in active)
    admin_alerts = [
        r["event_type"] for r in db.list_notifications(audience="admin", limit=50)
    ]
    assert "EMERGENCY" in admin_alerts
    assert db.resolve_emergency(alert_id, resolved_by="pytest") is True
    assert db.resolve_emergency(alert_id, resolved_by="pytest") is False
    assert db.count_active_emergencies() == before


def test_unknown_device_detection():
    db.create_user("deviceuser", "pass1", "teacher")
    user = next(u for u in db.list_users() if u["username"] == "deviceuser")
    first = db.register_login_device(user["id"], "device-aaa", "10.0.0.1", "Browser A")
    assert first["first"] is True and first["new"] is False
    again = db.register_login_device(user["id"], "device-aaa", "10.0.0.2", "Browser A")
    assert again["new"] is False
    second = db.register_login_device(user["id"], "device-bbb", "10.0.0.3", "Browser B")
    assert second["new"] is True

    result = db.record_successful_login(user["id"], "10.0.0.9", "Brand New Browser")
    assert result["status"] == "ok"
    assert result["suspicious"] is True
    alert_types = [
        r["event_type"] for r in db.list_notifications(audience="admin", limit=100)
    ]
    assert "UNKNOWN_DEVICE" in alert_types
    devices = [dict(r) for r in db.list_known_devices(user_id=user["id"])]
    assert len(devices) >= 3
    assert db.forget_device(devices[0]["id"], username="pytest") is True


def test_hash_chain_and_tamper_detection():
    sid = _student("T900", "Chain Student", klass="CHAIN-CLASS")
    session_id = db.create_session(
        "Chain", "CHAIN-CLASS", "2026-04-01 09:00:00", "2026-04-01 10:00:00", 5
    )
    db.mark_seen(session_id, "T900", "2026-04-01 09:01:00", 5, "2026-04-01 09:00:00")

    chain = db.verify_attendance_chain()
    assert chain["ok"] is True
    assert chain["records"] >= 1
    assert db.detect_tampering()["ok"] is True

    # Simulate someone editing the attendance table directly (outside the app).
    with db.db_connection() as conn:
        row = conn.execute(
            "SELECT a.id, a.status FROM attendance a WHERE a.session_id = ?",
            (session_id,),
        ).fetchone()
        original_status = row["status"]
        conn.execute(
            "UPDATE attendance SET status = 'Absent' WHERE id = ?", (row["id"],)
        )

    tampered = db.detect_tampering()
    assert tampered["ok"] is False
    assert tampered["mismatched_rows"]

    with db.db_connection() as conn:
        conn.execute(
            "UPDATE attendance SET status = ? WHERE id = ?",
            (original_status, row["id"]),
        )
    assert db.detect_tampering()["ok"] is True

    # Simulate editing a ledger record after it was written.
    with db.db_connection() as conn:
        ledger = conn.execute(
            "SELECT id, record_hash FROM attendance_ledger ORDER BY id DESC LIMIT 1"
        ).fetchone()
        conn.execute(
            "UPDATE attendance_ledger SET record_hash = 'deadbeef' WHERE id = ?",
            (ledger["id"],),
        )
    assert db.verify_attendance_chain()["ok"] is False
    with db.db_connection() as conn:
        conn.execute(
            "UPDATE attendance_ledger SET record_hash = ? WHERE id = ?",
            (ledger["record_hash"], ledger["id"]),
        )
    assert db.verify_attendance_chain()["ok"] is True


def test_recognition_performance_fairness_and_explainability():
    db.log_recognition_event(
        None, "Fair Child", 32.0, 70.0, True, "accepted",
        "Matched clearly below threshold.", class_name="FAIR-A", username="pytest",
    )
    db.log_recognition_event(
        None, "Unknown", 88.0, 70.0, False, "confidence too high",
        "Rejected because confidence was above the threshold.",
        class_name="FAIR-B", username="pytest",
    )
    performance = db.get_recognition_performance()
    assert performance["total"] >= 2
    assert performance["accepted"] >= 1
    assert performance["rejected"] >= 1
    fairness = {row["class_name"]: row for row in db.get_fairness_report()}
    assert "FAIR-A" in fairness and "FAIR-B" in fairness
    assert fairness["FAIR-A"]["accepted"] >= 1
    recent = [dict(r) for r in db.get_recent_recognition_events(limit=20)]
    assert any("threshold" in (r["explanation"] or "") for r in recent)


def test_offline_attendance_queue_sync():
    _student("T910", "Offline Kid", klass="OFFLINE-CLASS")
    session_id = db.create_session(
        "Offline", "OFFLINE-CLASS", "2026-05-01 09:00:00", "2026-05-01 10:00:00", 5
    )
    queued = db.queue_offline_mark(
        session_id, "T910", "2026-05-01 09:03:00", "Present"
    )
    assert queued
    assert db.count_offline_queue() >= 1
    result = db.sync_offline_queue(username="pytest")
    assert result["synced"] >= 1
    rows = {r["roll_number"]: dict(r) for r in db.list_session_attendance(session_id)}
    assert rows["T910"]["status"] == "Present"
    assert db.count_offline_queue() == 0


def test_retention_auto_purge_and_privacy_summary():
    assert db.maybe_auto_purge_biometrics(0)["ran"] is False
    first = db.maybe_auto_purge_biometrics(365)
    assert first["ran"] is True
    second = db.maybe_auto_purge_biometrics(365)
    assert second["ran"] is False
    summary = db.get_privacy_summary()
    assert summary["unknown_images_stored"] == 0
    assert "face_images" in summary and "students_with_biometrics" in summary


def test_role_based_access_control():
    import permissions

    assert permissions.has_permission("admin", "manage_users") is True
    assert permissions.has_permission("teacher", "manage_users") is False
    assert permissions.has_permission("teacher", "mark_attendance") is True
    assert permissions.has_permission("student", "mark_attendance") is False
    assert permissions.permissions_for("student") == {"view_own_dashboard"}
    matrix = permissions.permission_matrix()
    assert any(row["permission"] == "verify_integrity" for row in matrix)


def test_database_change_log_written_by_triggers():
    _student("T920", "Audit Kid", klass="AUDIT-CLASS")
    changes = [dict(r) for r in db.list_db_changes(limit=50, table_name="students")]
    assert any(row["detail"] == "T920" for row in changes)


# ---------------------------------------------------------------------------
# Multi-camera, CO2 monitoring and automatic lecture summary.
# ---------------------------------------------------------------------------
def test_multi_camera_configuration():
    from face_capture import configured_camera_indices

    indices = configured_camera_indices()
    assert isinstance(indices, list)
    assert indices, "at least one camera index must be configured"
    assert all(isinstance(i, int) for i in indices)
    assert len(indices) == len(set(indices)), "indexes should be unique"


def test_face_capture_stop_swallows_opencv_release_error():
    import cv2

    from face_capture import FaceCapture

    class FlakyCapture:
        released = False

        def release(self):
            self.released = True
            raise cv2.error("Unknown C++ exception from OpenCV code")

    camera = FaceCapture()
    flaky = FlakyCapture()
    camera.cap = flaky

    camera.stop()  # must not raise

    assert flaky.released
    assert camera.cap is None


class _FakeCaptureDevice:
    """Minimal stand-in for cv2.VideoCapture used by read_frame tests."""

    def __init__(self, results):
        self._results = list(results)
        self.released = False

    def read(self):
        if not self._results:
            return False, None
        return self._results.pop(0)

    def isOpened(self):
        return True

    def release(self):
        self.released = True


def test_read_frame_retries_brief_dropout(monkeypatch):
    import numpy as np

    from face_capture import FaceCapture

    frame = np.zeros((10, 10, 3), dtype=np.uint8)
    camera = FaceCapture()
    camera.cap = _FakeCaptureDevice(
        [(False, None), (False, None), (True, frame)]
    )
    monkeypatch.setattr("face_capture.time.sleep", lambda *_: None)

    result = camera.read_frame(attempts=3, delay=0)

    assert result is frame


def test_read_frame_reconnects_after_repeated_failure(monkeypatch):
    import numpy as np

    from face_capture import FaceCapture

    frame = np.zeros((10, 10, 3), dtype=np.uint8)
    camera = FaceCapture()
    camera.cap = _FakeCaptureDevice([(False, None)] * 5)
    reconnects = {"count": 0}

    def fake_reconnect():
        reconnects["count"] += 1
        camera.cap = _FakeCaptureDevice([(True, frame)])
        return True

    monkeypatch.setattr(camera, "_reconnect", fake_reconnect)
    monkeypatch.setattr("face_capture.time.sleep", lambda *_: None)

    result = camera.read_frame(attempts=3, delay=0)

    assert result is frame
    assert reconnects["count"] == 1


def test_read_frame_raises_only_after_reconnect_fails(monkeypatch):
    from face_capture import FaceCapture

    camera = FaceCapture()
    camera.cap = _FakeCaptureDevice([(False, None)] * 10)
    monkeypatch.setattr(camera, "_reconnect", lambda: False)
    monkeypatch.setattr("face_capture.time.sleep", lambda *_: None)

    with pytest.raises(RuntimeError, match="stopped responding"):
        camera.read_frame(attempts=3, delay=0)


def test_class_options_include_standard_and_existing_classes():
    from config import CLASS_OPTIONS, class_options

    expected = (
        "CSE-ICSB",
        "CSE-A",
        "CSE-B",
        "CSE-AIML",
        "MECH",
        "CIVIL",
        "BIOTECHNOLOGY",
    )
    for name in expected:
        assert name in CLASS_OPTIONS

    options = class_options("OLD-CLASS", "CSE-A", "", None)
    assert options[: len(CLASS_OPTIONS)] == list(CLASS_OPTIONS)
    assert "OLD-CLASS" in options
    assert options.count("CSE-A") == 1



def test_co2_monitoring_and_alert():
    assert db.co2_level(500)["key"] == "good"
    assert db.co2_level(900)["key"] == "fair"
    assert db.co2_level(1200)["key"] == "poor"
    assert db.co2_level(1600)["key"] == "danger"

    good = db.add_co2_reading(650, classroom="LAB-1", source="pytest")
    assert good["level"]["key"] == "good"
    assert good["id"]

    bad = db.add_co2_reading(
        1700, classroom="LAB-1", temperature_c=26.5, humidity_pct=50, source="pytest"
    )
    assert bad["level"]["key"] == "danger"

    latest = db.latest_co2_reading("LAB-1")
    assert latest is not None and latest["ppm"] == 1700

    stats = db.co2_stats(hours=24, classroom="LAB-1")
    assert stats["total"] >= 2
    assert stats["max_ppm"] >= 1700

    alert_types = [
        r["event_type"]
        for r in db.list_notifications(audience="admin", limit=100)
    ]
    assert "CO2_ALERT" in alert_types


def test_automatic_lecture_summary():
    _student("T930", "Summary Kid", klass="SUMMARY-CLASS")
    session_id = db.create_session(
        "Physics",
        "SUMMARY-CLASS",
        "2026-06-01 09:00:00",
        "2026-06-01 10:00:00",
        5,
    )
    db.mark_seen(
        session_id,
        "T930",
        "2026-06-01 09:02:00",
        5,
        "2026-06-01 09:00:00",
    )
    db.add_co2_reading(
        1100,
        classroom="SUMMARY-CLASS",
        source="pytest",
        recorded_at="2026-06-01 09:30:00",
        create_alert=False,
    )
    db.set_lecture_notes(session_id, "Covered Newton's second law.")

    summary = db.get_lecture_notes(session_id)
    assert "Newton" in summary

    from lecture_summary import generate_lecture_summary

    result = generate_lecture_summary(session_id)
    assert result["session_id"] == session_id
    assert result["stats"]["total"] >= 1
    assert result["stats"]["present"] + result["stats"]["late"] >= 1
    assert "Physics" in result["title"]
    assert "Newton" in result["summary"]
    assert result["co2"]["total"] >= 1
    assert result["markdown"].startswith("# ")
    assert result["highlights"]


# ---------------------------------------------------------------------------
# Front page HTML/CSS theme.
# ---------------------------------------------------------------------------
def test_front_page_theme_assets():
    from pathlib import Path

    import ui_theme

    css_path = Path(ui_theme.__file__).resolve().parent / "assets" / "theme.css"
    assert css_path.exists(), "assets/theme.css is required by the front page"

    css = ui_theme._css()
    assert ".cf-hero" in css
    assert ".cf-orb" in css
    assert ".cf-stat" in css
    assert ".cf-graph" in css
    assert ".cf-graph-metrics" in css
    assert ".cf-card" in css
    assert "stSidebarNavLink" in css
    assert "App-wide components" in css
    assert "stAlertContainer" in css
    assert "stDataFrame" in css
    assert "stFileUploaderDropzone" in css
    assert "stDownloadButton" in css
    assert ".cf-hero-grid" in css
    assert ".cf-hero-media" in css
    assert "@media" in css
    assert "prefers-reduced-motion" in css

    # The classroom assets are local, so the hero works offline.
    hero_image = css_path.parent / "classroom.svg"
    assert hero_image.exists(), "assets/classroom.svg backs the hero image"
    assert ui_theme.DEFAULT_HERO_IMAGE == hero_image
    picked = ui_theme.hero_image_path()
    assert picked.exists()
    assert picked.suffix.lower() in ui_theme._IMAGE_MIME
    if (css_path.parent / "classroom.jpg").exists():
        assert picked.name == "classroom.jpg"
    else:
        assert picked == hero_image
    assert ui_theme._image_data_uri(hero_image).startswith("data:image/svg+xml;base64,")
    assert ui_theme._image_data_uri(css_path.parent / "missing.png") == ""

    config = css_path.parent.parent / ".streamlit" / "config.toml"
    assert config.exists(), ".streamlit/config.toml sets the app palette"
    config_text = config.read_text(encoding="utf-8")
    assert "#7b6aa3" in config_text, "the app palette is pastel lavender"
    assert "#6366f1" not in config_text, "the old indigo palette is gone"


def test_hero_prefers_supplied_photo(tmp_path, monkeypatch):
    import ui_theme

    photo = tmp_path / "classroom.png"
    photo.write_bytes(b"\x89PNG\r\n\x1a\n sample")
    monkeypatch.setattr(ui_theme, "ASSETS_DIR", tmp_path)
    monkeypatch.setattr(ui_theme, "DEFAULT_HERO_IMAGE", tmp_path / "classroom.svg")

    assert ui_theme.hero_image_path() == photo
    assert ui_theme._image_data_uri(photo).startswith("data:image/png;base64,")

    photo.unlink()
    assert ui_theme.hero_image_path() == tmp_path / "classroom.svg"


def test_ui_theme_escapes_values():
    from html import escape

    import ui_theme

    # The helpers must escape anything that is not trusted text.
    sample = "<script>alert(1)</script>"
    assert escape(sample) == "&lt;script&gt;alert(1)&lt;/script&gt;"
    assert callable(ui_theme.inject_theme)
    assert callable(ui_theme.hero)
    assert callable(ui_theme.feature_cards)
    assert callable(ui_theme.site_header)
    assert callable(ui_theme.workflow)
    assert callable(ui_theme.callout)
    assert callable(ui_theme.site_footer)
    assert callable(ui_theme.trend_card)

    # Links and section anchors are escaped before they reach the page.
    links = ui_theme._action_links([("Register", "#registration")])
    assert 'href="#registration"' in links
    hostile = ui_theme._action_links([('"><script>x</script>', '"><script>y</script>')])
    assert "<script>" not in hostile
    header = ui_theme._section_header("Workflow", eyebrow="Steps", anchor="workflow")
    assert 'id="workflow"' in header
    assert "cf-kicker" in header


def test_trend_card_builds_a_smooth_chart(monkeypatch):
    import ui_theme

    points = ui_theme._trend_points([0, 50, 100], 700, 200, 14, 14, 16, 30)
    assert len(points) == 3
    assert points[0][1] == 170.0
    assert round(points[1][1]) == 93
    assert points[2][1] == 16.0
    assert ui_theme._trend_points([], 700, 200, 14, 14, 16, 30) == []

    path = ui_theme._smooth_path(points)
    assert path.startswith("M")
    assert path.count("C") == 2
    assert ui_theme._smooth_path([(10.0, 20.0)]) == "M10.0,20.0"

    # Handles are clamped so a flat-then-rising line never dips below the axis.
    flat = ui_theme._trend_points([0, 0, 100], 700, 200, 14, 14, 16, 30)
    clamped = ui_theme._smooth_path(flat, min_y=16, max_y=170)
    assert "195.7" not in clamped
    assert clamped.count("C") == 2

    captured = {}

    def fake_markdown(body, **kwargs):
        captured["body"] = body
        captured["kwargs"] = kwargs

    monkeypatch.setattr(ui_theme.st, "markdown", fake_markdown)
    ui_theme.trend_card(
        title="Pulse <x>",
        value="92%",
        series=[40, 60, 80],
        labels=["Mon", "Tue", "Wed"],
        metrics=[("Present", "12")],
        note="<b>note</b>",
    )
    body = captured["body"]
    assert "cf-graph" in body
    assert "cf-graph-line" in body
    assert "Pulse &lt;x&gt;" in body
    assert "<b>note</b>" not in body
    assert captured["kwargs"].get("unsafe_allow_html") is True


def test_ensure_model_builds_automatically_and_reuses(monkeypatch, tmp_path):
    import json

    import recognition

    calls = {"count": 0}

    def fake_train():
        calls["count"] += 1
        recognition.MODEL_PATH.write_text("model", encoding="utf-8")
        recognition.LABELS_PATH.write_text(
            json.dumps({"labels": {"1": {}}, "signature": "sig"}),
            encoding="utf-8",
        )
        return {
            "trained_images": 4,
            "photos": 1,
            "students": 1,
            "missing": [],
        }

    monkeypatch.setattr(recognition, "MODEL_PATH", tmp_path / "model.yml")
    monkeypatch.setattr(recognition, "LABELS_PATH", tmp_path / "labels.json")
    monkeypatch.setattr(recognition, "ensure_lbph_available", lambda: None)
    monkeypatch.setattr(recognition, "train_model", fake_train)
    monkeypatch.setattr(recognition, "_face_signature", lambda: "sig")

    ready, message = recognition.ensure_model()
    assert ready is True
    assert calls["count"] == 1
    assert "built" in message

    # A current model is reused instead of retraining on every page load.
    ready, message = recognition.ensure_model()
    assert ready is True
    assert calls["count"] == 1
    assert "ready" in message.lower()

    # New or changed face photos trigger a rebuild.
    monkeypatch.setattr(recognition, "_face_signature", lambda: "sig2")
    ready, _ = recognition.ensure_model()
    assert ready is True
    assert calls["count"] == 2


def test_phase2_page_removed_and_recognition_pages_auto_build():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert not (root / "pages" / "1_Phase2_Recognition.py").exists()

    for name in (
        "2_Phase3_Live_Recognition.py",
        "3_Phase4_Attendance.py",
        "4_Phase6_ExitAlerts.py",
    ):
        page = (root / "pages" / name).read_text(encoding="utf-8")
        assert "ensure_model" in page, f"{name} should build the model automatically"
        assert "Phase2" not in page
        assert "Phase 2" not in page


# ---------------------------------------------------------------------------
# Student Details page (pastel lavender profile).
# ---------------------------------------------------------------------------
def test_student_details_page_assets():
    from pathlib import Path

    import ui_student_details

    root = Path(ui_student_details.__file__).resolve().parent
    page = root / "pages" / "13_Student_Details.py"
    css_path = root / "assets" / "student_details.css"
    assert page.exists(), "pages/13_Student_Details.py renders the profile page"
    assert css_path.exists(), "assets/student_details.css is required"

    css = ui_student_details._css()
    assert "body:has(.cfd-root)" in css, "styles must stay page-scoped"
    assert ".cfd-card" in css
    assert ".cfd-name" in css
    assert ".cfd-photo" in css
    assert "@media" in css

    source = page.read_text(encoding="utf-8")
    assert "require_login" in source
    assert "profile_card" in source
    assert "update_student" in source

    assert callable(ui_student_details.inject_details_theme)
    assert callable(ui_student_details.profile_card)
    assert callable(ui_student_details.empty_card)


def test_student_details_name_and_photo_escaping():
    import ui_student_details

    sample = "Mitchell C. Shay"
    rendered = ui_student_details._name_html(sample)
    assert "Mitchell C." in rendered
    # The last word is muted with a span and the whole value is escaped.
    assert '<span class="cfd-soft">Shay</span>' in rendered

    hostile = '<b>Rana</b> "X"'
    escaped = ui_student_details._name_html(hostile)
    assert "<b>" not in escaped
    assert "&lt;b&gt;" in escaped
    assert "&quot;" in escaped


# ---------------------------------------------------------------------------
# Sleep and body-movement detection (OpenCV-only attention monitoring).
# ---------------------------------------------------------------------------
def test_attention_sleep_needs_closed_eyes_and_stillness():
    from datetime import datetime, timedelta

    from attention import AttentionMonitor

    start = datetime(2026, 7, 1, 9, 0, 0)
    monitor = AttentionMonitor(
        sleep_seconds=10, low_movement_seconds=60, movement_threshold=3.0
    )

    # One still, eyes-closed frame is only the beginning of the timer.
    assert monitor.update("T001", False, 0.4, start) == []

    # A blink that ends before the threshold must not alert.
    assert monitor.update("T001", True, 8.0, start + timedelta(seconds=3)) == []
    assert monitor.update("T001", False, 0.4, start + timedelta(seconds=4)) == []

    events = monitor.update(
        "T001", False, 0.4, start + timedelta(seconds=14)
    )
    assert [event["type"] for event in events] == ["SLEEP"]
    assert events[0]["seconds"] >= 10

    # The same sleep is not repeated on every frame.
    assert monitor.update(
        "T001", False, 0.4, start + timedelta(seconds=16)
    ) == []

    # Opening the eyes clears the alert so a later doze can alert again.
    events = monitor.update(
        "T001", True, 9.0, start + timedelta(seconds=18)
    )
    assert [event["type"] for event in events] == ["AWAKE"]

    rows = {row["Roll No"]: row for row in monitor.status_rows()}
    assert rows["T001"]["Status"] == "Active"


def test_attention_low_movement_alert_and_recovery():
    from datetime import datetime, timedelta

    from attention import AttentionMonitor

    start = datetime(2026, 7, 1, 9, 0, 0)
    monitor = AttentionMonitor(
        sleep_seconds=999, low_movement_seconds=30, movement_threshold=3.0
    )

    monitor.update("T002", True, 0.2, start)
    events = monitor.update("T002", True, 0.2, start + timedelta(seconds=30))
    assert [event["type"] for event in events] == ["LOW_MOVEMENT"]

    assert monitor.update(
        "T002", True, 0.2, start + timedelta(seconds=32)
    ) == []

    events = monitor.update(
        "T002", True, 12.0, start + timedelta(seconds=34)
    )
    assert [event["type"] for event in events] == ["MOVING"]

    # Movement restarts the still timer from this frame.
    monitor.update("T002", True, 0.2, start + timedelta(seconds=40))
    assert monitor.update(
        "T002", True, 0.2, start + timedelta(seconds=69)
    ) == []


def test_attention_forget_unseen_and_safe_vision_helpers():
    import numpy as np

    from attention import AttentionMonitor, face_crop, movement_score

    monitor = AttentionMonitor()
    monitor.update("T003", False, 0.1)
    monitor.forget_unseen(set())
    assert monitor.status_rows() == []
    assert monitor.states == {}

    # Missing/empty crops must never crash a live scan.
    assert face_crop(None, (0, 0, 10, 10)).size == 0
    empty = np.empty((0, 0, 3), dtype=np.uint8)
    assert movement_score(None, empty) == 0.0


def test_attention_notifications_are_stored_and_throttled():
    _student("T940", "Sleepy Kid")
    session_id = db.create_session(
        "Attention",
        "TEST-CLASS",
        "2026-07-01 09:00:00",
        "2026-07-01 10:00:00",
        5,
    )
    db.mark_seen(
        session_id,
        "T940",
        "2026-07-01 09:01:00",
        5,
        "2026-07-01 09:00:00",
    )

    first = db.log_attention_event(
        session_id, "T940", "SLEEP", "T940 closed eyes", throttle_seconds=300
    )
    second = db.log_attention_event(
        session_id, "T940", "SLEEP", "T940 closed eyes", throttle_seconds=300
    )
    assert first is True
    assert second is False

    # A different alert type is allowed through.
    assert db.log_attention_event(
        session_id, "T940", "LOW_MOVEMENT", "T940 barely moved"
    )

    events = [
        row["event_type"]
        for row in db.list_notifications(audience="teacher", limit=50)
    ]
    assert "SLEEP" in events
    assert "LOW_MOVEMENT" in events

    # Unknown roll numbers are ignored rather than creating orphan rows.
    assert db.log_attention_event(
        session_id, "NO-SUCH-ROLL", "SLEEP", "nobody"
    ) is False


def test_classroom_environment_page_removed():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert not (root / "pages" / "12_Classroom_Environment.py").exists()
    for page in (root / "pages").glob("*.py"):
        assert "Classroom_Environment" not in page.read_text(encoding="utf-8")


def test_phase6_page_runs_automatic_monitoring():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    page = (root / "pages" / "4_Phase6_ExitAlerts.py").read_text(encoding="utf-8")
    assert "st.fragment(run_every=2)" in page
    assert "automatic_monitor(" in page
    assert "AttentionMonitor" in page
    assert "log_attention_event" in page
    assert "sleep detection" in page.lower() or "sleep" in page.lower()
    assert "Start monitored attendance scan" not in page
