# Final demo and external evaluation guide

This guide prepares the Phase 12 demonstration: a 10-minute live script,
screenshots to capture, and the questions an examiner is likely to ask.

## 1. Before the demo (5 minutes)

1. Start the app by double-clicking `ClassroomAttendanceLauncher.exe`
   (or run the Streamlit command below).
   ```powershell
   .\.venv\Scripts\python.exe -m streamlit run app_streamlit.py --server.address 127.0.0.1 --server.port 8501
   ```
2. Open **http://localhost:8501** (use `localhost`, not `127.0.0.1`, so
   fingerprint login works).
3. Log in with `admin / admin123` (or the account you created).
4. On **Security**, confirm fingerprint login is enrolled for the demo account
   and touch the sensor once to test it before the examiner arrives.
5. Install the PWA once in Chrome/Edge (address-bar **Install** icon) so the
   standalone app is ready to show.
4. Create a backup: `./.venv/Scripts/python.exe backup.py create --label demo`.
5. Run the tests once: `./.venv/Scripts/python.exe -m pytest -q`.
6. Confirm `check_model.py` prints accuracy near 100% for the demo students.
7. Keep two browser tabs ready: the live recognition page and the dashboard.

## 2. Ten-minute demo script

| Time | Show | Say |
|---|---|---|
| 0:00 | Login page | "Access is role-based. Passwords are PBKDF2 hashes; repeated failures lock the account. Admin/teacher can also use face login or Windows Hello fingerprint login." |
| 0:45 | Security page | "Optional TOTP 2FA, staff face-login and fingerprint (WebAuthn) enrollment. Login attempts and an audit trail are recorded. Face photos are encrypted at rest." |
| 1:30 | Privacy page | "Consent and guardian contact are captured at registration. Withdrawal deletes the biometric gallery but keeps attendance history." |
| 2:30 | Registration | Register a student with 8 photos and a guardian email. "Photos are encrypted immediately." |
| 4:00 | Recognition page | Build the model, show the accuracy check. |
| 4:45 | Live recognition | Show two faces at once. "Multi-face recognition; unknown faces raise an alert." |
| 5:45 | Attendance / Exit alerts | Start a session; mark a late arrival; let a student leave to trigger an exit alert; bring them back to show Return detection. |
| 7:00 | Teacher Dashboard | Live occupancy, attendance chart, activity timeline, unread alerts. |
| 8:00 | Notifications | Teacher alerts, parent messages (late / absent / left early), generate a daily summary. |
| 8:30 | Analytics and Reports | Subject/daily/monthly tables; download CSV, Excel and PDF. |
| 9:00 | Student Dashboard | Sign in as a student account (or preview one): own attendance %, subjects, history, downloads and messages. |
| 9:00 | Explainable AI | On Phase 3 or 4 show the "Why these decisions?" panel: confidence, threshold, reason and plain-language explanation for accepted and rejected faces. |
| 9:05 | AI monitoring and fairness | On Analytics show acceptance rate, accepted/rejected confidence, the per-class fairness gap, and the explainability table. |
| 9:10 | Tamper-proof logs | On Security click **Verify attendance integrity**; show the SHA-256 hash chain and the raw database-change log. Explain that editing a row breaks the chain. |
| 9:15 | Unknown device / emergency | On Security show the login-device list. On Notifications raise a Fire alert and show the red sidebar banner on another page, then resolve it. |
| 9:20 | Face login | Log out, sign in from the **Face login** tab with an enrolled admin/teacher face; note 2FA still applies. |
| 9:30 | Fingerprint login | Open **http://localhost:8501**, go to the **Fingerprint login** tab, enter the username, click **Sign in with fingerprint** and touch the sensor. Show that the server verifies the signature and updates the sign counter. |
| 9:40 | Installable app (PWA) | Show the installed **Classroom Attendance** app opening in its own window (no address bar). Explain the manifest and service worker. |
| 9:40 | Offline mode | On Phase 4 save an offline mark, then click **Sync now** and show it applied with Present/Late rules. |
| 9:42 | Multi-camera | On Phase 3/4 show the **Camera** selector and **Scan all cameras** sweep. Say extra USB/IP cameras are set with `CAMERA_INDICES`. |
| 9:44 | Automatic lecture summary | On Phase 7 add teacher notes and show the generated summary with highlights, CO2 average and recommendations; download the Markdown. |
| 9:46 | CO2 monitoring (IoT) | On Classroom Environment (CO2) simulate a reading, show the colour status and chart, then show that a high reading raises a `CO2_ALERT`. |
| 9:48 | Backup and tests | Show `backup.py list` and the passing pytest output. "Recovery is one command." |

## 3. Screenshots to capture

Save PNG files in `docs/screenshots/`. A dark or clean browser theme looks best.

| File | Page | What must be visible |
|---|---|---|
| `01_login.png` | `/` (logged out) | Password login, Face login and Fingerprint login tabs, first-run hint |
| `02_registration.png` | `/` | Student details, consent checkbox, guardian fields, captured photos |
| `03_recognition_model.png` | `/Phase3_Live_Recognition` | Automatic model status and live recognition result |
| `04_live_recognition.png` | `/Phase3_Live_Recognition` | Two faces with names/boxes, unknown face alert |
| `05_attendance.png` | `/Phase4_Attendance` | Present / Late / Absent table |
| `06_exit_alerts.png` | `/Phase6_ExitAlerts` | Exit alert, return, permitted exit, left early |
| `07_dashboard.png` | `/Teacher_Dashboard` | Occupancy metrics, chart, timeline |
| `08_analytics.png` | `/Analytics` | Subject/daily/monthly tables and download buttons |
| `09_security.png` | `/Security` | 2FA setup, face-login and fingerprint enrollment, encryption status, audit log |
| `10_privacy.png` | `/Privacy` | Consent register and withdrawal controls |
| `11_notifications.png` | `/Notifications` | Parent and student messages, daily summary |
| `12_reports_pdf.png` | `/Phase7_Report` | PDF download and corrected attendance |
| `13_student_dashboard.png` | `/Student_Dashboard` | Student overview, subjects, history and download buttons |
| `14_face_login.png` | `/` (logged out) | Face login tab with camera and sign-in button |
| `15_fingerprint_login.png` | `/` (logged out) | Fingerprint login tab with the fingerprint button |
| `16_rbac_matrix.png` | `/Security` | Role/permission matrix and device list |
| `17_integrity.png` | `/Security` | Hash-chain verify result and database-change log |
| `18_ai_monitoring.png` | `/Analytics` | AI performance metrics, fairness table, explainability table |
| `19_emergency.png` | `/Notifications` | Raise/resolve emergency form and active alert banner |
| `20_offline_mode.png` | `/Phase4_Attendance` | Offline queue, sync button, queued rows |
| `21_multi_camera.png` | `/Phase3_Live_Recognition` | Camera selector, probe results, multi-camera sweep table |
| `22_lecture_summary.png` | `/Phase7_Report` | Generated summary, highlights, recommendations, download |
| `23_co2_monitoring.png` | `/Classroom_Environment` | Latest status, CO2 chart, readings table |

Tip: on Windows press **Win + Shift + S** for a region screenshot, then paste
into Paint and save as PNG. Do not include real student photos in the report if
you do not have permission; use the demo students.

## 4. Viva / examiner questions

**Q: Why LBPH instead of face_recognition/dlib?**
A: dlib has no wheel for Python 3.13 on Windows and needs Visual C++ to build.
LBPH is part of `opencv-contrib-python`, runs on a CPU, and is accurate enough
for a controlled classroom when 5-10 photos per student are used. The project
also compares each student's own model and rejects near-ties with
`LBPH_MARGIN`.

**Q: How is a wrong name prevented?**
A: Three checks: confidence must be below `LBPH_CONFIDENCE_MAX`, the best
student must beat the second-best by `LBPH_MARGIN`, and `check_model.py` lets you
audit the gallery. Unknown or ambiguous faces are shown as Unknown and alert the
teacher.

**Q: Where is biometric data stored and how is it protected?**
A: Encrypted JPEG files under `data/faces`, keyed by `data/face_key.key` using
Fernet. Readers decrypt in memory. Legacy plaintext photos are supported and can
be migrated from the Security page.

**Q: What happens when consent is withdrawn?**
A: `withdraw_consent()` deletes the photo files, removes `face_images` rows,
records a `CONSENT_WITHDRAWN` event and an audit entry, and keeps attendance
history (not biometric). The model must be rebuilt.

**Q: How does the system know a student left early?**
A: If a present student is not seen for `missing_alert_minutes`, an exit alert
is raised. If they do not return within `EARLY_EXIT_EXTRA_MINUTES`, or are still
missing at class end, they are marked Left Early. A later sighting records a
RETURN and clears the flag.

**Q: Is the lockout persistent?**
A: Failed attempts are stored in `login_attempts`. After `MAX_LOGIN_ATTEMPTS`
inside `LOGIN_WINDOW_MINUTES`, `locked_until` blocks login for `LOCK_MINUTES`.
`reset_login.py` (or an admin password reset) clears the lock.

**Q: How does staff face login work?**
A: Admin/teacher accounts enroll at least 3 photos on the Security page. A small
separate LBPH model (`data/staff_lbph_model.yml`) maps a face to an account.
A match still requires `face_login_enabled` and, if enabled, a TOTP code. Staff
photos are encrypted and the password fallback always remains.

**Q: How do students log in?**
A: An admin creates a `student` account on Manage Students and links it to one
student record. Students can only open the Student Dashboard, which filters every
query by their linked `student_id`, so one student cannot see another's data.

**Q: What is not production-ready?**
A: HTTP is local-only; the encryption key is stored on the same laptop; MySQL is
prepared but not executed here; alerts only run while a scan is active; LBPH is
less robust than deep-learning embeddings in poor light.

**Q: How is the project tested?**
A: `pytest` covers lockout/2FA, audit logging, consent/withdrawal, parent
notifications (late, absent, left early), daily summary counts, occupancy,
student accounts/summary, staff face-login rows and fingerprint credential rows.
Streamlit `AppTest` smoke-tests all 14 pages, and `check_model.py` validates
recognition accuracy.

**Q: How does fingerprint login work?**
A: It uses WebAuthn with the Windows Hello platform authenticator. On enrollment
the browser creates a key pair; the public key and credential id are stored in
`staff_webauthn_credentials` and the private key never leaves the TPM. On login
the server sends a random challenge, the sensor signs it, and the server verifies
the signature with the stored public key and checks the sign counter. No
fingerprint image is ever stored.

**Q: What makes this an installable app?**
A: `pwa_app.py` serves a web app manifest (`/manifest.webmanifest`) and a service
worker (`/sw.js`) at the root, plus 192/512 icons, and injects the manifest and
registration tags into Streamlit's index page. The browser therefore offers
**Install app**, and the installed window runs standalone. The same code, database
and fingerprint flow are reused; only the launch layer changes.

**Q: How do you prove attendance records were not tampered with?**
A: Every attendance decision is appended to `attendance_ledger` as a SHA-256 hash
chain: each row stores the previous row's hash plus a hash of its own contents.
`verify_attendance_chain()` recomputes the whole chain, so editing a stored row or
a ledger record breaks it. `detect_tampering()` also flags attendance rows that
changed without a ledger entry, and SQLite triggers record every raw
INSERT/UPDATE/DELETE in `db_change_log` as extra evidence.

**Q: How does the system explain why a face was accepted or rejected?**
A: Each recognition result carries `confidence`, `threshold`, `reason` and a
plain-language `explanation`, saved in `recognition_events`. The UI shows, for
example, "confidence 82 is above the threshold 70" or "two students matched
almost equally, so the system refused to guess". Analytics aggregates the same
data into acceptance rate and average confidence.

**Q: How do you check the model is fair across classes?**
A: The fairness report groups `recognition_events` by class and compares each
class's acceptance rate with the overall rate (`gap_vs_overall`). A large negative
gap means that class is rejected more often, usually from lighting or photo
quality, so the fix is better registration photos rather than ignoring it.

**Q: What happens when the connection drops during class?**
A: **Offline attendance mode** queues the mark in `offline_attendance_queue`.
When the connection is back, **Sync now** replays the queue through the normal
`mark_seen` Present/Late rules. Rows that cannot be applied keep an error message
so nothing is silently lost.

**Q: How is an unknown device detected?**
A: On each successful sign-in the app hashes the browser User-Agent into a
`device_id` and stores it per account in `known_devices`. A sign-in from a new
device raises an `UNKNOWN_DEVICE` admin alert, and a new IP raises
`SUSPICIOUS_LOGIN`. An admin can trust or forget a device on the Security page.

**Q: How does the emergency alert reach everyone?**
A: `trigger_emergency()` writes an `emergency_alerts` row and notifications for
admins, teachers and students. While any alert is active, `require_login()` shows
a red banner in the sidebar on every page. A teacher/admin resolves it, which is
also written to the audit log.

**Q: How does multi-camera support work?**
A: `CAMERA_INDICES` lists the OpenCV camera indexes (usually `0` is the laptop
camera and `1+` are USB/IP cameras). `FaceCapture(camera_index)` opens a chosen
camera, and the Phase 3/4 pages offer a **Probe cameras** button plus a
**Scan all cameras** sweep that recognizes one frame per camera. Every sweep
frame is logged like a normal recognition, so explainability and unknown-face
alerts still apply.

**Q: How is the automatic lecture summary generated without an LLM?**
A: `lecture_summary.py` reads the session's attendance, punctuality, exit/return
events, CO2 average/peak and the teacher's notes, then applies rules to choose
what matters (low attendance, many late arrivals, poor air). It produces a
deterministic paragraph, highlights, recommendations and a Markdown download.
That means it works offline and is reproducible; a cloud LLM can be added later
behind the same function.

**Q: How does CO2 monitoring connect to IoT?**
A: `co2_readings` stores ppm, temperature, humidity, source and timestamp.
Readings arrive by manual entry, CSV import, or an HTTP sensor set with
`CO2_IOT_URL` (a JSON endpoint). A built-in simulator demonstrates it without
hardware. Readings above `CO2_WARN_PPM`/`CO2_DANGER_PPM` raise a `CO2_ALERT`
notification, and the lecture summary includes the lesson's CO2 average and peak.

## 5. Known limitations to state honestly

- CPU LBPH accuracy depends on lighting and photo quality.
- The browser app is local-only and has no background service.
- Fingerprint (WebAuthn) login must be opened at `http://localhost:8501`;
  browsers reject WebAuthn on a raw IP address such as `127.0.0.1`.
- Email/SMS delivery is optional; without SMTP credentials messages are stored
  in the in-app Notifications page.
- MySQL was not installed on the development laptop, so only SQLite was
  executed end-to-end.
- Multi-camera needs more than one physical camera to show live; the sweep and
  probe are tested and degrade gracefully when a camera is missing.
- CO2 monitoring needs a real sensor for live IoT data; the page includes manual
  entry, CSV import and a simulator so the feature is still demonstrable.
- Screenshots must not expose real students without consent.

## 6. Final checklist

- [ ] All 14 pages open without errors.
- [ ] `pytest` passes.
- [ ] `check_model.py` accuracy reported.
- [ ] Backup created and listed.
- [ ] Login, 2FA, consent, notifications demonstrated.
- [ ] Student dashboard, staff face login and fingerprint login demonstrated.
- [ ] Installed PWA opens in its own window.
- [ ] PDF, Excel and CSV downloaded; present/absent lists checked.
- [ ] RBAC matrix, unknown-device list and integrity check demonstrated.
- [ ] Emergency alert raised, sidebar banner shown, then resolved.
- [ ] AI performance, fairness and explainability tables populated.
- [ ] Offline mark queued and synced.
- [ ] Automatic retention check and privacy summary shown.
- [ ] Camera selector and multi-camera sweep demonstrated (or gracefully empty).
- [ ] Automatic lecture summary generated and downloaded.
- [ ] CO2 reading added/simulated; status, chart and alert shown.
- [ ] Architecture diagram included in the report.
- [ ] Screenshots saved in `docs/screenshots/`.
