"""Shared workbook styling, so both report generators look like one document.

Extracted from demo_workbook.py, which previously owned these and was imported by the other
generator purely for its helpers - an odd dependency between two peer deliverables.
"""
from __future__ import annotations

from typing import Any, Sequence

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

NAVY = "1F3864"
LIGHT = "D9E1F2"
GREY = "F2F2F2"
AMBER = "FFF2CC"
RED = "F8CBAD"
GREEN = "E2EFDA"
BLUE = "DDEBF7"

WHITE_BOLD = Font(bold=True, color="FFFFFF")
BOLD = Font(bold=True)
WRAP = Alignment(wrap_text=True, vertical="top")
CENTER = Alignment(horizontal="center", vertical="top")
MONO = Font(name="Consolas", size=9)

_THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)

STATUS_FILL = {"DONE": GREEN, "IN PROGRESS": AMBER, "PENDING": RED, "BLOCKED": RED,
               "DEFERRED": GREY, "PARTIAL": AMBER, "N/A": GREY,
               "GREEN": GREEN, "AMBER": AMBER, "RED": RED, "UNKNOWN": GREY,
               "READ": BLUE, "WRITE": AMBER, "YES": AMBER, "NO": GREEN}


def fill(colour: str) -> PatternFill:
    return PatternFill("solid", fgColor=colour)


def title(ws: Any, span: str, text: str, size: int = 14) -> None:
    ws.merge_cells(span)
    first = span.split(":")[0]
    ws[first] = text
    ws[first].font = Font(bold=True, size=size, color="FFFFFF")
    ws[first].fill = fill(NAVY)
    ws[first].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[_row_of(first)].height = 26


def note(ws: Any, span: str, text: str, height: int = 30) -> None:
    ws.merge_cells(span)
    first = span.split(":")[0]
    ws[first] = text
    ws[first].font = Font(italic=True, size=9)
    ws[first].alignment = WRAP
    ws.row_dimensions[_row_of(first)].height = height


def header(ws: Any, row: int, headers: Sequence[str],
           widths: Sequence[int] | None = None) -> None:
    for column, text in enumerate(headers, 1):
        cell = ws.cell(row=row, column=column, value=text)
        cell.font = WHITE_BOLD
        cell.fill = fill(NAVY)
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        cell.border = BORDER
    if widths:
        for i, width in enumerate(widths, 1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = width
    ws.freeze_panes = ws.cell(row=row + 1, column=1)


def section(ws: Any, row: int, text: str) -> int:
    """A bold navy sub-heading inside a sheet. Returns the next free row."""
    cell = ws.cell(row=row, column=1, value=text)
    cell.font = Font(bold=True, size=11, color=NAVY)
    return row + 1


def rows(ws: Any, start_row: int, data: Sequence[Sequence[Any]],
         wrap_cols: Sequence[int] = (), fill_col: int | None = None,
         fill_map: dict[str, str] | None = None, mono_cols: Sequence[int] = ()) -> int:
    """Write data rows with borders. Returns the next free row."""
    row = start_row
    for record in data:
        for column, value in enumerate(record, 1):
            cell = ws.cell(row=row, column=column, value=value)
            cell.alignment = WRAP if column in wrap_cols else CENTER
            cell.border = BORDER
            if column in mono_cols:
                cell.font = MONO
                cell.alignment = WRAP
            if fill_col == column and fill_map:
                colour = fill_map.get(str(value).upper())
                if colour:
                    cell.fill = fill(colour)
                    cell.font = BOLD
        row += 1
    return row


def save(workbook: Any, path: str) -> str:
    """Save, falling back to a suffixed name if the target is open in Excel.

    This folder is OneDrive-synced and the workbook is the thing people open, so a save
    landing while Excel holds the file is routine. A run that has already spent its LLM
    calls must not lose its output to a file lock.
    """
    import os

    base, ext = os.path.splitext(os.path.abspath(path))
    for suffix in ("",) + tuple(f"_v{n}" for n in range(2, 12)):
        target = f"{base}{suffix}{ext}"
        try:
            workbook.save(target)
            return target
        except PermissionError:
            continue
    raise PermissionError(f"Could not write {path} or any _vN fallback - close the open copy.")


def _row_of(cell_ref: str) -> int:
    return int("".join(ch for ch in cell_ref if ch.isdigit()))
