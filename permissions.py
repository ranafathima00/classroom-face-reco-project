"""Role-based access control (RBAC).

The app already hides pages with ``require_login(roles=[...])``. This module
adds a named permission layer so each sensitive action can be checked with the
same vocabulary on every page.

Roles
-----
admin    full control of students, staff, security and data
teacher  classroom operation: sessions, recognition, attendance, reports
student  read-only view of their own dashboard and messages
"""

from __future__ import annotations


ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": {
        "manage_students",
        "manage_users",
        "manage_sessions",
        "run_recognition",
        "mark_attendance",
        "manual_correction",
        "view_reports",
        "send_notifications",
        "raise_emergency",
        "resolve_emergency",
        "view_security",
        "manage_devices",
        "verify_integrity",
        "manage_privacy",
        "run_retention",
        "erase_biometrics",
        "manage_offline_sync",
        "view_ai_monitoring",
        "view_own_dashboard",
    },
    "teacher": {
        "manage_students",
        "manage_sessions",
        "run_recognition",
        "mark_attendance",
        "manual_correction",
        "view_reports",
        "send_notifications",
        "raise_emergency",
        "view_security",
        "view_ai_monitoring",
        "view_own_dashboard",
    },
    "student": {
        "view_own_dashboard",
    },
}

PERMISSION_LABELS: dict[str, str] = {
    "manage_students": "Add / edit / delete students",
    "manage_users": "Create and delete staff accounts",
    "manage_sessions": "Start and end class sessions",
    "run_recognition": "Run face recognition",
    "mark_attendance": "Mark attendance",
    "manual_correction": "Correct attendance manually",
    "view_reports": "View and export reports",
    "send_notifications": "Send parent / student messages",
    "raise_emergency": "Raise an emergency alert",
    "resolve_emergency": "Resolve an emergency alert",
    "view_security": "Open the Security page",
    "manage_devices": "Trust / forget login devices",
    "verify_integrity": "Run tamper checks",
    "manage_privacy": "Manage consent and contacts",
    "run_retention": "Run biometric retention cleanup",
    "erase_biometrics": "Erase all stored face biometrics",
    "manage_offline_sync": "Queue and sync offline attendance",
    "view_ai_monitoring": "View AI performance and fairness",
    "view_own_dashboard": "Open the student dashboard",
}


def has_permission(role: str | None, permission: str) -> bool:
    """True when the role is allowed to do ``permission``."""
    if not role:
        return False
    return permission in ROLE_PERMISSIONS.get(role, set())


def permissions_for(role: str | None) -> set[str]:
    return set(ROLE_PERMISSIONS.get(role or "", set()))


def can(user: dict | None, permission: str) -> bool:
    """Convenience helper for the Streamlit pages (``can(user, '...')``)."""
    if not user:
        return False
    return has_permission(user.get("role"), permission)


def require_permission(user: dict | None, permission: str) -> None:
    """Raise PermissionError when a page-level action is not allowed."""
    if not can(user, permission):
        raise PermissionError(
            "Your role does not have permission to do this action "
            f"({permission})."
        )


def permission_matrix() -> list[dict]:
    """Rows for the Security page table."""
    rows = []
    for permission, label in PERMISSION_LABELS.items():
        rows.append(
            {
                "permission": permission,
                "description": label,
                "admin": "Yes" if has_permission("admin", permission) else "-",
                "teacher": "Yes" if has_permission("teacher", permission) else "-",
                "student": "Yes" if has_permission("student", permission) else "-",
            }
        )
    return rows
