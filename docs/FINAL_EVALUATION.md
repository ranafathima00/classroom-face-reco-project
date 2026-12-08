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
| 9:20 | Face login | Log out, sign in from the **Face login** tab with an enrolled admin/teacher face; note 2FA still applies. |
| 9:30 | Fingerprint login | Open **http://localhost:8501**, go to the **Fingerprint login** tab, enter the username, click **Sign in with fingerprint** and touch the sensor. Show that the server verifies the signature and updates the sign counter. |
| 9:40 | Installable app (PWA) | Show the installed **Classroom Attendance** app opening in its own window (no address bar). Explain the manifest and service worker. |
| 9:40 | Backup and tests | Show `backup.py list` and the passing pytest output. "Recovery is one command." |

## 3. Screenshots to capture

Save PNG files in `docs/screenshots/`. A dark or clean browser theme looks best.

| File | Page | What must be visible |
|---|---|---|
| `01_login.png` | `/` (logged out) | Password login, Face login and Fingerprint login tabs, first-run hint |
| `02_registration.png` | `/` | Student details, consent checkbox, guardian fields, captured photos |
| `03_recognition_model.png` | `/Phase2_Recognition` | Build model result and accuracy |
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
Streamlit `AppTest` smoke-tests all 13 pages, and `check_model.py` validates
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

## 5. Known limitations to state honestly

- CPU LBPH accuracy depends on lighting and photo quality.
- The browser app is local-only and has no background service.
- Fingerprint (WebAuthn) login must be opened at `http://localhost:8501`;
  browsers reject WebAuthn on a raw IP address such as `127.0.0.1`.
- Email/SMS delivery is optional; without SMTP credentials messages are stored
  in the in-app Notifications page.
- MySQL was not installed on the development laptop, so only SQLite was
  executed end-to-end.
- Screenshots must not expose real students without consent.

## 6. Final checklist

- [ ] All 13 pages open without errors.
- [ ] `pytest` passes.
- [ ] `check_model.py` accuracy reported.
- [ ] Backup created and listed.
- [ ] Login, 2FA, consent, notifications demonstrated.
- [ ] Student dashboard, staff face login and fingerprint login demonstrated.
- [ ] Installed PWA opens in its own window.
- [ ] PDF, Excel and CSV downloaded; present/absent lists checked.
- [ ] Architecture diagram included in the report.
- [ ] Screenshots saved in `docs/screenshots/`.
