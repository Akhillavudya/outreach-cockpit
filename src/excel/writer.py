"""Renders the workbook.

xlsxwriter can only create files, never edit them, which is exactly the
discipline this design wants: every run rebuilds the file from the merged
data, so there is one code path and no half-updated states. Your edits get
carried across by excel/reader.py before this module ever runs.

One workbook per city. Inside it, DASHBOARD, then one worksheet per
category, then SKIPPED / LISTS / PITCH. Every category sheet is split into
section 1 (no website - the businesses you are actually selling to) and
section 2 (has a website), with four blank rows between them.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Iterable

import xlsxwriter

from . import layout as L
from ..util import instagram_url

# Row buffer below the last section so dropdowns and formats still apply if
# you add a few businesses by hand.
SPARE_ROWS = 50


def _score(lead: dict) -> int:
    """Python mirror of priority_formula, used only to sort rows.

    The cell still holds the real formula - this just decides row order so
    the best leads are already at the top when you open the file.
    """
    web = lead.get("web_status") or "None"
    reviews = lead.get("reviews") or 0
    rating = lead.get("rating") or 0
    score = 0
    if web in L.WEAK_WEB:
        score += 40
    if web == "Social Only":
        score += 15
    score += 20 * min(reviews / 100, 1)
    if rating >= 4:
        score += 10
    if lead.get("phone"):
        score += 10
    if lead.get("chain") != "Yes":
        score += 5
    return round(score)


def _plural(n: int) -> str:
    return "business" if n == 1 else "businesses"


def _data_rows(section: tuple[int, int]) -> tuple[int, int]:
    """A section's (header, last) 0-based rows as its 1-based Excel data range.

    An empty section collapses onto its own header row rather than to an
    inverted range: COUNT over a text cell is zero, which is the answer we
    want, and every reference stays valid.
    """
    header, last = section
    if last > header:
        return header + 2, last + 1
    return header + 1, header + 1


def _group_by_category(leads: list[dict], categories: Iterable[str]
                       ) -> list[tuple[str, list[dict]]]:
    """One (category, leads) pair per worksheet, best leads first inside each.

    Categories are taken in the order given - config order, so the sheet tabs
    read the way you think about the work - with anything the data turned up
    that wasn't asked for appended alphabetically rather than dropped.
    """
    buckets: dict[str, list[dict]] = {}
    for lead in leads:
        buckets.setdefault((lead.get("category") or "").strip() or L.UNCATEGORISED,
                           []).append(lead)

    ordered: list[str] = []
    for category in categories:
        name = (category or "").strip()
        if name in buckets and name not in ordered:
            ordered.append(name)
    ordered += sorted(set(buckets) - set(ordered))

    return [(name, sorted(buckets[name], key=_score, reverse=True)) for name in ordered]


def merge_lists(builtin: list[str], custom: Iterable[str] | None) -> list[str]:
    """Keep every built-in, append anything you added on the LISTS sheet.

    Built-ins are never dropped even if you delete one, because rows in the
    file may still be using it and a value missing from the dropdown source
    makes Excel flag the cell as invalid.
    """
    out = list(builtin)
    for item in custom or []:
        if item not in out:
            out.append(item)
    return out


class WorkbookWriter:
    def __init__(self, path: str, city: str, pitches: dict[str, str] | None = None,
                 statuses: Iterable[str] | None = None,
                 outcomes: Iterable[str] | None = None):
        self.path = path
        self.city = city
        self.pitches = {**L.DEFAULT_PITCHES, **(pitches or {})}
        self.statuses = merge_lists(L.STATUSES, statuses)
        self.outcomes = merge_lists(L.OUTCOMES, outcomes)
        self.book = xlsxwriter.Workbook(path, {"default_date_format": "dd-mmm-yy"})
        self._make_formats()

    # -- formats ----------------------------------------------------------
    def _make_formats(self) -> None:
        b = self.book
        self.f = {}

        # Header bands make ownership obvious at a glance: grey = the script
        # owns it and you can't type there, amber = yours, blue = computed.
        self.f["h_script"] = b.add_format({
            "bold": True, "bg_color": "#44546A", "font_color": "white",
            "border": 1, "align": "left", "valign": "vcenter", "text_wrap": True,
        })
        self.f["h_user"] = b.add_format({
            "bold": True, "bg_color": "#BF8F00", "font_color": "white",
            "border": 1, "align": "left", "valign": "vcenter", "text_wrap": True,
        })
        self.f["h_formula"] = b.add_format({
            "bold": True, "bg_color": "#2E75B6", "font_color": "white",
            "border": 1, "align": "left", "valign": "vcenter", "text_wrap": True,
        })

        common = {"valign": "top", "border": 1, "border_color": "#D9D9D9"}
        specs: dict[str, dict[str, Any]] = {
            "text": {},
            "wrap": {"text_wrap": True},
            "name": {"bold": True},
            "id": {"font_color": "#A6A6A6", "align": "center"},
            "phone": {"align": "left"},
            "int": {"num_format": "0", "align": "center"},
            "rating": {"num_format": "0.0", "align": "center"},
            "money": {"num_format": "₹#,##0", "align": "right"},
            "date": {"num_format": "dd-mmm-yy", "align": "center"},
            "link": {"font_color": "#0563C1", "underline": 1, "align": "center"},
        }
        for key, extra in specs.items():
            self.f[f"lock_{key}"] = b.add_format({**common, **extra, "locked": True})
            self.f[f"open_{key}"] = b.add_format({
                **common, **extra, "locked": False, "bg_color": "#FFFDF5",
            })

        self.f["title"] = b.add_format({"bold": True, "font_size": 16, "font_color": "#44546A"})
        self.f["sub"] = b.add_format({"font_color": "#808080", "italic": True})
        self.f["sec"] = b.add_format({
            "bold": True, "font_size": 11, "font_color": "white", "bg_color": "#44546A",
        })

        # The two section bands. Section 1 is orange because it is the half
        # of the sheet you came here for; section 2 is the same slate as
        # every other "reference" band in the file.
        band = {"bold": True, "font_size": 12, "font_color": "white",
                "align": "left", "valign": "vcenter", "indent": 1}
        self.f["band1"] = b.add_format({**band, "bg_color": "#C55A11"})
        self.f["band2"] = b.add_format({**band, "bg_color": "#44546A"})
        self.f["lbl"] = b.add_format({"align": "left"})
        self.f["num"] = b.add_format({"num_format": "0", "align": "right", "bold": True})
        self.f["pct"] = b.add_format({"num_format": "0.0%", "align": "right", "bold": True})
        self.f["cash"] = b.add_format({"num_format": "₹#,##0", "align": "right", "bold": True})
        self.f["pitch"] = b.add_format({"text_wrap": True, "valign": "top", "border": 1})
        self.f["pitch_key"] = b.add_format({
            "bold": True, "valign": "top", "border": 1, "bg_color": "#F2F2F2",
        })
        self.f["sheet_link"] = b.add_format({
            "font_color": "#0563C1", "underline": 1, "align": "left",
        })

    # -- public -----------------------------------------------------------
    def build(self, leads: list[dict], skipped: list[dict], categories: Iterable[str]) -> None:
        groups = _group_by_category(leads, categories)

        # The dashboard reads from the category sheets, so it has to exist
        # before them to sit first in the tab strip, but be filled in after
        # them once their row ranges are known.
        dash = self.book.add_worksheet(L.SHEET_DASH)

        blocks: list[tuple[str, int, int]] = []     # whole sheet, both sections
        no_web: list[tuple[str, int, int]] = []     # section 1 only
        for category, rows in groups:
            # The fixed sheets are seeded as taken, so a category called
            # "LISTS" gets renamed rather than colliding with the real one.
            name = L.sheet_name_for(category, {b[0] for b in blocks} | L.NON_DATA_SHEETS)
            whole, section_one = self._category_sheet(name, category, rows)
            blocks.append((name, *whole))
            no_web.append((name, *section_one))

        self._dashboard(dash, len(leads), groups, blocks, no_web)
        self._skipped(skipped)
        self._lists()
        self._pitch()
        self.book.close()

    # -- one sheet per category -------------------------------------------
    def _category_sheet(self, name: str, category: str, leads: list[dict]
                        ) -> tuple[tuple[int, int], tuple[int, int]]:
        """Write one category's two sections.

        Returns two (first, last) Excel row pairs: the whole sheet, and
        section 1 on its own. The whole-sheet range spans both sections
        including the gap - the blank rows and the section-2 header sitting
        in the middle of it are empty or text, and so are invisible to every
        COUNTIF/SUM the dashboard runs over them.
        """
        ws = self.book.add_worksheet(name)
        ws.freeze_panes(*L.FREEZE_AT)

        without = [lead for lead in leads if not L.has_website(lead)]
        with_site = [lead for lead in leads if L.has_website(lead)]

        for i, col in enumerate(L.COLUMNS):
            base = "open" if col.owner == "user" else "lock"
            ws.set_column(i, i, col.width, self.f[f"{base}_{col.fmt}"])

        row = 0
        first_section = self._section(
            ws, row, "band1",
            f"{L.SECTION_ONE}  —  {category}, {self.city}  ·  "
            f"{len(without)} {_plural(len(without))}",
            without,
        )
        # +1 steps past the last row of section 1, then exactly four blank rows.
        row = first_section[1] + 1 + L.GAP_ROWS

        second_section = self._section(
            ws, row, "band2",
            f"{L.SECTION_TWO}  ·  {len(with_site)} {_plural(len(with_site))}",
            with_site,
        )

        # One autofilter per sheet is all Excel allows, so it goes on section
        # 1 - the half you slice by status while working the phone.
        head, last = first_section
        if without:
            ws.autofilter(head, 0, last, len(L.COLUMNS) - 1)
        elif with_site:
            ws.autofilter(second_section[0], 0, second_section[1], len(L.COLUMNS) - 1)

        bands = [first_section, second_section]
        self._validate(ws, bands)
        self._colour(ws, bands)

        # Locked scraped columns mean Excel will refuse an interactive sort,
        # so rows are written pre-sorted by priority. Use the filter arrows
        # for day-to-day slicing; Review > Unprotect Sheet if you must sort.
        ws.protect("", {
            "format_cells": True, "format_columns": True, "format_rows": True,
            "sort": True, "autofilter": True, "select_locked_cells": True,
            "select_unlocked_cells": True,
        })
        return (1, second_section[1] + 1), _data_rows(first_section)

    def _section(self, ws, row: int, band: str, title: str,
                 leads: list[dict]) -> tuple[int, int]:
        """Band, header row, then the rows. Returns (header_row, last_row), 0-based.

        With no leads the last row is the header row itself, which keeps
        every range non-empty and every section visible - an empty section
        that says so is more use than one that silently isn't there.
        """
        ws.set_row(row, 22)
        ws.merge_range(row, 0, row, len(L.COLUMNS) - 1, title, self.f[band])

        header = row + 1
        ws.set_row(header, 30)
        for i, col in enumerate(L.COLUMNS):
            style = {"script": "h_script", "user": "h_user", "formula": "h_formula"}[col.owner]
            ws.write(header, i, col.header, self.f[style])

        for offset, lead in enumerate(leads, start=1):
            self._write_row(ws, header + offset, lead)

        return header, header + len(leads)

    def _write_row(self, ws, r: int, lead: dict) -> None:
        excel_row = r + 1
        for i, col in enumerate(L.COLUMNS):
            base = "open" if col.owner == "user" else "lock"
            fmt = self.f[f"{base}_{col.fmt}"]

            # next_followup is the one cell that is both computed and yours.
            # If you typed a real date it comes back as a date and wins;
            # otherwise the suggestion formula goes back in.
            if col.key == "next_followup":
                override = lead.get("next_followup")
                if isinstance(override, (dt.date, dt.datetime)):
                    ws.write_datetime(r, i, override, fmt)
                else:
                    ws.write_formula(r, i, L.followup_formula(excel_row), fmt, "")
                continue

            if col.key in L.FORMULAS:
                cached = _score(lead) if col.key == "priority" else ""
                ws.write_formula(r, i, L.FORMULAS[col.key](excel_row), fmt, cached)
                continue

            if col.key == "whatsapp":
                url = lead.get("whatsapp_url")
                ws.write_url(r, i, url, fmt, "Chat") if url else ws.write_blank(r, i, None, fmt)
                continue

            if col.key == "maps_link":
                url = lead.get("maps_link")
                ws.write_url(r, i, url, fmt, "Map") if url else ws.write_blank(r, i, None, fmt)
                continue

            # The handle is the label, not "DM" - on a lead with no phone
            # number it's the thing you search for and read out, and a cell
            # saying "DM" would hide it.
            if col.key == "instagram":
                handle = lead.get("instagram") or ""
                url = instagram_url(handle)
                (ws.write_url(r, i, url, fmt, f"@{handle}") if url
                 else ws.write_blank(r, i, None, fmt))
                continue

            value = lead.get(col.key)
            if value is None or value == "":
                ws.write_blank(r, i, None, fmt)
            elif col.fmt == "date" and isinstance(value, (dt.date, dt.datetime)):
                ws.write_datetime(r, i, value, fmt)
            elif col.fmt in ("int", "rating", "money"):
                try:
                    ws.write_number(r, i, float(value), fmt)
                except (TypeError, ValueError):
                    ws.write_string(r, i, str(value), fmt)
            else:
                ws.write_string(r, i, str(value), fmt)

    def _validate(self, ws, bands: list[tuple[int, int]]) -> None:
        """Dropdowns over both sections. Spare rows only under the last one,
        because anything added between the sections would eat the gap."""
        n_status = len(self.statuses) + 1
        n_outcome = len(self.outcomes) + 1

        for i, (header, last) in enumerate(bands):
            top = header + 1
            bottom = max(last, top) + (SPARE_ROWS if i == len(bands) - 1 else 0)

            ws.data_validation(top, L.index_of("status"), bottom, L.index_of("status"), {
                "validate": "list",
                "source": f"={L.SHEET_LISTS}!$A$2:$A${n_status}",
                "error_title": "Pick a status",
                "error_message": "Choose from the list, or add your own on the LISTS sheet.",
            })
            ws.data_validation(top, L.index_of("outcome"), bottom, L.index_of("outcome"), {
                "validate": "list",
                "source": f"={L.SHEET_LISTS}!$B$2:$B${n_outcome}",
                "error_type": "warning",
            })
            ws.data_validation(top, L.index_of("attempts"), bottom, L.index_of("attempts"), {
                "validate": "integer", "criteria": "between", "minimum": 0, "maximum": 99,
                "error_type": "warning",
            })
            ws.data_validation(top, L.index_of("quoted"), bottom, L.index_of("quoted"), {
                "validate": "decimal", "criteria": ">=", "value": 0, "error_type": "warning",
            })
            for key in ("next_followup", "last_contact"):
                ws.data_validation(top, L.index_of(key), bottom, L.index_of(key), {
                    "validate": "date", "criteria": ">=", "minimum": dt.date(2020, 1, 1),
                    "error_type": "warning",
                    "error_message": "That doesn't look like a date.",
                })

    def _colour(self, ws, bands: list[tuple[int, int]]) -> None:
        g = L.col_letter("status")
        o = L.col_letter("due")
        f = L.col_letter("web_status")
        name_col = L.index_of("name")

        def fill(bg: str, font: str) -> Any:
            return self.book.add_format({"bg_color": bg, "font_color": font})

        for header, last in bands:
            top = header + 1
            bottom = max(last, top)
            # A conditional-format formula is anchored to the first row of the
            # range it is applied to, so each section needs its own row number.
            n = top + 1  # Excel row of the first data row in this section

            # Order matters: a WON row should stay green even if its follow-up
            # date has gone stale, so the closed states are tested first.
            rules = [
                (f'=${g}{n}="WON"', fill("#C6EFCE", "#006100")),
                (f'=OR(${g}{n}="Do Not Call",${g}{n}="Not Interested")',
                 fill("#FFC7CE", "#9C0006")),
                (f'=OR(${g}{n}="Closed Down",${g}{n}="Duplicate")',
                 fill("#E7E6E6", "#909090")),
                (f'=${o}{n}="OVERDUE"', fill("#FFD966", "#7F6000")),
                (f'=${o}{n}="TODAY"', fill("#FFF2CC", "#7F6000")),
            ]
            for formula, fmt in rules:
                ws.conditional_format(top, 0, bottom, len(L.COLUMNS) - 1, {
                    "type": "formula", "criteria": formula,
                    "format": fmt, "stop_if_true": True,
                })

            # Your hottest segment, flagged on the business name itself. Most
            # of section 1 lights up; in section 2 it picks out the dead and
            # free-builder sites, which is exactly who to call there.
            hot = "OR(" + ",".join(f'${f}{n}="{w}"' for w in L.WEAK_WEB) + ")"
            ws.conditional_format(top, name_col, bottom, name_col, {
                "type": "formula", "criteria": f"={hot}",
                "format": self.book.add_format({"bold": True, "font_color": "#C55A11"}),
            })

    # -- DASHBOARD --------------------------------------------------------
    def _ranges(self, blocks: list[tuple[str, int, int]], key: str) -> list[str]:
        """One A1 reference per category sheet, for the given column."""
        c = L.col_letter(key)
        return [f"{L.quote_sheet(s)}!${c}${a}:${c}${b}" for s, a, b in blocks]

    def _across(self, parts: list[str]) -> str:
        """Add one term per sheet. No sheets at all is a legitimate zero."""
        return "+".join(parts) if parts else "0"

    def _count(self, blocks, key: str, criteria: str) -> str:
        return self._across([f"COUNTIF({r},{criteria})" for r in self._ranges(blocks, key)])

    def _count2(self, blocks, key_a: str, crit_a: str, key_b: str, crit_b: str) -> str:
        pairs = zip(self._ranges(blocks, key_a), self._ranges(blocks, key_b))
        return self._across([f"COUNTIFS({a},{crit_a},{b},{crit_b})" for a, b in pairs])

    def _sum(self, blocks, key: str) -> str:
        return self._across([f"SUM({r})" for r in self._ranges(blocks, key)])

    def _sumif(self, blocks, key_if: str, criteria: str, key_sum: str) -> str:
        pairs = zip(self._ranges(blocks, key_if), self._ranges(blocks, key_sum))
        return self._across([f"SUMIF({a},{criteria},{b})" for a, b in pairs])

    def _count_filled(self, blocks, key: str) -> str:
        return self._across([f"COUNT({r})" for r in self._ranges(blocks, key)])

    def _dashboard(self, ws, n: int, groups: list[tuple[str, list[dict]]],
                   blocks: list[tuple[str, int, int]],
                   no_web: list[tuple[str, int, int]]) -> None:
        ws.set_column(0, 0, 30)
        ws.set_column(1, 1, 14)
        ws.set_column(2, 2, 3)
        ws.set_column(3, 3, 30)
        ws.set_column(4, 4, 11)
        ws.set_column(5, 5, 11)
        ws.hide_gridlines(2)

        no_site = sum(1 for _cat, rows in groups
                      for lead in rows if not L.has_website(lead))

        ws.write(0, 0, f"{self.city} — Lead Dashboard", self.f["title"])
        ws.write(1, 0,
                 f"Rebuilt {dt.date.today():%d %b %Y} · {n} leads across "
                 f"{len(blocks)} category {'sheet' if len(blocks) == 1 else 'sheets'} · "
                 f"{no_site} with no website",
                 self.f["sub"])

        row = 3
        ws.merge_range(row, 0, row, 1, "  DO THIS TODAY", self.f["sec"])
        row += 1
        today = [
            ("Follow-ups overdue", self._count(blocks, "due", '"OVERDUE"')),
            ("Follow-ups due today", self._count(blocks, "due", '"TODAY"')),
            ("Never called yet", self._count(blocks, "status", '"New"')),
            ("Uncalled & high priority (60+)",
             self._count2(blocks, "status", '"New"', "priority", '">=60"')),
        ]
        for label, formula in today:
            ws.write(row, 0, label, self.f["lbl"])
            ws.write_formula(row, 1, "=" + formula, self.f["num"], 0)
            row += 1

        row += 1
        ws.merge_range(row, 0, row, 1, "  PIPELINE", self.f["sec"])
        row += 1
        for status in self.statuses:
            ws.write(row, 0, status, self.f["lbl"])
            ws.write_formula(row, 1, "=" + self._count(blocks, "status", f'"{status}"'),
                             self.f["num"], 0)
            row += 1

        # Right-hand column starts level with DO THIS TODAY.
        r2 = 4
        ws.merge_range(r2 - 1, 3, r2 - 1, 5, "  WEB PRESENCE", self.f["sec"])
        for web in L.WEB_STATUSES:
            ws.write(r2, 3, web, self.f["lbl"])
            ws.write_formula(r2, 4, "=" + self._count(blocks, "web_status", f'"{web}"'),
                             self.f["num"], 0)
            r2 += 1

        r2 += 1
        ws.merge_range(r2, 3, r2, 5, "  MONEY", self.f["sec"])
        r2 += 1
        quoted_total = self._sum(blocks, "quoted")
        quoted_count = self._count(blocks, "quoted", '">0"')
        money = [
            ("Total quoted", f"={quoted_total}", "cash"),
            ("Won value", "=" + self._sumif(blocks, "status", '"WON"', "quoted"), "cash"),
            # AVERAGEIF can't be added across sheets, so the average is taken
            # the long way round from the two figures above it.
            ("Average quote", f"=IFERROR(({quoted_total})/({quoted_count}),0)", "cash"),
        ]
        for label, formula, style in money:
            ws.write(r2, 3, label, self.f["lbl"])
            ws.write_formula(r2, 4, formula, self.f[style], 0)
            r2 += 1

        r2 += 1
        ws.merge_range(r2, 3, r2, 5, "  CONVERSION", self.f["sec"])
        r2 += 1
        warm = ",".join(f'"{s}"' for s in
                        ["Interested", "Demo Sent", "Quote Sent", "Negotiating", "WON"])
        contacted = self._count_filled(blocks, "last_contact")
        warm_count = self._across(
            [f"SUM(COUNTIF({r},{{{warm}}}))" for r in self._ranges(blocks, "status")])
        won = self._count(blocks, "status", '"WON"')
        conv = [
            ("Businesses contacted", f"={contacted}", "num"),
            ("Warm or better", f"={warm_count}", "num"),
            ("Contact → warm", f"=IFERROR(({warm_count})/({contacted}),0)", "pct"),
            ("Contact → won", f"=IFERROR(({won})/({contacted}),0)", "pct"),
        ]
        for label, formula, style in conv:
            ws.write(r2, 3, label, self.f["lbl"])
            ws.write_formula(r2, 4, formula, self.f[style], 0)
            r2 += 1

        if blocks:
            r2 += 1
            ws.merge_range(r2, 3, r2, 5, "  BY CATEGORY", self.f["sec"])
            r2 += 1
            ws.write(r2, 3, "Sheet", self.f["h_script"])
            ws.write(r2, 4, "Leads", self.f["h_script"])
            ws.write(r2, 5, "No site", self.f["h_script"])
            r2 += 1
            # Counting the priority column counts data rows: it holds a number
            # on every lead row and text in the two header rows.
            for whole, section_one, (_cat, rows) in zip(blocks, no_web, groups):
                ws.write_url(r2, 3, f"internal:{L.quote_sheet(whole[0])}!A1",
                             self.f["sheet_link"], whole[0])
                ws.write_formula(r2, 4, "=" + self._count_filled([whole], "priority"),
                                 self.f["num"], len(rows))
                ws.write_formula(r2, 5, "=" + self._count_filled([section_one], "priority"),
                                 self.f["num"],
                                 sum(1 for lead in rows if not L.has_website(lead)))
                r2 += 1

    # -- SKIPPED ----------------------------------------------------------
    def _skipped(self, rows: list[dict]) -> None:
        ws = self.book.add_worksheet(L.SHEET_SKIP)
        ws.write(0, 0, "Filtered out — nothing is deleted silently", self.f["title"])
        ws.write(1, 0, "If something here shouldn't have been skipped, tell me and "
                       "I'll loosen the filter.", self.f["sub"])

        for i, (_key, header, width) in enumerate(L.SKIP_COLUMNS):
            ws.write(3, i, header, self.f["h_script"])
            ws.set_column(i, i, width, self.f["lock_text"])

        for r, item in enumerate(rows, start=4):
            for i, (key, _h, _w) in enumerate(L.SKIP_COLUMNS):
                value = item.get(key)
                if key == "maps_link" and value:
                    ws.write_url(r, i, value, self.f["lock_link"], "Map")
                else:
                    ws.write(r, i, "" if value is None else str(value), self.f["lock_text"])

        if rows:
            ws.autofilter(3, 0, 3 + len(rows), len(L.SKIP_COLUMNS) - 1)
        ws.freeze_panes(4, 0)

    # -- LISTS ------------------------------------------------------------
    def _lists(self) -> None:
        ws = self.book.add_worksheet(L.SHEET_LISTS)
        ws.set_column(0, 0, 20)
        ws.set_column(1, 1, 26)
        ws.set_column(2, 2, 16)
        ws.write(0, 0, "Status", self.f["h_user"])
        ws.write(0, 1, "Outcome", self.f["h_user"])
        ws.write(0, 2, "Web Status", self.f["h_script"])
        for r, v in enumerate(self.statuses, start=1):
            ws.write(r, 0, v)
        for r, v in enumerate(self.outcomes, start=1):
            ws.write(r, 1, v)
        for r, v in enumerate(L.WEB_STATUSES, start=1):
            ws.write(r, 2, v)
        ws.write(len(self.statuses) + 3, 0,
                 "Edit these and they show up in the dropdowns on the next run.",
                 self.f["sub"])

    # -- PITCH ------------------------------------------------------------
    def _pitch(self) -> None:
        ws = self.book.add_worksheet(L.SHEET_PITCH)
        ws.set_column(0, 0, 22)
        ws.set_column(1, 1, 92)
        ws.write(0, 0, "Openers", self.f["title"])
        ws.write(1, 0, "Match the line to the Web Status in column F.", self.f["sub"])

        row = 3
        ws.write(row, 0, "Web Status", self.f["h_script"])
        ws.write(row, 1, "What to say", self.f["h_script"])
        row += 1
        for key in L.WEB_STATUSES:
            ws.set_row(row, 34)
            ws.write(row, 0, key, self.f["pitch_key"])
            ws.write(row, 1, self.pitches.get(key, ""), self.f["pitch"])
            row += 1

        row += 1
        ws.write(row, 0, "Specific problems", self.f["h_script"])
        ws.write(row, 1, "What to say (from the Web Issues column)", self.f["h_script"])
        row += 1
        for key, text in L.ISSUE_PITCHES.items():
            ws.set_row(row, 30)
            ws.write(row, 0, key, self.f["pitch_key"])
            ws.write(row, 1, text, self.f["pitch"])
            row += 1


def write_workbook(path: str, city: str, leads: list[dict], skipped: list[dict],
                   categories: Iterable[str], pitches: dict[str, str] | None = None,
                   statuses: Iterable[str] | None = None,
                   outcomes: Iterable[str] | None = None) -> None:
    """Write the city's workbook: one worksheet per category, two sections each.

    `categories` fixes the tab order. A list keeps the order you pass; a set
    is sorted, so the file is the same every run either way.
    """
    if not isinstance(categories, (list, tuple)):
        categories = sorted(categories or [])
    WorkbookWriter(path, city, pitches, statuses, outcomes).build(leads, skipped, categories)
