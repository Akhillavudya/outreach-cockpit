"""Pulls your edits back out of an existing workbook.

This is the safety net the whole design rests on. Before any file is
rewritten, every column you own is lifted out and keyed by Lead ID, so a
re-run refreshes the scraped data underneath your notes without touching
them.

Columns are located by their header text rather than by position, so
reordering or inserting a column later won't silently shift your data into
the wrong field. Rows are found the same way: every sheet is walked looking
for header rows, which means the two sections on a category sheet, the four
blank rows between them, and the single CALL LIST sheet older workbooks used
are all read by the same code with nothing to keep in sync.
"""

from __future__ import annotations

import datetime as dt
import os

from openpyxl import load_workbook

from . import layout as L


def _cell_date(value):
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return None


def _header_positions(row) -> dict[str, int] | None:
    """Column key -> index, if this row is one of the workbook's header rows."""
    by_header = L.header_map()
    pos: dict[str, int] = {}
    for i, cell in enumerate(row):
        key = by_header.get(str(cell).strip() if cell is not None else "")
        if key:
            pos[key] = i
    # Lead ID is the merge key. Without it a row of headers is no use, and
    # requiring it keeps SKIPPED - which shares several header names - out.
    return pos if "lead_id" in pos else None


def _read_sheet(ws_f, ws_v, edits: dict[str, dict]) -> None:
    """Walk one sheet, collecting your columns from every section it holds."""
    rows_f = list(ws_f.iter_rows(values_only=True))
    rows_v = list(ws_v.iter_rows(values_only=True))
    pos: dict[str, int] | None = None

    for r_f, r_v in zip(rows_f, rows_v):
        found = _header_positions(r_f)
        if found is not None:
            # A new section starts here; everything below it uses these
            # positions until the next header row.
            pos = found
            continue
        if pos is None:
            continue  # title or banner rows above the first header

        i = pos["lead_id"]
        lead_id = r_f[i] if i < len(r_f) else None
        if not lead_id:
            continue  # a blank row in the gap between the two sections

        row: dict = {}
        for key in L.USER_KEYS:
            i = pos.get(key)
            if i is None or i >= len(r_f):
                continue
            raw_f = r_f[i]
            raw_v = r_v[i] if i < len(r_v) else None

            if key == "next_followup":
                # A formula still sitting there means you never overrode
                # it, so let the sheet keep suggesting.
                if isinstance(raw_f, str) and raw_f.startswith("="):
                    continue
                d = _cell_date(raw_f) or _cell_date(raw_v)
                if d:
                    row[key] = d
                continue

            value = raw_v if raw_v not in (None, "") else raw_f
            if value in (None, ""):
                continue
            if key == "last_contact":
                d = _cell_date(value)
                if d:
                    row[key] = d
                continue
            row[key] = value

        if row:
            edits[str(lead_id)] = row


def read_user_edits(path: str) -> dict[str, dict]:
    """lead_id -> {your columns}. Empty dict if there's no file yet.

    Every lead-bearing sheet is read, so a workbook split into one sheet per
    category gives back one flat map exactly as the single-sheet layout did.
    A lead can only appear once in a city, so there is nothing to merge.
    """
    if not os.path.exists(path):
        return {}

    # Two passes: one sees formulas, one sees the values Excel cached.
    # next_followup is both a suggestion and yours to override, and telling
    # those apart is the difference between keeping and clobbering a date
    # you deliberately set.
    wb_f = load_workbook(path, data_only=False, read_only=True)
    wb_v = load_workbook(path, data_only=True, read_only=True)
    try:
        edits: dict[str, dict] = {}
        for name in wb_f.sheetnames:
            if name in L.NON_DATA_SHEETS or name not in wb_v.sheetnames:
                continue
            _read_sheet(wb_f[name], wb_v[name], edits)
        return edits
    finally:
        wb_f.close()
        wb_v.close()


def read_custom_lists(path: str) -> tuple[list[str], list[str]]:
    """Statuses and outcomes you added by hand on the LISTS sheet."""
    if not os.path.exists(path):
        return [], []
    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        if L.SHEET_LISTS not in wb.sheetnames:
            return [], []
        ws = wb[L.SHEET_LISTS]
        statuses, outcomes = [], []
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i == 0:
                continue
            if len(row) > 0 and row[0] and str(row[0]).strip():
                statuses.append(str(row[0]).strip())
            if len(row) > 1 and row[1] and str(row[1]).strip():
                outcomes.append(str(row[1]).strip())
        # The trailing hint line on the sheet isn't a status.
        statuses = [s for s in statuses if not s.startswith("Edit these")]
        return statuses, outcomes
    finally:
        wb.close()
