"""The one test that must never fail: re-running must not cost you your notes.

    python tests/test_roundtrip.py

Simulates the real sequence - generate a sheet, work it in Excel, re-run with
newer data and a second category - and asserts that every column you own came
back untouched while the scraped columns underneath refreshed.

Also checks the shape of the workbook itself: one sheet per category, no
website first, has-a-website second, and exactly four blank rows between the
two. Notes have to survive a lead moving between those sections, which is
what happens the moment a business you called puts up a website.

Runs entirely in a temp folder against fake data. No network, no browser.
"""

from __future__ import annotations

import datetime as dt
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import openpyxl

from src.backup import snapshot
from src.excel import layout as L
from src.excel.reader import read_custom_lists, read_user_edits
from src.excel.writer import write_workbook
from src.store import GlobalList, Store, filter_and_dedupe

CITY = "Shillong"
failures: list[str] = []


def check(label: str, got, want) -> None:
    ok = got == want
    print(("  ok    " if ok else "  FAIL  ") + f"{label}: {got!r}")
    if not ok:
        failures.append(f"{label}: got {got!r}, wanted {want!r}")


def truthy(label: str, ok: bool) -> None:
    print(("  ok    " if ok else "  FAIL  ") + label)
    if not ok:
        failures.append(label)


def fake(category: str, items) -> list[dict]:
    return [dict(place_id=pid, city=CITY, category=category, name=name, phone=phone,
                 website="", web_status=web, web_issues="", rating=rating, reviews=reviews,
                 area="Police Bazar", address=f"Police Bazar, {CITY}, Meghalaya 793001",
                 hours="Monday, 10:00 AM to 7:00 PM", call_window="11:00-13:00",
                 maps_link=f"https://maps.google.com/?cid={pid}", chain="No", closed=0)
            for pid, name, phone, web, rating, reviews in items]


class Sheet:
    """A workbook read back the way a person reads it: rows, wherever they are.

    Header rows are found rather than assumed, so this doesn't care which
    sheet a lead landed on, or which of the two sections it landed in.
    """

    def __init__(self, path: str):
        self.wb = openpyxl.load_workbook(path)
        self.rows: dict[str, dict] = {}   # business name -> {header: value}
        self.where: dict[str, tuple[str, int]] = {}  # business name -> (sheet, row)
        self.cols: dict[str, dict[str, int]] = {}    # business name -> {header: column}
        self.headers: dict[str, list[int]] = {}      # sheet -> header row numbers

        for name in self.wb.sheetnames:
            if name in L.NON_DATA_SHEETS:
                continue
            ws = self.wb[name]
            self.headers[name] = []
            at: dict[str, int] | None = None
            for r in range(1, ws.max_row + 1):
                cells = {str(ws.cell(r, c).value).strip(): c
                         for c in range(1, ws.max_column + 1)
                         if ws.cell(r, c).value is not None}
                if "Lead ID" in cells:
                    at = cells
                    self.headers[name].append(r)
                    continue
                if not at or not ws.cell(r, at["Lead ID"]).value:
                    continue
                business = ws.cell(r, at["Business Name"]).value
                self.rows[business] = {h: ws.cell(r, i).value for h, i in at.items()}
                self.where[business] = (name, r)
                self.cols[business] = at

    def blank_run_before(self, sheet: str, row: int) -> int:
        """How many entirely blank rows sit directly above `row`."""
        ws = self.wb[sheet]
        n = 0
        for r in range(row - 1, 0, -1):
            if any(ws.cell(r, c).value is not None
                   for c in range(1, ws.max_column + 1)):
                break
            n += 1
        return n


def main() -> int:
    work = tempfile.mkdtemp(prefix="leadgen_test_")
    xlsx = os.path.join(work, f"{CITY}.xlsx")
    store = Store(os.path.join(work, "leads.db"))

    def rebuild():
        """Mirrors run.py's rebuild step."""
        edits = read_user_edits(xlsx)
        statuses, outcomes = read_custom_lists(xlsx)
        dnc = GlobalList(os.path.join(work, "donotcall.csv"))
        clients = GlobalList(os.path.join(work, "clients.csv"))

        merged = []
        for row in store.load_city(CITY):
            mine = edits.get(row["lead_id"], {})
            lead = {**row, **mine, "_has_edits": bool(mine)}
            lead["status"] = lead.get("status") or L.DEFAULT_STATUS
            merged.append(lead)

        for lead in merged:
            if lead["status"] == "Do Not Call":
                dnc.add(lead, "marked in the workbook")
            elif lead["status"] == "WON":
                clients.add(lead, "won")
        dnc.save()
        clients.save()

        keep, skipped = filter_and_dedupe(merged, dnc, clients,
                                          city=CITY, known_cities=["Shillong", "Guwahati"])
        snapshot(xlsx, os.path.join(work, "backups"))
        write_workbook(xlsx, CITY, keep, skipped,
                       {l.get("category") for l in keep},
                       statuses=statuses, outcomes=outcomes)
        return keep, skipped

    try:
        # --- first run -----------------------------------------------------
        store.upsert_many(fake("Dental Clinics", [
            ("0x1:0xa", "Smile Care Dental", "9863011223", "None", 4.6, 182),
            ("0x2:0xb", "City Dental", "9863011224", "Real Site", 4.0, 30),
            ("0x3:0xc", "Hilltop Dental", "9863011225", "Social Only", 4.4, 75),
        ]))
        keep, _ = rebuild()
        print(f"run 1: {len(keep)} leads")

        book = Sheet(xlsx)
        truthy("one sheet per category", "Dental Clinics" in book.wb.sheetnames)
        truthy("no-website lead is in section 1",
               book.where["Smile Care Dental"][1] < book.headers["Dental Clinics"][1])
        truthy("has-a-website lead is in section 2",
               book.where["City Dental"][1] > book.headers["Dental Clinics"][1])
        check("exactly four blank rows between the sections",
              book.blank_run_before("Dental Clinics",
                                    book.headers["Dental Clinics"][1] - 1),
              L.GAP_ROWS)

        # --- you work the list ---------------------------------------------
        by_hand = {
            "Smile Care Dental": {
                "STATUS": "Quote Sent",
                "Notes": "Dr M wants a booking form",
                "Quoted": 22000,
                "Try": 3,
                "Last Contact": dt.date(2026, 7, 28),
                "Outcome": "Wants demo first",
                "Owner Name": "Dr Marbaniang",
                "Next Follow-up": dt.date(2026, 8, 20),  # typed over the suggestion
            },
            "City Dental": {"STATUS": "Do Not Call"},
            "Hilltop Dental": {"STATUS": "Call Back"},  # leaves the H formula alone
        }
        for business, values in by_hand.items():
            sheet, r = book.where[business]
            ws = book.wb[sheet]
            for header, value in values.items():
                ws.cell(r, book.cols[business][header]).value = value
        book.wb[L.SHEET_LISTS].cell(len(L.STATUSES) + 2, 1).value = "Sent Invoice"
        book.wb.save(xlsx)
        print("edited the sheet by hand")

        # --- second run: new category, and Google now reports more ----------
        store.upsert_many(fake("Salons & Spas", [
            ("0x4:0xd", "Glow Salon", "8765433221", "Social Only", 4.3, 96),
            ("0x5:0xe", "Glow Salon & Spa", "8765433221", "Social Only", 4.3, 40),
            ("0x6:0xf", "Serene Spa", "", "None", 4.7, 150),
            # One shop, an old listing and a new one, a different number on
            # each - so only the name gives it away.
            ("0x7:0x10", "Aveda Unisex Salon", "8765433230", "None", 4.5, 210),
            ("0x8:0x11", "Aveda", "8765433231", "None", 4.5, 60),
        ]))
        # Google widens a thin search into the next city; this one is 100km
        # away and has no business on a Shillong call sheet.
        store.upsert_many([dict(
            place_id="0x9:0x12", city=CITY, category="Salons & Spas",
            name="Far Away Salon", phone="9863011299", website="",
            web_status="None", web_issues="", rating=4.2, reviews=88,
            area="Guwahati", address="GS Road, Ulubari, Guwahati, Assam 781007",
            hours="", call_window="", maps_link="https://maps.google.com/?cid=0x9",
            chain="No", closed=0)])
        store.upsert_many([dict(
            place_id="0x1:0xa", city=CITY, category="Dental Clinics",
            name="Smile Care Dental Clinic", phone="9863011223",
            website="http://smilecare.in", web_status="Dead Site",
            web_issues="Site did not load", rating=4.7, reviews=205,
            area="Police Bazar", address=f"Police Bazar, {CITY}", hours="",
            call_window="", maps_link="https://maps.google.com/?cid=0x1:0xa",
            chain="No", closed=0)])
        keep, skipped = rebuild()
        print(f"run 2: {len(keep)} leads, {len(skipped)} skipped\n")

        # --- verify ---------------------------------------------------------
        book = Sheet(xlsx)
        wb, rows = book.wb, book.rows

        print("your columns survived:")
        smile = rows.get("Smile Care Dental Clinic")
        if not smile:
            failures.append("the edited row disappeared entirely")
        else:
            check("status", smile["STATUS"], "Quote Sent")
            check("notes", smile["Notes"], "Dr M wants a booking form")
            check("quoted", smile["Quoted"], 22000)
            check("attempts", smile["Try"], 3)
            check("outcome", smile["Outcome"], "Wants demo first")
            check("owner", smile["Owner Name"], "Dr Marbaniang")
            check("typed follow-up date", smile["Next Follow-up"], dt.datetime(2026, 8, 20))

            print("\nscraped columns refreshed:")
            check("name", smile["Business Name"], "Smile Care Dental Clinic")
            check("reviews", smile["Reviews"], 205)
            check("web status", smile["Web Status"], "Dead Site")

        print("\nrules held:")
        hill = rows.get("Hilltop Dental")
        truthy("untouched follow-up is still a live formula",
               bool(hill) and str(hill["Next Follow-up"]).startswith("="))
        truthy("do-not-call left the call list", "City Dental" not in rows)

        skip_ws = wb[L.SHEET_SKIP]
        skips = {skip_ws.cell(r, 2).value: skip_ws.cell(r, 1).value
                 for r in range(5, skip_ws.max_row + 1)}
        truthy("do-not-call kept on SKIPPED", "City Dental" in skips)
        truthy("duplicate number caught",
               any("Same number" in (v or "") for v in skips.values()))
        truthy("same business under two names caught",
               any("Same business" in (v or "") for v in skips.values()))
        truthy("only one Aveda on the call list",
               sum(1 for n in rows if (n or "").startswith("Aveda")) == 1)
        truthy("the better-reviewed Aveda listing is the one kept",
               "Aveda Unisex Salon" in rows)
        truthy("out-of-city lead left the call list", "Far Away Salon" not in rows)
        truthy("out-of-city lead kept on SKIPPED with the reason",
               "Guwahati" in (skips.get("Far Away Salon") or ""))
        truthy("no lead's Area is another city",
               not any((r.get("Area") or "") == "Guwahati" for r in rows.values()))
        truthy("no-phone lead skipped",
               any("No phone" in (v or "") for v in skips.values()))
        truthy("do-not-call written to the permanent CSV",
               "City Dental" in open(os.path.join(work, "donotcall.csv"),
                                     encoding="utf-8").read())

        statuses, _ = read_custom_lists(xlsx)
        truthy("custom status kept", "Sent Invoice" in statuses)
        truthy("built-in statuses kept", all(s in statuses for s in L.STATUSES))
        truthy("backup written", bool(os.listdir(os.path.join(work, "backups"))))
        truthy("new leads default to New",
               rows.get("Glow Salon", {}).get("STATUS") == "New")

        print("\nthe workbook's shape:")
        truthy("a sheet per category", {"Dental Clinics", "Salons & Spas"}
               <= set(wb.sheetnames))
        truthy("dashboard is the first tab", wb.sheetnames[0] == L.SHEET_DASH)
        for sheet in ("Dental Clinics", "Salons & Spas"):
            check(f"{sheet}: two sections", len(book.headers[sheet]), 2)
            check(f"{sheet}: four blank rows between them",
                  book.blank_run_before(sheet, book.headers[sheet][1] - 1), L.GAP_ROWS)
        # Smile Care put a website up between the two runs, so it has to have
        # moved across the gap - carrying every note with it.
        truthy("a lead that gained a website moved to section 2",
               book.where["Smile Care Dental Clinic"][1]
               > book.headers["Dental Clinics"][1])
        truthy("...and kept its notes there",
               rows["Smile Care Dental Clinic"]["Notes"] == "Dr M wants a booking form")
        truthy("salon leads went to their own sheet",
               book.where["Glow Salon"][0] == "Salons & Spas")
    finally:
        store.close()
        shutil.rmtree(work, ignore_errors=True)

    print()
    if failures:
        print("FAILED:\n  - " + "\n  - ".join(failures))
        return 1
    print("all good - your notes are safe across re-runs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
