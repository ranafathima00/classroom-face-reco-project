"""Reset or create a local login account.

Use this when the admin login is lost.

Examples:
    .\\.venv\\Scripts\\python.exe reset_login.py
    .\\.venv\\Scripts\\python.exe reset_login.py admin admin123
    .\\.venv\\Scripts\\python.exe reset_login.py teacher1 mypass teacher
"""

import sys

from database import init_db, reset_password


def main() -> None:
    username = sys.argv[1] if len(sys.argv) > 1 else "admin"
    password = sys.argv[2] if len(sys.argv) > 2 else "admin123"
    role = sys.argv[3] if len(sys.argv) > 3 else "admin"

    init_db()
    action = reset_password(username, password, role)
    print(f"{action.title()} login: {username} / {password} ({role})")


if __name__ == "__main__":
    main()
