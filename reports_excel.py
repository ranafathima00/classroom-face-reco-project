"""Excel report generation (openpyxl).

Used by the Streamlit report and analytics pages to offer an .xlsx download
next to the CSV and PDF exports. Nothing here talks to the database: callers
pass plain dict rows.
"""

import io
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


HEADER_FILL = PatternFill("solid", fgColor="1F4E79")
HEADER_FONT = Font(color="FFFFFF", bold=True)
ALT_FILL = PatternFill("solid", fgColor="F2F6FA")


def _cell(value) -> str | int | float:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float)):
        return value
    return str(value)


def _write_sheet(ws, rows, columns):
    """Write a header plus rows and size the columns."""
    headers = [title for title, _ in columns]
    ws.append(headers)
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center")

    for index, row in enumerate(rows):
        item = dict(row) if not isinstance(row, dict) else row
        ws.append([_cell(item.get(key)) for _, key in columns])
        if index % 2 == 1:
            for cell in ws[ws.max_row]:
                cell.fill = ALT_FILL

    for column_index, (title, _) in enumerate(columns, start=1):
        letter = get_column_letter(column_index)
        longest = max(
            [len(str(title))]
            + [len(str(ws.cell(row=r, column=column_index).value or "")) for r in range(2, ws.max_row + 1)]
        )
        ws.column_dimensions[letter].width = min(max(10, longest + 2), 48)

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def table_xlsx(title: str, rows, columns=None) -> bytes:
    """Render any list of dicts to a single-sheet workbook and return bytes."""
    buffer = io.BytesIO()
    workbook = Workbook()
    ws = workbook.active
    ws.title = (title or "Report")[:31]

    rows = [dict(r) if not isinstance(r, dict) else r for r in rows]
    if columns is None:
        keys = list(rows[0].keys()) if rows else ["message"]
        columns = [(key.replace("_", " ").title(), key) for key in keys]

    _write_sheet(ws, rows, columns)
    if not rows:
        ws.append(["No data for this report."])
    workbook.save(buffer)
    return buffer.getvalue()


def workbook_xlsx(sheets) -> bytes:
    """Render several named tables into one workbook.

    ``sheets`` is an iterable of ``(sheet_name, rows, columns)`` tuples where
    ``columns`` may be ``None`` to use the row keys.
    """
    buffer = io.BytesIO()
    workbook = Workbook()
    workbook.remove(workbook.active)

    for sheet_name, rows, columns in sheets:
        ws = workbook.create_sheet((sheet_name or "Sheet")[:31])
        rows = [dict(r) if not isinstance(r, dict) else r for r in rows]
        if columns is None:
            keys = list(rows[0].keys()) if rows else ["message"]
            columns = [(key.replace("_", " ").title(), key) for key in keys]
        _write_sheet(ws, rows, columns)
        if not rows:
            ws.append(["No data for this report."])

    if not workbook.worksheets:
        workbook.create_sheet("Report")
    workbook.save(buffer)
    return buffer.getvalue()


# Session report columns (matches get_session_report output).
SESSION_COLUMNS = [
    ("Student ID", "student_code"),
    ("Roll No", "roll_number"),
    ("Name", "name"),
    ("Class", "class_name"),
    ("Status", "status"),
    ("Exit Time", "exit_time"),
    ("Left Early", "left_early"),
    ("Left Early At", "left_early_at"),
    ("First Seen", "first_seen"),
    ("Last Seen", "last_seen"),
    ("Exits", "exits"),
    ("Returns", "returns"),
    ("Away (sec)", "total_away_seconds"),
    ("Permitted Exit", "permitted_exit"),
    ("Manual", "manual_override"),
    ("Notes", "notes"),
]


def session_xlsx(session, report) -> bytes:
    """Full attendance workbook for one class session, with a summary row."""
    session = dict(session) if not isinstance(session, dict) else session
    rows = [dict(r) if not isinstance(r, dict) else r for r in report]

    total = len(rows)
    present = sum(1 for r in rows if r.get("base_status") == "Present")
    late = sum(1 for r in rows if r.get("base_status") == "Late")
    absent = sum(1 for r in rows if r.get("base_status") == "Absent")
    early = sum(1 for r in rows if r.get("left_early"))
    pct = round(((present + late) / total) * 100, 1) if total else 0.0

    buffer = io.BytesIO()
    workbook = Workbook()
    ws = workbook.active
    ws.title = "Attendance"

    ws.append([f"Attendance Report - Session #{session.get('id', '')}"])
    ws["A1"].font = Font(bold=True, size=14, color="1F4E79")
    ws.append(
        [
            f"Date: {session.get('session_date', '')} | Subject: {session.get('subject', '')} | "
            f"Class: {session.get('class_name', '')}"
        ]
    )
    ws.append(
        [
            f"Present: {present} | Late: {late} | Absent: {absent} | Left Early: {early} | "
            f"Attendance: {pct}%"
        ]
    )
    ws.append([f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"])
    ws.append([])

    header_row = ws.max_row + 1
    ws.append([title for title, _ in SESSION_COLUMNS])
    for cell in ws[header_row]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT

    for index, row in enumerate(rows):
        ws.append([_cell(row.get(key)) for _, key in SESSION_COLUMNS])
        if index % 2 == 1:
            for cell in ws[ws.max_row]:
                cell.fill = ALT_FILL

    for column_index, (title, _) in enumerate(SESSION_COLUMNS, start=1):
        letter = get_column_letter(column_index)
        longest = max(
            [len(str(title))]
            + [
                len(str(ws.cell(row=r, column=column_index).value or ""))
                for r in range(header_row + 1, ws.max_row + 1)
            ]
        )
        ws.column_dimensions[letter].width = min(max(10, longest + 2), 48)

    ws.freeze_panes = f"A{header_row + 1}"
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(len(SESSION_COLUMNS))}{max(ws.max_row, header_row)}"

    workbook.save(buffer)
    return buffer.getvalue()
