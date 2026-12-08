-- MySQL schema for the Classroom Face Recognition Attendance System.
-- Tested with MySQL 8.0.13+ (needs expression defaults).
--
-- Create the database once in MySQL Workbench or the mysql client:
--   CREATE DATABASE classroom_attendance
--     CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
--   CREATE USER 'attendance'@'localhost' IDENTIFIED BY 'change-me';
--   GRANT ALL PRIVILEGES ON classroom_attendance.* TO 'attendance'@'localhost';
--   FLUSH PRIVILEGES;
--
-- Then either run this file in Workbench, or let the app run it automatically
-- on first start (init_db does this when DB_BACKEND=mysql).

CREATE TABLE IF NOT EXISTS students (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    name        VARCHAR(120) NOT NULL,
    roll_number VARCHAR(50) NOT NULL UNIQUE,
    student_code VARCHAR(80) UNIQUE,
    class_name  VARCHAR(80) NOT NULL,
    created_at  VARCHAR(19) NOT NULL DEFAULT (DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')),
    guardian_name         VARCHAR(120),
    guardian_contact      VARCHAR(160),
    student_contact       VARCHAR(160),
    consent_given         TINYINT NOT NULL DEFAULT 0,
    consent_at            VARCHAR(19),
    consent_note          TEXT,
    biometric_deleted_at  VARCHAR(19)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS face_images (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    student_id  INT NOT NULL,
    file_path   VARCHAR(255) NOT NULL UNIQUE,
    captured_at VARCHAR(19) NOT NULL DEFAULT (DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')),
    CONSTRAINT fk_face_student FOREIGN KEY (student_id)
        REFERENCES students(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS class_sessions (
    id                    INT AUTO_INCREMENT PRIMARY KEY,
    subject               VARCHAR(120) NOT NULL,
    class_name            VARCHAR(80) NOT NULL,
    start_time            VARCHAR(19) NOT NULL,
    end_time              VARCHAR(19) NOT NULL,
    late_limit_minutes    INT NOT NULL DEFAULT 10,
    missing_alert_minutes INT NOT NULL DEFAULT 3,
    breaks_json           VARCHAR(1000) NOT NULL DEFAULT '[]',
    alerts_enabled        TINYINT NOT NULL DEFAULT 1,
    status                VARCHAR(20) NOT NULL DEFAULT 'scheduled',
    created_at            VARCHAR(19) NOT NULL DEFAULT (DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')),
    ended_at              VARCHAR(19)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS attendance (
    id                 INT AUTO_INCREMENT PRIMARY KEY,
    session_id         INT NOT NULL,
    student_id         INT NOT NULL,
    status             VARCHAR(10) NOT NULL DEFAULT 'Absent'
                       CHECK (status IN ('Present','Late','Absent')),
    first_seen         VARCHAR(19),
    last_seen          VARCHAR(19),
    exit_time          VARCHAR(19),
    total_away_seconds INT NOT NULL DEFAULT 0,
    permitted_exit     TINYINT NOT NULL DEFAULT 0,
    manual_override    TINYINT NOT NULL DEFAULT 0,
    corrected_status   VARCHAR(10)
                       CHECK (corrected_status IS NULL OR
                              corrected_status IN ('Present','Late','Absent')),
    notes              TEXT,
    left_early         TINYINT NOT NULL DEFAULT 0,
    left_early_at      VARCHAR(19),
    UNIQUE KEY uq_attendance_session_student (session_id, student_id),
    KEY idx_attendance_session_student (session_id, student_id),
    CONSTRAINT fk_att_session FOREIGN KEY (session_id)
        REFERENCES class_sessions(id) ON DELETE CASCADE,
    CONSTRAINT fk_att_student FOREIGN KEY (student_id)
        REFERENCES students(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS attendance_events (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    attendance_id INT NOT NULL,
    event_type    VARCHAR(30) NOT NULL CHECK (event_type IN (
                      'ENTRY','EXIT_ALERT','RETURN','PERMITTED_EXIT',
                      'BREAK_PAUSE','BREAK_RESUME','CLASS_END',
                      'MANUAL_CORRECTION'
                  )),
    event_time    VARCHAR(19) NOT NULL DEFAULT (DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')),
    away_seconds  INT,
    message       TEXT,
    KEY idx_events_attendance (attendance_id),
    CONSTRAINT fk_event_attendance FOREIGN KEY (attendance_id)
        REFERENCES attendance(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS users (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    username      VARCHAR(80) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    role          VARCHAR(10) NOT NULL DEFAULT 'teacher'
                  CHECK (role IN ('admin','teacher','student')),
    student_id    INT,
    created_at    VARCHAR(19) NOT NULL DEFAULT (DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')),
    totp_secret   VARCHAR(64),
    totp_enabled  TINYINT NOT NULL DEFAULT 0,
    face_login_enabled TINYINT NOT NULL DEFAULT 0,
    fingerprint_enabled TINYINT NOT NULL DEFAULT 0,
    last_login_at VARCHAR(19),
    last_login_ip VARCHAR(64),
    failed_attempts INT NOT NULL DEFAULT 0,
    locked_until  VARCHAR(19)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Face photos enrolled for admin/teacher face login
CREATE TABLE IF NOT EXISTS staff_face_images (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    user_id     INT NOT NULL,
    file_path   VARCHAR(255) NOT NULL UNIQUE,
    captured_at VARCHAR(19) NOT NULL DEFAULT (DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')),
    KEY idx_staff_faces_user (user_id),
    CONSTRAINT fk_staff_face_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Fingerprint / Windows Hello credentials for admin/teacher login
CREATE TABLE IF NOT EXISTS staff_webauthn_credentials (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    user_id       INT NOT NULL,
    credential_id VARCHAR(512) NOT NULL UNIQUE,
    public_key    BLOB NOT NULL,
    sign_count    INT NOT NULL DEFAULT 0,
    label         VARCHAR(80),
    created_at    VARCHAR(19) NOT NULL DEFAULT (DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')),
    last_used_at  VARCHAR(19),
    KEY idx_webauthn_user (user_id),
    CONSTRAINT fk_webauthn_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS notifications (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    session_id INT,
    event_type VARCHAR(30) NOT NULL,
    message    TEXT NOT NULL,
    is_read    TINYINT NOT NULL DEFAULT 0,
    created_at VARCHAR(19) NOT NULL DEFAULT (DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')),
    audience   VARCHAR(20) NOT NULL DEFAULT 'teacher',
    student_id INT,
    channel    VARCHAR(20) NOT NULL DEFAULT 'in_app',
    status     VARCHAR(20) NOT NULL DEFAULT 'new',
    recipient  VARCHAR(160),
    KEY idx_notifications_read (is_read, id),
    KEY idx_notifications_audience (audience, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Login attempt log (suspicious login detection)
CREATE TABLE IF NOT EXISTS login_attempts (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    username     VARCHAR(80) NOT NULL,
    success      TINYINT NOT NULL DEFAULT 0,
    ip           VARCHAR(64),
    user_agent   VARCHAR(255),
    attempted_at VARCHAR(19) NOT NULL DEFAULT (DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')),
    KEY idx_login_attempts (username, attempted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Consent / biometric deletion history
CREATE TABLE IF NOT EXISTS consent_events (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    student_id INT NOT NULL,
    action     VARCHAR(40) NOT NULL,
    event_time VARCHAR(19) NOT NULL DEFAULT (DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')),
    note       TEXT,
    KEY idx_consent_student (student_id),
    CONSTRAINT fk_consent_student FOREIGN KEY (student_id)
        REFERENCES students(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Security / admin audit trail
CREATE TABLE IF NOT EXISTS audit_log (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    username   VARCHAR(80),
    action     VARCHAR(60) NOT NULL,
    detail     TEXT,
    created_at VARCHAR(19) NOT NULL DEFAULT (DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')),
    KEY idx_audit_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS session_breaks (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    session_id INT NOT NULL,
    started_at VARCHAR(19) NOT NULL,
    ended_at   VARCHAR(19),
    reason     VARCHAR(255),
    KEY idx_breaks_session (session_id, id),
    CONSTRAINT fk_break_session FOREIGN KEY (session_id)
        REFERENCES class_sessions(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS unknown_faces (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    session_id INT,
    seen_at    VARCHAR(19) NOT NULL,
    confidence DOUBLE,
    note       VARCHAR(255),
    KEY idx_unknown_session (session_id, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
