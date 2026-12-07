"""Backup and recovery tool (Phase 11).

Examples:
    python backup.py create
    python backup.py list
    python backup.py restore data/backups/backup_20261207_120000.zip

A backup is a single .zip with the SQLite database, the face gallery, the
trained model and the encryption key. Restoring makes a safety backup first.
Biometric data is included, so keep backups private.
"""

from __future__ import annotations

import argparse
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

from config import BASE_DIR, DATA_DIR, DB_BACKEND, DB_PATH

BACKUP_DIR = DATA_DIR / "backups"
# Everything that makes the app work. data/backups is excluded to avoid nesting.
INCLUDE = [
    "data/attendance.db",
    "data/lbph_model.yml",
    "data/lbph_labels.json",
    "data/face_key.key",
    "data/faces",
]
INCLUDE_FILES = ["mysql_schema.sql", "MYSQL_MIGRATION.md"]


def _iter_items():
    for relative in INCLUDE:
        path = BASE_DIR / relative
        if not path.exists():
            continue
        if path.is_dir():
            for file in sorted(path.rglob("*")):
                if file.is_file():
                    yield file, file.relative_to(BASE_DIR).as_posix()
        else:
            yield path, relative
    for relative in INCLUDE_FILES:
        path = BASE_DIR / relative
        if path.exists():
            yield path, relative


def create_backup(label: str = "") -> Path:
    if DB_BACKEND != "sqlite":
        raise SystemExit(
            "Backup is implemented for the SQLite database. For MySQL use "
            "mysqldump (see MYSQL_MIGRATION.md)."
        )
    if not DB_PATH.exists():
        raise SystemExit("No database found. Start the app once first.")

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = f"_{label}" if label else ""
    target = BACKUP_DIR / f"backup_{stamp}{suffix}.zip"

    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for file, arcname in _iter_items():
            archive.write(file, arcname)

    return target


def list_backups() -> list[tuple[Path, str]]:
    if not BACKUP_DIR.exists():
        return []
    items = []
    for path in sorted(BACKUP_DIR.glob("*.zip"), reverse=True):
        size_mb = path.stat().st_size / (1024 * 1024)
        items.append((path, f"{size_mb:.2f} MB"))
    return items


def _safe_extract(archive: zipfile.ZipFile, destination: Path) -> None:
    destination = destination.resolve()
    for member in archive.infolist():
        target = (destination / member.filename).resolve()
        if not str(target).startswith(str(destination)):
            raise SystemExit(f"Unsafe path in backup: {member.filename}")
        if member.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(member) as source, open(target, "wb") as handle:
            shutil.copyfileobj(source, handle)


def restore_backup(archive_path: Path, yes: bool = False) -> None:
    archive_path = Path(archive_path)
    if not archive_path.exists():
        raise SystemExit(f"Backup not found: {archive_path}")
    if not yes:
        answer = input(
            "Restoring overwrites the current database and face gallery. "
            "Type YES to continue: "
        ).strip()
        if answer != "YES":
            raise SystemExit("Cancelled.")

    safety = create_backup(label="before_restore")
    print(f"Safety backup created: {safety}")

    with zipfile.ZipFile(archive_path, "r") as archive:
        _safe_extract(archive, BASE_DIR)

    print(f"Restored from {archive_path.name}. Restart the Streamlit app.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Classroom attendance backups")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="Create a new backup zip")
    create.add_argument("--label", default="", help="Optional short label")

    sub.add_parser("list", help="List existing backups")

    restore = sub.add_parser("restore", help="Restore from a backup zip")
    restore.add_argument("archive")
    restore.add_argument("--yes", action="store_true", help="Skip confirmation")

    args = parser.parse_args()

    if args.command == "create":
        path = create_backup(args.label)
        print(f"Backup created: {path}")
    elif args.command == "list":
        items = list_backups()
        if not items:
            print("No backups yet.")
        for path, size in items:
            print(f"{path.name:40} {size}")
    elif args.command == "restore":
        restore_backup(Path(args.archive), yes=args.yes)


if __name__ == "__main__":
    main()
