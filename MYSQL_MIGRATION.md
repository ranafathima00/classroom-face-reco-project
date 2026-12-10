# MySQL migration guide

The app is **working today on SQLite** (`data/attendance.db`). This laptop does
not have a MySQL server installed, so SQLite stays the default and the live demo
cannot break. Everything below is the MySQL switch, ready to run once MySQL is
installed.

Files involved:

| File | Purpose |
|---|---|
| `mysql_schema.sql` | All tables/indexes for MySQL (includes `left_early`) |
| `mysql_adapter.py` | Small wrapper so the SQLite-style calls work on MySQL |
| `config.py` | `DB_BACKEND` + `MYSQL_*` settings from environment variables |
| `database.py` | Picks SQLite or MySQL in `db_connection()` / `init_db()` |

---

## Step 1 - Install MySQL Server

1. Download **MySQL Installer (Community)** from
   <https://dev.mysql.com/downloads/installer/>.
2. Choose **Custom** and install:
   - MySQL Server 8.0 (or newer)
   - MySQL Workbench
3. When asked for the root password, write it down.
4. Keep port **3306** and the Windows service **MySQL80** enabled.
5. Open **Services** and confirm `MySQL80` is **Running**.

Check from PowerShell:

```powershell
Get-Service MySQL80
```

## Step 2 - Create the database and a user

Open **MySQL Workbench** -> connect to `localhost` -> run:

```sql
CREATE DATABASE classroom_attendance
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE USER 'attendance'@'localhost' IDENTIFIED BY 'ChangeThis123!';
GRANT ALL PRIVILEGES ON classroom_attendance.* TO 'attendance'@'localhost';
FLUSH PRIVILEGES;
```

You can also run `mysql_schema.sql` in Workbench now, but it is optional:
the app creates the tables on first start.

## Step 3 - Install the Python connector

```powershell
.\.venv\Scripts\python.exe -m pip install mysql-connector-python
```

Add it to `requirements.txt` when you switch (optional):

```
mysql-connector-python>=9,<10
```

## Step 4 - Point the app at MySQL

PowerShell, current window only:

```powershell
$env:DB_BACKEND = "mysql"
$env:MYSQL_HOST = "127.0.0.1"
$env:MYSQL_PORT = "3306"
$env:MYSQL_USER = "attendance"
$env:MYSQL_PASSWORD = "ChangeThis123!"
$env:MYSQL_DATABASE = "classroom_attendance"
```

Permanent (new windows):

```powershell
setx DB_BACKEND mysql
setx MYSQL_HOST 127.0.0.1
setx MYSQL_PORT 3306
setx MYSQL_USER attendance
setx MYSQL_PASSWORD ChangeThis123!
setx MYSQL_DATABASE classroom_attendance
```

> Close and reopen the terminal after `setx`.

## Step 5 - Test the connection

```powershell
$env:PYTHONPATH = (Get-Location).Path
.\.venv\Scripts\python.exe -c "import database as d; d.init_db(); print('mysql ok'); print(d.list_students())"
```

Expected: `mysql ok` and an empty list (or your rows).

## Step 6 - Start the app

Same command as always:

```powershell
$env:PYTHONPATH = (Get-Location).Path
.\.venv\Scripts\python.exe -m streamlit run app_streamlit.py --server.address 127.0.0.1 --server.port 8501 --server.headless true --browser.gatherUsageStats false
```

`init_db()` reads `mysql_schema.sql` and creates every table on first run.
Face photos stay in `data/faces/`, so recognition keeps working unchanged.

## Step 7 - Verify

1. Register a student (or confirm `list_students()` shows rows).
2. Start a session in Phase 4 and mark attendance in Phase 6.
3. Open **Analytics** and **Teacher Dashboard**.
4. Confirm rows in Workbench:

```sql
USE classroom_attendance;
SELECT * FROM students;
SELECT * FROM attendance ORDER BY id DESC LIMIT 10;
SELECT * FROM notifications ORDER BY id DESC LIMIT 10;
```

## Step 8 - Switch back to SQLite

Remove the variables (current window):

```powershell
Remove-Item Env:DB_BACKEND, Env:MYSQL_HOST, Env:MYSQL_PORT, Env:MYSQL_USER, Env:MYSQL_PASSWORD, Env:MYSQL_DATABASE -ErrorAction SilentlyContinue
```

For permanent variables use `setx DB_BACKEND sqlite`. SQLite data was never
deleted, so the old demo is exactly as you left it.

---

## Moving existing data (optional)

The MySQL database starts empty. Two options:

1. **Simplest:** re-register the students (photos are in `data/faces/`, but the
   database rows are not). The recognition model rebuilds automatically.
2. **Copy rows:** with SQLite as the source, write a one-off Python script that
   reads `students`, `class_sessions`, `attendance`, `attendance_events`,
   `users` and inserts the same rows into MySQL. Keep the same IDs, then reset
   auto-increment:

```sql
ALTER TABLE students AUTO_INCREMENT = 1000;
ALTER TABLE class_sessions AUTO_INCREMENT = 1000;
ALTER TABLE attendance AUTO_INCREMENT = 100000;
ALTER TABLE attendance_events AUTO_INCREMENT = 100000;
```

Do this only after a backup of `data/attendance.db`. Ask if you want the copy
script generated for your exact rows.

## Common MySQL errors

| Error | Fix |
|---|---|
| `Can't connect to MySQL server on '127.0.0.1'` | Start the `MySQL80` service; check port 3306. |
| `Unknown database 'classroom_attendance'` | Run the `CREATE DATABASE` statement in Step 2. |
| `Access denied for user` | Wrong password/user; re-run the `CREATE USER` + `GRANT` statements. |
| `No module named mysql` | Run Step 3 with the `.venv` Python. |
| `Duplicate key name` on startup | You edited `mysql_schema.sql`; keep the `KEY ...` lines inside `CREATE TABLE`, not as separate `CREATE INDEX`. |
| `Invalid default value` | MySQL is older than 8.0.13; upgrade, or replace the `DATE_FORMAT(NOW(), ...)` defaults with `DEFAULT NULL` and let the app write times. |
| App starts but shows old data | `DB_BACKEND` is still `sqlite` in this terminal; re-run Step 4. |

## Notes and limits

- Time columns are `VARCHAR(19)` on purpose: the Python code compares and
  displays time strings exactly like SQLite. Switching them to `DATETIME` would
  need extra conversions in `database.py`.
- `mysql_adapter.py` translates `?` to `%s`, `INSERT OR IGNORE` to
  `INSERT IGNORE`, and `datetime('now','localtime')` to `NOW()`.
- The adapter is only imported when `DB_BACKEND=mysql`; SQLite users do not
  need `mysql-connector-python` installed.
- The MySQL path is prepared but **not executed on this laptop** because no
  MySQL server is available here. Test Step 5 before relying on it in a demo.
