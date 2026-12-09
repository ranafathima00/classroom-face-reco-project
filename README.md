# Classroom Student Face Recognition Attendance System with Exit Alerts

**Current stage: Phase 1 - Setup + Student Registration.**

This phase creates the project, database and a beginner-friendly Tkinter window
to register students with 5-10 webcam face photos. Recognition, attendance,
exit alerts and reports come in later phases.

---

## 1. Folder structure

```text
CLASSRFACE RECOproject/
├─ .git/                       # existing GitHub repository connection
├─ .gitignore                  # keeps database/face photos out of Git
├─ main.py                     # desktop entry point (Tkinter)
├─ app_streamlit.py            # browser localhost version
├─ pwa_app.py                  # installable PWA wrapper (manifest + service worker)
├─ ui_theme.py                 # HTML/CSS components (site header, hero, workflow, cards, footer)
├─ ui_student_details.py       # warm-gray "Student Details" profile card
├─ assets/                     # app icons, PWA icons and stylesheets
├─ assets/theme.css            # app-wide stylesheet (warm gray, safe to edit)
├─ assets/classroom.svg        # warm monochrome classroom illustration for the hero
├─ assets/student_details.css  # page-scoped monochrome profile stylesheet
├─ RUN_BROWSER.bat             # batch browser launcher
├─ RUN_PWA.bat                 # batch installable-app launcher
├─ RUN_DESKTOP.bat             # batch desktop launcher
├─ launcher.py                 # Python source for the EXE launcher
├─ BUILD_LAUNCHER.bat          # rebuilds the EXE
├─ ClassroomAttendanceLauncher.exe  # double-click app / PWA launcher
├─ config.py                   # all settings in one place
├─ database.py                 # SQLite setup + helper functions
├─ face_capture.py             # webcam + face detection + crop saving
├─ recognition.py              # Phase 2 LBPH engine
├─ pages/
│  └─ 1_Phase2_Recognition.py  # Streamlit Phase 2 test page
├─ register_student.py         # Tkinter registration GUI
├─ requirements.txt            # Python packages
├─ README.md                   # this guide
└─ data/
   ├─ attendance.db            # created automatically on first run
   └─ faces/
      └─ .gitkeep              # keeps this folder in Git
         <roll_number>/*.jpg   # created when you register a student
```

---

## 2. Installation (Windows, no GPU needed)

You already have Python 3.13 installed.

Open PowerShell in this folder:

```powershell
cd "C:\Users\USER\Documents\CLASSRFACE RECOproject"

# Create an isolated virtual environment
python -m venv .venv

# Activate it
.venv\Scripts\activate

# Upgrade pip and install packages
python -m pip install --upgrade pip
pip install -r requirements.txt

# Run Phase 1
python main.py
```

If `python -m venv .venv` fails, try:

```powershell
py -3.13 -m venv .venv
```

If `python main.py` says the command is not found, activate the venv again or
use `.\.venv\Scripts\python.exe main.py`.

To leave the virtual environment later, type `deactivate`.

---

## 2b. Browser localhost version (Streamlit)

The same registration can be done in a browser at **http://localhost:8501**.

Easiest way: double-click `RUN_BROWSER.bat`.

Or run manually:

```powershell
cd "C:\Users\USER\Documents\CLASSRFACE RECOproject"
.venv\Scripts\activate
streamlit run app_streamlit.py --server.address 127.0.0.1 --server.port 8501
```

Streamlit opens the browser automatically. If not, open:

```text
http://localhost:8501
```

Use `localhost` if you want to sign in with a **fingerprint** (Windows Hello),
because browsers only allow WebAuthn fingerprint login on `localhost`.
Password and face login work on both `localhost` and `127.0.0.1`.

Two camera sources are available in the page:

| Mode |How it works|
|---|---|
| **Browser camera (recommended)** | `st.camera_input` asks browser permission and sends each photo to Python. Click **Retake** for the next pose. |
| **OpenCV laptop camera** | Python grabs a frame directly from the local webcam. Works only because Streamlit runs on this laptop, not on a remote server. |

Both modes save into the **same** `data/faces/` folder and the **same** SQLite database as the Tkinter version.

> `localhost` means only this laptop can open it. It is not public hosting.

---

## 2c. Double-click app (EXE launcher)

For the easiest start, double-click:

```text
ClassroomAttendanceLauncher.exe
```

It will:

1. start the local server on `127.0.0.1:8501` if it is not already running,
2. open `http://localhost:8501` in your default browser (so fingerprint login works),
3. show a small window with **Open app again**, **Desktop shortcut** and **Stop & exit**.

Click **Desktop shortcut** once to put a **Classroom Attendance** icon on your
desktop. After that you can start the whole system from that icon.

The EXE runs `pwa_app.py`, so the site is **installable as a PWA** (see 2d).

If you change `launcher.py`, rebuild the EXE by double-clicking `BUILD_LAUNCHER.bat`.

The EXE is ignored by Git because it is a build file. The source `launcher.py`
is committed instead.

---

## 2d. Install as an app (PWA)

`pwa_app.py` adds a web-app manifest and service worker to the normal Streamlit
server. That is what makes the browser show an **Install** option.

1. Start the app with `ClassroomAttendanceLauncher.exe`, `RUN_PWA.bat`, or:
   ```powershell
   .\.venv\Scripts\python.exe pwa_app.py
   ```
2. Open **http://localhost:8501**.
3. In **Chrome** or **Edge**, click the **Install** icon in the address bar
   (or menu -> **Apps -> Install this site as an app**).
4. The app then opens in its own window with the Classroom Attendance icon and
   no browser address bar.

Windows Start Menu and the desktop shortcut will list it as **Classroom
Attendance**. To remove it, open the app, use the three-dot menu, and choose
**Uninstall Classroom Attendance**.

PWA notes:

- Install works on `localhost` because browsers treat localhost as secure.
- A phone can install it only if the app is hosted on an HTTPS address that the
  phone can reach; a phone cannot open this laptop's `localhost`.
- The service worker caches only the app shell (icons, manifest, page shell).
  Streamlit data always comes from the live server, so attendance data is never
  stale.
- Fingerprint login, face login, camera and all pages behave exactly as before.

### Fingerprint (Windows Hello) login

Admin and teacher accounts can sign in with the laptop fingerprint reader:

1. Open the app at `http://localhost:8501` and log in once with your password.
2. Go to **Security -> Fingerprint login (Windows Hello)**.
3. Click **Enroll fingerprint** and touch the fingerprint sensor (or enter the
   Windows PIN) when Windows Hello appears.
4. Log out, open the **Fingerprint login** tab, type your username, then click
   **Sign in with fingerprint** and touch the sensor.

Fingerprint login is real WebAuthn verification: the public key is stored in the
database and every sign-in is checked and its counter updated. If TOTP two-factor
is enabled for the account, the authenticator code is still required. Password
login always remains available as a fallback. Remove fingerprints at any time
from the same Security section.

### Front page design (HTML + CSS)

The landing and login screens have a custom look that is kept separate from the
Python logic:

- `assets/theme.css` - all colours, gradients, cards, animations and responsive
  rules. Edit this file to restyle the app; no Python changes needed.
- `.streamlit/config.toml` - the app-wide palette (warm-gray primary, paper
  canvas, dark ink) so every page matches the front page.
- `assets/classroom.svg` - the warm monochrome classroom illustration used in
  the split hero. It ships with the project, so the hero works offline. To use
  a real photo instead, save it as `assets/classroom.jpg` (or `.jpeg`, `.png`,
  `.webp`) and restart the app; the hero picks it up automatically.
- `ui_theme.py` - small helpers used by the page: `inject_theme()`, `hero()`,
  `site_header()`, `workflow()`, `section()`, `stat_cards()`, `feature_cards()`,
  `callout()`, `site_footer()` and `footer()`. `hero()` takes an optional local
  image and embeds it as a base64 data URI. Every value is HTML-escaped before
  rendering.
- `app_streamlit.py` and `auth.py` only call those helpers, so registration,
  login and every other feature behaves exactly as before.

The theme is additive: it polishes buttons, tabs, inputs and progress bars and
turns the front page into a website-style landing page. That includes:

- a brand bar with in-page anchor links (`#workflow`, `#platform`,
  `#registration`) and a "Local-first" status pill;
- a split hero with two calls to action, a KPI band and a numbered four-step
  workflow;
- a six-card platform grid, the registration form, and a dark privacy callout;
- a multi-column footer linking the main pages and the security/privacy views.

It also styles the sidebar (logo, pill navigation with an active accent, profile
chips and a full-width log out button) and is injected by `require_login()`, so
every page uses the same warm-gray look. That includes page headings, alerts,
tables, select boxes, date inputs, sliders, file uploaders, download buttons,
charts, forms, code blocks, captions, dividers, toasts and tooltips. It never
touches the database, face data or page logic.

### Student Details page (warm-gray monochrome)

**Student Details** in the sidebar (`pages/13_Student_Details.py`) shares the
app-wide warm-gray palette and adds a more editorial profile layout inspired by
a minimal mockup:

- `assets/student_details.css` - serif student name, tall grayscale portrait
  and pill action buttons. The `body:has(.cfd-root)` prefix keeps these extra
  layout rules on this page only; every other page keeps the shared theme.
- `ui_student_details.py` - `inject_details_theme()`, `profile_card()` and
  `empty_card()`. All names, facts and photo URIs are HTML-escaped.
- Teachers/admins pick a student; a student account sees only its own record.
  **Update** edits name / roll / ID / class (admin only) and **Log** shows the
  student's attendance history. Photos are read through
  `biometrics.read_face_bytes`, so encrypted photos work too.

---

## 3. Database design (created automatically)

`database.py` creates these tables on first run:

| Table |Purpose|
|---|---|
| `students` | name, unique roll number, class, created time |
| `face_images` | file path of each registration photo, linked to a student |
| `class_sessions` | subject, class, start/end time, late limit, missing-alert minutes, breaks |
| `attendance` | one row per student per class, status, first/last seen, time away, manual corrections |
| `attendance_events` | timeline: entry, exit alert, return, permitted exit, breaks, class end, corrections |
| `attendance_ledger` | tamper-proof SHA-256 hash chain for every attendance decision |
| `recognition_events` | every face decision with confidence, threshold, reason and explanation (AI monitoring) |
| `known_devices` | browsers/devices seen per account (unknown-device login detection) |
| `emergency_alerts` | active/resolved classroom emergency alerts |
| `offline_attendance_queue` | attendance marks saved offline, synced later |
| `db_change_log` | raw INSERT/UPDATE/DELETE evidence written by SQLite triggers |
| `app_settings` | small key/value store (retention timestamps, ledger anchor, alert throttling) |
| `co2_readings` | classroom CO2/temperature/humidity readings from manual entry, CSV or IoT (lecture notes are stored on `class_sessions`) |

Important design choices:

- `roll_number` is **UNIQUE**, so the same student cannot be registered twice.
- Face image paths are stored **relative** to the project folder, e.g.
  `data/faces/2024CSE001/20261127_101530_123456.jpg`.
- `ON DELETE CASCADE` means deleting a student later automatically removes
  their face-image rows and attendance history rows. (You will still delete the
  actual image files in the delete feature.)
- Foreign keys are enabled on every connection.

---

## 4. How registration works

1. Type **Name**, **Roll number**, optional **Student ID**, and **Class**.
   The student ID (for example `4PA24IC045`) must be unique and can be edited
   later from **Manage Students**.
2. Choose how many photos (5-10, default 10).
3. Click **Start camera**.
4. Keep exactly one face in front of the camera.
5. Either:
   - click **Capture photo** / press **Space** for each photo, or
   - click **Auto capture: OFF** to turn it ON (one photo every 0.8 seconds).
6. Click **Save student** once at least 5 photos are captured.

The app draws a green box when exactly one face is found. If no face or several
faces are found, it tells you instead of saving a bad photo.

---

## 5. Testing Phase 1

Do this after running `python main.py`:

1. Register `Test Student`, roll `TEST001`, class `CSE-A`, with 5 photos.
2. Confirm the green message says the student was saved.
3. Check the files exist:

   ```powershell
   Get-ChildItem data\faces\TEST001
   ```

4. Check the database:

   ```powershell
   python -c "from database import list_students; [print(dict(r)) for r in list_students()]"
   ```

   You should see `photo_count = 5`.

5. Try registering `TEST001` again. It must be rejected as a duplicate.
6. Close and reopen the app. The student should still be listed via the command
   in step 4.
7. Open Windows Camera privacy settings and confirm desktop apps may use the
   camera if your webcam does not open.

---

## 5b. Phase 2 - Recognition engine

`face_recognition` was tried, but `dlib` has no wheel for Python 3.13 on Windows
and tried to compile with Visual C++. It failed, so the project uses the
**OpenCV LBPH fallback** as planned.

Files:

- `recognition.py` - trains the model and recognises faces
- `pages/1_Phase2_Recognition.py` - Streamlit test page
- `data/lbph_model.yml` + `data/lbph_labels.json` - generated model files (ignored by Git)

### Test it

1. Start the app with `ClassroomAttendanceLauncher.exe`.
2. In the Streamlit sidebar, open **Phase2 Recognition** (direct link:
   `http://localhost:8501/Phase2_Recognition`).
3. Click **Build / refresh recognition model**.
4. Use either camera source and click **Recognize this photo**.
5. Known students get a **green** box with name/roll number. Strangers get a
   **red** box labelled **Unknown**.

If some students are skipped, the page lists their missing image files. Those
students must be re-registered before recognition can work for them.

### Tuning

`LBPH_CONFIDENCE_MAX` (default `70.0`) and `LBPH_MARGIN` (default `15.0`) are in
`config.py`. Rebuild the model after changing them.

- Lower `LBPH_CONFIDENCE_MAX` (e.g. `60`) if strangers are wrongly matched.
- Raise it (e.g. `80`) if real students show as Unknown too often.
- `LBPH_MARGIN` protects against wrong names: if the best student and the
  second-best student are within this distance, the face is shown as
  **Unknown** instead of guessing. Raise it (e.g. `25`) to be safer.

Training now uses data augmentation: every registration photo becomes four
samples (normal, mirrored, brighter, darker), which makes recognition more
tolerant of lighting and head angle.

### Check model health

```powershell
.\.venv\Scripts\python.exe check_model.py
```

This prints the predicted name and confidence for every saved registration
photo. Wrong rows show which students are confused with each other.

### Self-check result

A full train → detect → recognise test passed on a real saved face crop with
confidence `43.2`.

---

## 5c. Left Early detection

A student who was present, left the room, and did not come back is marked
**Left Early** so the report does not count them as a full attendance.

How it works:

1. Phase 6 creates an **exit alert** when a present student is not seen for the
   session's `missing_alert_minutes`.
2. If the student returns, the alert closes and any Left Early mark is cleared.
3. If the exit alert stays open, the student is marked **Left Early** after
   `missing_alert_minutes + EARLY_EXIT_EXTRA_MINUTES` (default extra = 2).
4. When the teacher clicks **End class session**, every student whose latest
   exit alert has no return is marked **Left Early** automatically.
5. Phase 4 and Phase 6 also have manual **Mark selected student as Left Early**
   and **Clear Left Early** buttons.

`EARLY_EXIT_EXTRA_MINUTES` is in `config.py`.

> Limitation: this can only detect an exit while a scan is running. If the scan
> is stopped before the student leaves, no alert exists and the student stays
> Present. Run Phase 6 during the class for reliable detection.

---

## 5d. Dashboard, analytics, login and PDF

New pages in the sidebar:

- **Teacher Dashboard** - classroom occupancy (seen within 2 minutes),
  unread notifications, unknown-face alerts, recent events and quick links.
- **Analytics** - overall, subject-wise, daily and monthly attendance with
  date filters and CSV/Excel/PDF download.
- **Manage Students** - admin-only edit of name, roll number, student ID and
  class, plus delete and login-account management (create/delete admin, teacher
  and student accounts).
- **Student Dashboard** - personal attendance portal for a student account (see
  section 5f). Teachers/admins can preview any student from the same page.

**Login:** the first run creates `admin / admin123`. All pages require login.
Change the default password by creating a new admin account, then deleting the
default one. Accounts are stored hashed (PBKDF2) in the `users` table. Roles are
`admin`, `teacher` and `student`; student accounts are linked to a student
record and can only open the Student Dashboard.

**PDF/Excel:** `reports_pdf.py` uses `reportlab` and `reports_excel.py` uses
`openpyxl`. Phase 7 offers session, present-list, absent-list and overall
summary exports as CSV, Excel (`.xlsx`) and PDF; Analytics offers CSV, Excel
and PDF for each summary table. Session reports include the recorded exit time.

**Notifications** are written by the app on session start/end, late arrival,
return, exit alert, left early, break, permitted exit, unknown face and camera
error. Open the Teacher Dashboard to read and clear them.

> Database note: the app currently uses SQLite (`data/attendance.db`). MySQL is
> not installed on this laptop, so the SQLite backend stays active. See
> `MYSQL_MIGRATION.md` for the step-by-step MySQL version.

---

## 5e. Phases 7-12: security, privacy, notifications and final preparation

These phases are implemented and tested on the SQLite backend.

### Phase 7 - Security (`pages/8_Security.py`)

- Password login with PBKDF2 hashes and role checks (admin / teacher / student).
- Optional **face login (biometrics)** for admin/teacher accounts: enroll at
  least `STAFF_MIN_FACES` (3) photos, train the staff face model, and then sign
  in from the **Face login** tab. Password login always remains available.
  TOTP 2FA, when enabled, is still asked for after a face match.
- Account lockout after `MAX_LOGIN_ATTEMPTS` failures inside
  `LOGIN_WINDOW_MINUTES`; lock lasts `LOCK_MINUTES`.
- Suspicious-login alerts for admins (new IP or lockout) in the notifications
  table, plus a full audit trail.
- Optional TOTP 2FA: scan the QR code with Google Authenticator / Authy, confirm
  a 6-digit code, and the next login asks for a code after the password.
- Face photos are encrypted at rest with Fernet. The Security page shows the
  encryption status and can migrate old plaintext photos in one click.

### Phase 8 - Privacy (`pages/9_Privacy.py`)

- Registration requires a consent checkbox and stores guardian name/contact.
- Consent register with per-student status, notes and history.
- Withdraw consent: deletes the face photos and `face_images` rows, records the
  event, and keeps non-biometric attendance history.
- Retention cleanup deletes photos for consents older than
  `BIOMETRIC_RETENTION_DAYS` (default 365).
- Rebuild the recognition model after any withdrawal or cleanup.

### Phase 9 - Notifications (`pages/10_Notifications.py`)

- Teacher alerts: late arrival, exit alert, return, left early, permitted exit,
  break, unknown face, camera failure, session start/end, daily summary.
- Parent/guardian and student messages for absent classes. When a session is
  ended, every student who never appeared triggers an `ABSENT` message for the
  guardian, the student (when a student contact is stored) and the teacher.
- Parent/guardian and student messages for late arrival, exit alert and left
  early (guardian and teacher).
- Optional email delivery: set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`,
  `SMTP_PASSWORD`, `SMTP_FROM`. Without SMTP, messages are stored in the app.
- Daily summary per day for the teacher and for each guardian with a contact.

### Phase 10 - Dashboard

- Teacher Dashboard: classroom occupancy (seen within 2 minutes), live
  attendance bar chart, activity timeline, unread alerts, unknown faces,
  recent events and quick links.
- Analytics: overall, subject-wise, daily and monthly attendance with date
  filters and CSV/PDF downloads.

### Phase 11 - Export, backup and tests

```powershell
# Create and list backups (database + faces + model + key)
.\.venv\Scripts\python.exe backup.py create
.\.venv\Scripts\python.exe backup.py list

# Restore (makes a safety backup first, then asks for YES)
.\.venv\Scripts\python.exe backup.py restore data\backups\backup_YYYYMMDD_HHMMSS.zip

# Automated tests
.\.venv\Scripts\python.exe -m pytest -q
```

The tests use a temporary database and cover lockout, 2FA, audit logging,
consent/withdrawal, parent notifications (late, absent, left early), daily
summary counts and occupancy. Streamlit `AppTest` smoke-tests all 14 pages.

### Phase 12 - Documentation and evaluation

- `docs/ARCHITECTURE.md` - system, ER, login, attendance and privacy diagrams
  (Mermaid) plus module responsibilities.
- `docs/FINAL_EVALUATION.md` - 10-minute demo script, screenshot checklist, viva
  questions and final checklist.
- Save evaluation screenshots in `docs/screenshots/`.

### Configuration added in these phases

| Setting | Default | Purpose |
|---|---|---|
| `ENCRYPT_BIOMETRICS` | `1` | Encrypt face photos with Fernet |
| `BIOMETRIC_RETENTION_DAYS` | `365` | Consent age before cleanup |
| `MAX_LOGIN_ATTEMPTS` | `5` | Failures before lockout |
| `LOGIN_WINDOW_MINUTES` | `10` | Failure counting window |
| `LOCK_MINUTES` | `5` | Lockout duration |
| `SMTP_HOST` / `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_FROM` | blank | Optional email delivery |
| `ATTENDANCE_DB` | `data/attendance.db` | Test database override |
| `STAFF_MIN_FACES` | `3` | Min face photos before staff face login can be enabled |
| `STAFF_FACE_CONFIDENCE_MAX` | `65.0` | LBPH distance limit for a staff face match |

---

## 5f. Student dashboard and face login

### Student dashboard (`pages/11_Student_Dashboard.py`)

A student signs in with a normal account, but the role is `student` and the
account is linked to one student record.

1. As an admin/teacher, open **Manage Students → Login accounts**.
2. Choose role **student**, pick the linked student, and create the account.
   Each student can have only one login.
3. The student signs in on the same login page and is sent straight to the
   **Student Dashboard**.

The dashboard shows only that student's own data:

- Student ID, roll number and class.
- Sessions, Present, Late, Absent, Left Early and attendance percentage.
- Today's attendance, subject-wise attendance and full history.
- CSV, Excel and PDF downloads of their history.
- Their own messages (absent/late alerts sent to the student audience).

Teachers and admins can open the same page and pick a student to preview, but
this preview mode is read-only and is not shown to student accounts.

### Face login for admin/teacher accounts (`staff_auth.py`)

This is separate from student attendance recognition, so staff photos never
affect class attendance marking.

1. Sign in with a password and open **Security → Face login (biometrics)**.
2. Take at least `STAFF_MIN_FACES` (default 3) enrollment photos.
3. Click **Train staff face model**. This saves
   `data/staff_lbph_model.yml` + `data/staff_lbph_labels.json` and enables face
   login for the current account.
4. On the login page use the **Face login** tab, take one photo and click
   **Sign in with face**. If TOTP 2FA is enabled, the code is still required.

Staff photos are stored in `data/staff_faces/` (encrypted with the same Fernet
key), ignored by Git, and can be removed from the Security page. Face login is
optional; password login always works as a fallback.

---

## 5g. Advanced security, privacy and AI features

Most of these features are built on top of the existing pages so the demo flow
stays the same. CO2 monitoring adds one new page. Each row below says where to
see it.

### Emergency classroom alert

- **Notifications → 🚨 Emergency alerts** raises a Fire / Medical / Lockdown /
  Evacuation / Security / Other alert with an optional location.
- While any alert is **active**, a red banner appears in the **sidebar on every
  page** for admins, teachers and students.
- A teacher or admin marks it **resolved**; the emergency and its resolution are
  also written to the audit log.

### Unknown device login detection

- Each account remembers the browser/device it first signed in from
  (`known_devices`, keyed by a hash of the User-Agent).
- Signing in from a **new device** raises an `UNKNOWN_DEVICE` notification for
  admins; a new IP still raises `SUSPICIOUS_LOGIN`.
- **Security → Login devices** lists devices with first/last seen; an admin can
  **Trust** or **Forget** a device. Forgetting it makes the next sign-in alert
  again.

### Tamper-proof attendance logs

- Every attendance change (entry, return, exit alert, left early, permitted
  exit, manual correction) is appended to `attendance_ledger` as a SHA-256
  **hash chain**: each row hashes the previous hash plus its own contents.
- **Security → Tamper-proof attendance logs → Verify attendance integrity**
  recomputes the whole chain. Editing a stored row or a ledger record breaks the
  chain and is reported.
- `detect_tampering()` also flags attendance rows that changed without a ledger
  entry and rows that disagree with the ledger.

### Role-based access control (RBAC)

- `permissions.py` defines a named permission matrix for `admin`, `teacher` and
  `student` (for example `manage_users`, `mark_attendance`, `raise_emergency`,
  `verify_integrity`, `erase_biometrics`).
- Pages keep their existing `require_login(roles=[...])` checks and additionally
  ask `can(user, "...")` before sensitive buttons.
- **Security → Role-based access control** shows the full matrix and your own
  permissions.

### Biometric data auto-deletion

- `maybe_auto_purge_biometrics()` runs the retention policy **at most once a
  day**, automatically, when a user signs in.
- **Privacy → Automatic biometric deletion** shows the policy, the last run, a
  **Run now** button, and a manual "older than N days" cleanup.

### AI model performance monitoring

- **Analytics → AI model performance monitoring** shows total decisions,
  accepted/rejected counts, acceptance rate and average confidence for accepted
  vs rejected faces, for the selected date range.
- Every decision is stored in `recognition_events`.

### Explainable AI attendance decisions

- Recognition results now include `confidence`, `threshold`, `reason` and a
  plain-language `explanation`.
- **Phase 3**, **Phase 4** and **Analytics** show *why* a face was accepted or
  rejected (for example "confidence 82 is above the threshold 70" or "two
  students matched almost equally, so the system refused to guess").

### Offline attendance mode

- **Phase 4 → Offline attendance mode** queues a mark in
  `offline_attendance_queue` when the connection/camera server drops.
- **Sync now** replays the queue through the normal `mark_seen` Present/Late
  rules; failed rows keep their error so nothing is silently lost.

### Privacy-preserving face processing

- All detection and recognition run **on this laptop**; no cloud calls.
- Unknown faces are logged as a count/confidence row only, **no image is saved**.
- Stored face crops are encrypted at rest.
- **Privacy → Privacy-preserving face processing** shows the counts and the
  **Erase all stored face biometrics** panic button (admin only).

### Fairness monitoring

- **Analytics → Fairness monitoring across classes** shows acceptance/rejection
  rates and average confidence per class, plus the gap versus the overall rate.
- A large negative gap flags a class that is rejected more often, pointing to
  lighting or photo-quality problems rather than bias in the model itself.

### Tampering and database change alerts

- SQLite **triggers** on `students`, `attendance` and `users` write every raw
  INSERT/UPDATE/DELETE to `db_change_log`.
- **Security** can show the raw change log next to the hash-chain ledger.
- When `detect_tampering()` finds a problem it raises an admin notification
  (throttled to once per 10 minutes) and writes a `TAMPER_DETECTED` audit entry.

### Multi-camera support

- Set `CAMERA_INDICES=0,1` (or `0,1,2`) to register several USB/IP cameras. The
  default is `0`, the built-in laptop camera.
- **Phase 3** and **Phase 4** now have a **Camera** selector, a **Probe cameras**
  button (shows which indexes produce a frame) and a **Scan all cameras** sweep
  that recognizes one frame per camera to cover a larger classroom.
- Every sweep frame is logged like a normal recognition, so AI monitoring and
  unknown-face alerts keep working.

### Automatic lecture summary (educational AI)

- **Phase 7 → Automatic lecture summary (AI)** writes a short lesson report from
  the session's attendance, punctuality, exit/return events, CO2 average/peak and
  your own notes.
- It adds **recommendations** (for example: low attendance follow-up, more
  ventilation, reiterate the start time) and can be downloaded as Markdown.
- It is generated **locally and deterministically** (`lecture_summary.py`), so it
  works offline and gives the same explanation for the same data.

### CO2 monitoring (IoT)

- New page **Classroom Environment (CO2)** (`pages/12_Classroom_Environment.py`).
- Three ways to feed readings: **manual entry**, **CSV import**, or an **HTTP IoT
  endpoint** set with `CO2_IOT_URL` (JSON like `{"ppm": 850}`). A built-in
  **simulator** demonstrates it without hardware.
- Thresholds are `CO2_WARN_PPM` (1000) and `CO2_DANGER_PPM` (1500). Poor air
  raises a `CO2_ALERT` notification for admins/teachers, and the lecture summary
  includes the lesson's average and peak.

---

## 6. Common errors and fixes

| Error |Fix|
|---|---|
| `Camera could not be opened` | Close Teams/Zoom/Skype, check Windows camera privacy, try another USB port, or change `CAMERA_INDEX` in `config.py` to `1`. |
| `Camera stopped responding` | Reconnect webcam, stop camera, then start again. Phase 9 will handle this without marking students missing. |
| `No face detected` | Improve lighting, move closer, remove cap/mask, look at the lens. |
| `2 faces detected` | Only one student should be in frame while registering. |
| `Roll number may contain only...` | Use letters, numbers, `-` or `_`. Example: `2024CSE001`. |
| `duplicate roll number` | Use a different roll number or delete the old student later. |
| `face-recognition / dlib error` | Expected on this Python 3.13 setup. We use OpenCV LBPH instead. Do not install dlib unless Visual C++ is available. |
| `LBPH is not available` | You installed `opencv-python`. Run `pip uninstall -y opencv-python` then `pip install opencv-contrib-python`. |
| Students skipped while training | Their photo files were deleted. Re-register those students. |
| Wrong name shown for a face | Rebuild the model, lower `LBPH_CONFIDENCE_MAX`, raise `LBPH_MARGIN`, and register 10 photos per student (front, slight left, slight right, glasses on/off). Run `check_model.py` to see confusion. |
| `Tkinter not found` | Reinstall Python with the optional `tcl/tk` component checked. |
| Login says wrong username/password | Open `http://localhost:8501`, use `admin` / `admin123`, press Ctrl+F5. Still failing? Run `.\.venv\Scripts\python.exe reset_login.py` to reset the admin account. |
| Login page keeps coming back | You are probably on an old tab/server. Close the tab, stop extra Python windows, then run `RUN_BROWSER.bat` again. |

---

## 7. Limitations so far

- LBPH is less accurate than dlib/face_recognition. It works on a CPU but needs
  good lighting and several clear photos per student.
- Haar cascade can miss faces in dim light, at sharp angles, or with masks.
- Rebuild the model whenever a student is added, deleted or re-photographed.
- The Streamlit page is local-only (`localhost`). To host it publicly you would
  need a server plus HTTPS, and browser camera permission; the OpenCV mode would
  not work remotely.
- Photos are stored as small 200x200 crops to keep the project fast on a laptop
  without a GPU.
- Face images are personal data. They are encrypted at rest, ignored by Git, and
  deleted when consent is withdrawn.
- Exit alerts and Left Early detection only run while a monitored scan is
  active; there is no background service in the browser version.
- The Fernet key is stored on the same laptop. It protects copied photo files,
  not a fully compromised Windows account; use disk encryption and protect
  backups.
- Email/SMS delivery needs SMTP/provider credentials. Without them, parent
  messages stay in the in-app Notifications page.
- MySQL support is prepared (`mysql_schema.sql`, `mysql_adapter.py`) but was not
  executed here because MySQL is not installed.

---

## 8. Feature map

| Feature | Where |
|---|---|
| Student ID and roll management | Registration + Manage Students |
| Multi-face recognition | Phase 3 / Phase 4 |
| Entry and exit tracking | Phase 6 + Phase 7 (recorded `exit_time`) |
| Present and absent lists | Phase 7 report tabs |
| Attendance history | Phase 7 + Analytics |
| Exit time recording | Phase 6 exit alert + Phase 7 report |
| Left Early detection | Phase 6 + Phase 7 (auto + manual) |
| Return detection | Phase 6 |
| Late arrival detection | Phase 4 / Phase 6 |
| Teacher dashboard | Teacher Dashboard page |
| Attendance percentage | Phase 7 + Analytics |
| PDF, Excel and CSV reports | Phase 7 + Analytics |
| Unknown face alert | Phase 3/4/6 + Dashboard |
| Camera failure alert | Phase 3/4/6 + Dashboard |
| Break management | Phase 6 (DB backed) |
| Permission-based exit | Phase 6 |
| Instant notifications | Dashboard (notifications table) |
| Subject-wise attendance | Analytics |
| Daily and monthly reports | Analytics |
| Manual attendance correction | Phase 7 |
| Admin and teacher login | `auth.py` + Manage Students |
| Student accounts and dashboard | `auth.py` + `pages/11_Student_Dashboard.py` |
| Face (biometric) login for staff | `staff_auth.py` + `auth.py` + Security page |
| Classroom occupancy | Teacher Dashboard |
| Two-factor authentication | Security page (`auth.py` + TOTP) |
| Encrypted biometric storage | `biometrics.py` + Security page |
| Suspicious login detection | `database.py` + Security page |
| Consent management | Registration + Privacy page |
| Consent withdrawal and deletion | Privacy page |
| Biometric retention cleanup | Privacy page + `purge_expired_biometrics()` |
| Parent notifications | Notifications page + attendance hooks |
| Student notifications (absent) | Notifications page + `push_student_notification()` |
| Teacher alerts | Notifications page + Dashboard |
| Daily summary | Notifications page (`generate_daily_summary()`) |
| Live analytics and timeline | Teacher Dashboard |
| Emergency classroom alert | Notifications page + sidebar banner |
| Unknown device login detection | `database.py` known_devices + Security page |
| Tamper-proof attendance logs | `attendance_ledger` + Security verify |
| Role-based access control | `permissions.py` + Security page |
| Biometric data auto-deletion | `maybe_auto_purge_biometrics()` + Privacy page |
| AI model performance monitoring | Analytics + `recognition_events` |
| Explainable AI decisions | Phase 3 / Phase 4 / Analytics |
| Offline attendance mode | Phase 4 offline queue |
| Privacy-preserving processing | Privacy page + `biometrics.py` |
| Fairness monitoring | Analytics fairness report |
| Tampering / DB change alerts | `db_change_log` triggers + Security page |
| Multi-camera support | `CAMERA_INDICES` + Phase 3 / Phase 4 camera selector and sweep |
| Automatic lecture summary | `lecture_summary.py` + Phase 7 report |
| CO2 monitoring (IoT) | `pages/12_Classroom_Environment.py` + `co2_readings` |
| Backup and recovery | `backup.py` |
| Automated tests | `tests/` (`pytest`) |
| Architecture diagrams | `docs/ARCHITECTURE.md` |
| Evaluation guide | `docs/FINAL_EVALUATION.md` |


## 9. Final testing checklist

- Register 2 students with 5-10 photos each.
- Build model in Phase 2.
- Test recognition (known + unknown face).
- Start class session in Phase 4 (correct class name).
- Confirm Present/Late/Absent marking.
- In Phase 6, test missing alert, return, permitted exit, break pause, and class end.
- Leave a present student out of frame until they are marked **Left Early**; then confirm the report shows Left Early.
- Unplug/block camera during scan: app should show camera error and must NOT mark students missing.
- Export CSV/Excel/PDF in Phase 7, check the present/absent tabs and test manual
  correction.
- Open the Teacher Dashboard: occupancy, notifications, unknown faces, events.
- In Analytics, pick a date range and download the CSV, Excel and PDF.
- Delete a test student in Manage Students and rebuild model.
- On Security: enable 2FA, log out, confirm the code is required, then disable
  it. Check encryption status and the audit log.
- On Security: enroll 3+ staff face photos, train the staff face model, log out,
  then sign in from the **Face login** tab (and confirm 2FA is still asked for
  when enabled).
- Create a student login in Manage Students, sign in as that student, and
  confirm the Student Dashboard shows only that student's data.
- On Privacy: record consent, withdraw it for a test student, confirm the photos
  are deleted and the model needs rebuilding.
- On Notifications: send a test parent message and generate a daily summary.
- On Notifications → Emergency alerts: raise a Fire alert and confirm the red
  sidebar banner appears on another page; then resolve it.
- On Security → Login devices: confirm this laptop is listed; forget it, sign in
  again and check the admin receives an `UNKNOWN_DEVICE` alert.
- On Security: click **Verify attendance integrity** and confirm the hash chain
  is OK; check the raw database-change log.
- On Analytics: run a scan, then confirm AI performance, fairness and the
  explainability table fill in.
- On Phase 4: save an offline mark and click **Sync now**; confirm it is applied.
- On Privacy: run the automatic retention check and view the privacy summary.
- Set `CAMERA_INDICES=0,1` (if you have two cameras) and confirm the camera
  selector and **Scan all cameras** work.
- On Phase 7: add teacher notes and download the automatic lecture summary.
- On Classroom Environment (CO2): add a reading (or simulate), check the status
  colour and chart, and confirm a high reading raises a `CO2_ALERT`.
- Create a backup, then run `pytest -q` and confirm all 24 tests pass.
