"""Excel (.xlsx) exports built with openpyxl."""
from __future__ import annotations

import io
from datetime import date, timedelta

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import services
from .models import LeaveRequest, LeaveStatus, TimeEntry, WorkType

HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
HEADER_FONT = Font(bold=True, color="FFFFFF")


def _write_header(ws, headers: list[str]) -> None:
    ws.append(headers)
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"


def _append(ws, values: list) -> None:
    """Append a row; user text must stay text.

    openpyxl turns any string starting with "=" into a formula, so a note or a name
    like `=HYPERLINK(...)` would run in the administrator's spreadsheet.
    """
    ws.append(values)
    for cell in ws[ws.max_row]:
        if isinstance(cell.value, str) and cell.data_type == "f":
            cell.data_type = "s"


def _display_name(user) -> str:
    return user.full_name if user.is_active_employee else f"{user.full_name} (inactive)"


def _autosize(ws) -> None:
    for idx, column in enumerate(ws.columns, start=1):
        width = max((len(str(c.value)) for c in column if c.value is not None), default=8)
        ws.column_dimensions[get_column_letter(idx)].width = min(max(width + 2, 10), 45)


def build_workbook(year: int, month: int) -> io.BytesIO:
    """Workbook with three sheets for the given month: summary, entries, leave."""
    wb = Workbook()

    # --- Summary -----------------------------------------------------------
    ws = wb.active
    ws.title = "Summary"
    _write_header(
        ws,
        ["Employee", "Days worked", "Hours worked", *[w.label for w in WorkType]],
    )
    for row in services.monthly_report(year, month):
        _append(
            ws,
            [
                _display_name(row["user"]),
                row["days_worked"],
                float(row["hours"]),
                *[float(row["by_type"].get(w, 0)) for w in WorkType],
            ],
        )
    _autosize(ws)

    # --- Entries -----------------------------------------------------------
    ws = wb.create_sheet("Attendance")
    _write_header(
        ws,
        ["Employee", "Date", "Start", "End", "Break (min)", "Work type", "Hours", "Note"],
    )
    entries = (
        TimeEntry.query.join(TimeEntry.user)
        .filter(
            TimeEntry.work_date >= _first_day(year, month),
            TimeEntry.work_date <= _last_day(year, month),
        )
        .order_by(TimeEntry.work_date, TimeEntry.user_id, TimeEntry.start_time)
        .all()
    )
    for e in entries:
        _append(
            ws,
            [
                _display_name(e.user),
                e.work_date,
                e.start_time.strftime("%H:%M"),
                e.end_time.strftime("%H:%M"),
                e.break_minutes,
                e.work_type_label,
                float(e.hours),
                e.note or "",
            ],
        )
    for row in ws.iter_rows(min_row=2, min_col=2, max_col=2):
        for cell in row:
            cell.number_format = "DD.MM.YYYY"
    _autosize(ws)

    # --- Leave -------------------------------------------------------------
    ws = wb.create_sheet("Absences")
    _write_header(
        ws,
        ["Employee", "Type", "From", "To", "Working days", "Of which this month", "Status", "Note"],
    )
    leaves = (
        LeaveRequest.query.join(LeaveRequest.user)
        .filter(
            LeaveRequest.status == LeaveStatus.APPROVED,
            LeaveRequest.start_date <= _last_day(year, month),
            LeaveRequest.end_date >= _first_day(year, month),
        )
        .order_by(LeaveRequest.start_date)
        .all()
    )
    for r in leaves:
        _append(
            ws,
            [
                _display_name(r.user),
                r.leave_type_label,
                r.start_date,
                r.end_date,
                r.working_days,
                services.count_working_days(
                    max(r.start_date, _first_day(year, month)),
                    min(r.end_date, _last_day(year, month)),
                ),
                r.status_label,
                r.note or "",
            ],
        )
    for row in ws.iter_rows(min_row=2, min_col=3, max_col=4):
        for cell in row:
            cell.number_format = "DD.MM.YYYY"
    _autosize(ws)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _first_day(year: int, month: int) -> date:
    return date(year, month, 1)


def _last_day(year: int, month: int) -> date:
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return nxt - timedelta(days=1)
