"""Test configuration: use a throwaway database, never the real one."""

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_TEMP = Path(tempfile.gettempdir()) / "opencode" / "classroom_tests"
_TEMP.mkdir(parents=True, exist_ok=True)
os.environ["ATTENDANCE_DB"] = str(_TEMP / "test_attendance.db")
# Keep tests away from the real encrypted gallery.
os.environ["ENCRYPT_BIOMETRICS"] = "0"

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_database():
    db_file = Path(os.environ["ATTENDANCE_DB"])
    if db_file.exists():
        db_file.unlink()
    from database import init_db

    init_db()
    yield db_file
