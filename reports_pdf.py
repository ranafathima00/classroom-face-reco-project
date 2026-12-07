"""PDF report generation (reportlab).

Used by the Streamlit report and analytics pages to offer a printable PDF
next to the CSV download. Nothing here talks to the database: callers pass
plain dict rows.
"""

import io
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return str(value)


def _table(rows, columns, page_width):
    """Build a reportlab Table with a repeating header row."""
    style = ParagraphStyle(
        "cell",
        fontName="Helvetica",
        fontSize=7.5,
        leading=9,
        wordWrap="CJK",
    )
    header_style = ParagraphStyle(
        "head",
        fontName="Helvetica-Bold",
        fontSize=7.5,
        leading=9,
        textColor=colors.white,
    )

    data = [[Paragraph(str(title), header_style) for title, _ in columns]]
    for row in rows:
        item = dict(row) if not isinstance(row, dict) else row
        data.append([Paragraph(_cell(item.get(key)), style) for _, key in columns])

    # Approximate column widths from header length, then scale to page width.
    weights = [max(6, min(28, len(str(title)))) for title, _ in columns]
    total = sum(weights)
    widths = [(page_width - 18 * mm) * (w / total) for w in weights]

    table = Table(data, colWidths=widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f4e79")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9aa7b1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f6fa")]),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return table


def table_pdf(
    title: str,
    rows,
    columns=None,
    subtitle: str = "",
    landscape_page: bool = True,
) -> bytes:
    """Render any list of dicts to a PDF and return the bytes."""
    buffer = io.BytesIO()
    page_size = landscape(A4) if landscape_page else A4
    doc = SimpleDocTemplate(
        buffer,
        pagesize=page_size,
        leftMargin=9 * mm,
        rightMargin=9 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
        title=title,
    )

    styles = getSampleStyleSheet()
    heading = ParagraphStyle(
        "heading2",
        parent=styles["Heading2"],
        fontSize=14,
        spaceAfter=4,
        textColor=colors.HexColor("#1f4e79"),
    )
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8, textColor=colors.grey)

    flow = [Paragraph(title, heading)]
    if subtitle:
        flow.append(Paragraph(subtitle, small))
    flow.append(Paragraph(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", small))
    flow.append(Spacer(1, 5 * mm))

    rows = [dict(r) if not isinstance(r, dict) else r for r in rows]
    if not rows:
        flow.append(Paragraph("No data for this report.", styles["Normal"]))
    else:
        if columns is None:
            keys = list(rows[0].keys())
            columns = [(key.replace("_", " ").title(), key) for key in keys]
        flow.append(_table(rows, columns, page_size[0]))

    doc.build(flow)
    return buffer.getvalue()


# Session report columns (matches get_session_report output).
SESSION_COLUMNS = [
    ("Student ID", "student_code"),
    ("Roll No", "roll_number"),
    ("Name", "name"),
    ("Class", "class_name"),
    ("Status", "status"),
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


def session_pdf(session, report) -> bytes:
    """Full attendance PDF for one class session, with a summary line."""
    session = dict(session) if not isinstance(session, dict) else session
    rows = [dict(r) if not isinstance(r, dict) else r for r in report]

    total = len(rows)
    present = sum(1 for r in rows if r.get("base_status") == "Present")
    late = sum(1 for r in rows if r.get("base_status") == "Late")
    absent = sum(1 for r in rows if r.get("base_status") == "Absent")
    early = sum(1 for r in rows if r.get("left_early"))
    pct = round(((present + late) / total) * 100, 1) if total else 0.0

    subtitle = (
        f"Subject: {session.get('subject', '')} | Class: {session.get('class_name', '')} | "
        f"Time: {session.get('start_time', '')} to {session.get('end_time', '')} | "
        f"Present: {present} | Late: {late} | Absent: {absent} | "
        f"Left Early: {early} | Attendance: {pct}%"
    )
    return table_pdf(
        f"Attendance Report - Session #{session.get('id', '')}",
        rows,
        columns=SESSION_COLUMNS,
        subtitle=subtitle,
    )


def summary_pdf(title: str, rows, subtitle: str = "") -> bytes:
    """PDF for summary tables (overall / subject / daily / monthly)."""
    return table_pdf(title, rows, subtitle=subtitle)
