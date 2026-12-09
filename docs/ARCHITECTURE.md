# Architecture

Classroom Student Face Recognition Attendance System with Exit Alerts.

The app is a laptop-local Python system: a Streamlit browser UI, a Tkinter
desktop registration UI, OpenCV LBPH recognition, and SQLite by default
(MySQL-ready). Everything runs on a normal CPU laptop.

## 1. System context

```mermaid
flowchart LR
    Teacher["Teacher / Admin"] -->|browser| Streamlit["Streamlit app\napp_streamlit.py + pages/"]
    Teacher -->|desktop| Tk["Tkinter registration\nregister_student.py"]
    Camera["Laptop / browser camera"] --> Streamlit
    Camera --> Tk
    Streamlit --> Auth["auth.py\npassword + TOTP"]
    Streamlit --> Rec["recognition.py\nOpenCV LBPH"]
    Tk --> Capture["face_capture.py"]
    Auth --> DB[("database.py\nSQLite / MySQL")]
    Rec --> Bio["biometrics.py\nFernet encryption"]
    Capture --> Bio
    Bio --> Files[("data/faces/*.jpg\nencrypted")]
    Rec --> Model[("data/lbph_model.yml\ndata/lbph_labels.json")]
    Streamlit --> DB
    Tk --> DB
    Streamlit --> Reports["reports_pdf.py\nPDF + CSV"]
    Streamlit --> Backup["backup.py\nZIP backup / restore"]
    DB --> Backup
    Files --> Backup
```

## 2. Module responsibilities

| Module | Responsibility |
|---|---|
| `config.py` | Paths, thresholds, retention, lockout, SMTP, DB backend. Env-overridable. |
| `database.py` | Schema + migrations, students, sessions, attendance, notifications, consent, audit, login attempts, 2FA state, reports. Also the hash-chain ledger, emergency alerts, known devices, recognition events, offline queue, DB-change log and tamper detection. |
| `permissions.py` | Named RBAC permission matrix (`admin`/`teacher`/`student`) and `can()` / `require_permission()` helpers. |
| `lecture_summary.py` | Offline, deterministic lecture summary from attendance, movement, CO2 and teacher notes. |
| `ui_theme.py` + `assets/theme.css` | App-wide HTML/CSS components (brand bar, split hero with CTA links, KPI band, numbered workflow, feature grid with inline SVG icons, dark callout, multi-column footer with build marker) and the warm-gray stylesheet they use. |
| `assets/classroom.jpg` | Real classroom photo (CC0, Wikimedia Commons) embedded as the hero image; `assets/classroom.svg` is the automatic fallback. |
| `ui_student_details.py` + `assets/student_details.css` | Page-scoped Student Details profile layout (serif name, grayscale portrait, Update/Log actions). |
| `auto_attendance.py` | Pure timing/marking helpers for fully automatic attendance: quick session defaults, self-end check and per-frame marking. |
| `auth.py` | Streamlit login gate: password, lockout message, TOTP second step, role checks, device/IP capture, emergency sidebar banner, daily retention check. |
| `biometrics.py` | Fernet encryption at rest, decrypt-aware image loading, migration of old photos. |
| `recognition.py` | Train LBPH model, per-student models, margin check, multi-face recognition. |
| `face_capture.py` | Webcam handling, Haar detection, encrypted crop saving. |
| `app_streamlit.py` | Website-style landing page plus browser registration with consent and guardian fields. |
| `register_student.py` | Desktop registration with consent + guardian fields. |
| `pages/` | Attendance, exit alerts, reports, dashboard, analytics, security, privacy, notifications. |
| `reports_pdf.py` | PDF tables for reports. |
| `backup.py` | Create/list/restore ZIP backups. |
| `reset_login.py` | Recover a lost admin password. |
| `mysql_adapter.py` | Small compatibility layer for the optional MySQL backend. |

## 3. Data model

```mermaid
erDiagram
    STUDENTS ||--o{ FACE_IMAGES : has
    STUDENTS ||--o{ ATTENDANCE : has
    STUDENTS ||--o{ NOTIFICATIONS : receives
    STUDENTS ||--o{ CONSENT_EVENTS : logs
    CLASS_SESSIONS ||--o{ ATTENDANCE : contains
    CLASS_SESSIONS ||--o{ SESSION_BREAKS : has
    CLASS_SESSIONS ||--o{ UNKNOWN_FACES : logs
    ATTENDANCE ||--o{ ATTENDANCE_EVENTS : records
    USERS ||--o{ LOGIN_ATTEMPTS : attempts
    USERS ||--o{ AUDIT_LOG : writes
    USERS ||--o{ KNOWN_DEVICES : signs_in_from
    ATTENDANCE ||--o{ ATTENDANCE_LEDGER : hashed_into
    CLASS_SESSIONS ||--o{ RECOGNITION_EVENTS : decides
    CLASS_SESSIONS ||--o{ OFFLINE_ATTENDANCE_QUEUE : queues

    STUDENTS {
        int id PK
        string name
        string roll_number
        string class_name
        string guardian_name
        string guardian_contact
        int consent_given
        string consent_at
        string consent_note
        string biometric_deleted_at
    }
    FACE_IMAGES {
        int id PK
        int student_id FK
        string file_path
    }
    CLASS_SESSIONS {
        int id PK
        string subject
        string class_name
        string start_time
        string end_time
        int late_limit_minutes
        int missing_alert_minutes
        string status
    }
    ATTENDANCE {
        int id PK
        int session_id FK
        int student_id FK
        string status
        string first_seen
        string last_seen
        int total_away_seconds
        int permitted_exit
        int left_early
        string left_early_at
        string corrected_status
    }
    ATTENDANCE_EVENTS {
        int id PK
        int attendance_id FK
        string event_type
        string event_time
        int away_seconds
    }
    USERS {
        int id PK
        string username
        string password_hash
        string role
        string totp_secret
        int totp_enabled
        string last_login_at
        string last_login_ip
        int failed_attempts
        string locked_until
    }
    NOTIFICATIONS {
        int id PK
        int session_id
        string event_type
        string message
        string audience
        int student_id
        string channel
        string recipient
    }
    CONSENT_EVENTS {
        int id PK
        int student_id FK
        string action
        string event_time
    }
    AUDIT_LOG {
        int id PK
        string username
        string action
        string detail
        string created_at
    }
    LOGIN_ATTEMPTS {
        int id PK
        string username
        int success
        string ip
        string attempted_at
    }
    KNOWN_DEVICES {
        int id PK
        int user_id FK
        string device_id
        string user_agent
        string ip
        int trusted
    }
    ATTENDANCE_LEDGER {
        int id PK
        int attendance_id FK
        int session_id
        int student_id
        string status
        string event
        string prev_hash
        string record_hash
        string created_at
    }
    RECOGNITION_EVENTS {
        int id PK
        int session_id
        int student_id
        float confidence
        float threshold
        int accepted
        string reason
        string explanation
        string class_name
    }
    OFFLINE_ATTENDANCE_QUEUE {
        int id PK
        int session_id
        string roll_number
        string seen_time
        int synced
        string sync_error
    }
    EMERGENCY_ALERTS {
        int id PK
        string alert_type
        string message
        string location
        string status
        string raised_by
    }
    DB_CHANGE_LOG {
        int id PK
        string table_name
        string operation
        string row_id
        string detail
        string changed_at
    }
    CO2_READINGS {
        int id PK
        string classroom
        float ppm
        float temperature_c
        float humidity_pct
        string source
        string recorded_at
    }
```

## 4. Login sequence (password + optional TOTP)

```mermaid
sequenceDiagram
    participant T as Teacher
    participant A as auth.py
    participant D as database.py
    T->>A: username + password
    A->>D: attempt_login()
    D->>D: check lock, verify PBKDF2 hash
    alt wrong password
        D-->>A: invalid + attempts left
        A-->>T: error message
    else too many failures
        D->>D: lock account, audit, admin alert
        D-->>A: locked until ...
    else correct and 2FA enabled
        D-->>A: totp_required
        A-->>T: ask for 6-digit code
        T->>A: code
        A->>D: verify_totp()
        D-->>A: ok
        A->>D: record_successful_login()
        D->>D: reset counters, flag new IP
    else correct and no 2FA
        A->>D: record_successful_login()
        D-->>A: user + suspicious flag
        A-->>T: dashboard
    end
```

## 5. Attendance and exit-alert flow

```mermaid
flowchart TD
    Scan["Camera frame"] --> Detect["Detect faces (Haar)"]
    Detect --> Predict["LBPH predict + margin check"]
    Predict -->|known| Seen["mark_seen()"]
    Predict -->|unknown| Unknown["log_unknown_face() + alert"]
    Seen -->|first time| Status{"Late?"}
    Status -->|yes| Late["status=Late + teacher alert + parent message"]
    Status -->|no| Present["status=Present"]
    Seen -->|missing then seen| Return["RETURN event + clear left_early"]
    Absent["Not seen for N minutes"] --> Exit["mark_exit_alert() + teacher alert + parent message"]
    Exit -->|still missing| Early["mark_left_early() + parent message"]
    Early -->|seen again| Return
    End["end_session()"] --> Finalize["finalize_session()\nflag still-missing as Left Early"]
    Finalize --> AbsentMsg["parent ABSENT messages"]
    End --> Summary["daily summary available"]
```

## 5b. Automatic attendance loop

```mermaid
sequenceDiagram
    participant T as Teacher
    participant P as Phase 4 page
    participant F as st.fragment (2 s)
    participant C as Camera
    participant R as recognition.py
    participant D as database.py
    T->>P: Start automatic attendance
    P->>D: create_session(default_session())
    P->>F: render automatic_scan(camera)
    loop every 2 seconds while tab is open
        F->>D: get_active_session()
        alt end_time reached
            F->>D: end_session() + finalize/Left Early
            F->>P: flash message + full rerun
        else still in class
            F->>C: start + read one frame + stop
            F->>R: recognize_frame(frame)
            F->>D: apply_results() → log + mark_seen()
            F->>P: annotated frame + counts
        end
    end
```

The loop is a Streamlit fragment (`st.fragment(run_every=2)`), so only the scan
block reruns. The pure helpers in `auto_attendance.py` decide when to end and
how to mark, which keeps the behaviour unit-testable without a camera.

## 6. Privacy and biometric lifecycle

```mermaid
stateDiagram-v2
    [*] --> Registered: consent checkbox + guardian contact
    Registered --> Encrypted: face_capture encrypts each crop
    Encrypted --> Model: LBPH trained from decrypted images in memory
    Model --> Active: recognition works
    Active --> Withdrawn: withdraw_consent()
    Withdrawn --> Deleted: photos unlinked, DB rows removed
    Deleted --> Model: rebuild model without that student
    Active --> Expired: retention limit reached
    Expired --> Withdrawn: purge_expired_biometrics()
```

Key properties:

- Photos are encrypted with Fernet (AES-128-CBC + HMAC) using a local key.
- Recognition decrypts into memory only; no plaintext is written back.
- Plaintext legacy photos keep working and can be migrated in one click.
- Withdrawal deletes photos but keeps non-biometric attendance history.
- Every consent change and deletion is written to `consent_events` + `audit_log`.

## 7. Deployment view

```mermaid
flowchart TB
    subgraph Laptop["Windows laptop (no GPU)"]
        S["Streamlit server\n127.0.0.1:8501"]
        V[".venv Python 3.13"]
        SQL[("data/attendance.db")]
        IMG[("data/faces (encrypted)")]
        KEY[("data/face_key.key")]
        MOD[("data/lbph_model.yml")]
        BAK[("data/backups/*.zip")]
    end
    Browser["Browser (same laptop)"] --> S
    S --> SQL
    S --> IMG
    S --> KEY
    S --> MOD
    SQL --> BAK
    IMG --> BAK
    KEY --> BAK
```

## 8. Security notes and limits

- Local-only HTTP app. For a real deployment add HTTPS, a reverse proxy and
  OS-level disk encryption.
- The Fernet key sits next to the photos. It protects against casual copying of
  a single photo file, not against someone with full disk access. Protect the
  Windows account and backups.
- SQLite is the tested backend. MySQL support exists but was not executed on
  this laptop because MySQL is not installed.
- Automatic scanning, exit alerts and the self-end check run only while the
  attendance tab is open; the browser version has no background service.
