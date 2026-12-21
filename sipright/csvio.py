"""Reading and writing the CSVs every step passes along. UTF-8 with a header row, so they open
in a spreadsheet and come back after someone has edited them.

Metadata sheets are read more forgivingly (``read_sheet``): a CSV or an Excel workbook, with
the header on whichever row it's on (templates often put section labels above it), and
columns found whatever their case or spacing, or a "*" marking them required.
"""

import csv
import datetime
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

# A cell can be longer than csv's default limit (131,072 characters): a decision about a whole
# issue records every file it covers, with its checksum, in one row, so that the row is
# written, and kept or lost, whole. Spreadsheets cut a cell at 32,767 characters, so a
# decisions.csv that large shouldn't be edited in one.
FIELD_LIMIT = min(sys.maxsize, 2**31 - 1)
csv.field_size_limit(FIELD_LIMIT)


def read(path: Path) -> list[dict[str, str]]:
    with Path(path).open(newline="", encoding="utf-8-sig") as fh:  # -sig: Excel's BOM
        return list(csv.DictReader(fh))


def write(path: Path, rows: Iterable[dict], fields: list[str]) -> int:
    """Write rows with these columns (others are left out). Returns how many."""
    n = 0
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for row in rows:
            w.writerow({k: "" if row.get(k) is None else row.get(k) for k in fields})
            n += 1
    return n


def norm(header) -> str:
    """A column name as compared: "* Number of files " and "number of files" are the same."""
    return re.sub(r"\s+", " ", str(header or "").replace("*", " ")).strip().casefold()


@dataclass
class Sheet:
    headers: list[str]
    rows: list[dict[str, str]]  # keyed by the headers as written
    lines: list[int]  # the spreadsheet row number of each row, for messages
    header_line: int

    def column(self, name: str | None) -> str | None:
        """The header as written for a column name, or None if the sheet hasn't it."""
        if not name:
            return None
        want = norm(name)
        return next((h for h in self.headers if norm(h) == want), None)

    def require(self, name: str) -> str:
        found = self.column(name)
        if not found:
            have = ", ".join(h for h in self.headers if h)
            raise SystemExit(f"the metadata has no column {name!r}; it has: {have}")
        return found

    def matching(self, pattern: str) -> list[str]:
        """Headers matching a pattern like "Name.*" (compared as norm() does)."""
        pieces = [re.escape(norm(piece)) for piece in pattern.split("*")]
        rx = re.compile("^" + ".*".join(pieces) + "$")
        return [h for h in self.headers if h and rx.match(norm(h))]


def _raw_rows(path: Path, sheet_name: str | None) -> list[list[str]]:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except ImportError:
            raise SystemExit(
                "reading Excel needs openpyxl (pip install 'sipright[excel]'), "
                "or save the sheet as CSV"
            ) from None
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        if sheet_name and sheet_name not in wb.sheetnames:
            raise SystemExit(f"{path.name} has no sheet {sheet_name!r}: {', '.join(wb.sheetnames)}")
        ws = wb[sheet_name] if sheet_name else wb.worksheets[0]

        def cell(v) -> str:
            if v is None:
                return ""
            if isinstance(v, float) and v.is_integer():
                return str(int(v))
            if isinstance(v, datetime.datetime):  # a date typed into Excel: 1964-07-04
                return v.date().isoformat() if v.time() == datetime.time() else v.isoformat()
            if isinstance(v, datetime.date):
                return v.isoformat()
            return str(v)

        rows = [[cell(v) for v in row] for row in ws.iter_rows(values_only=True)]
        wb.close()
        return rows
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.reader(fh))


def read_sheet(
    path, expect: str | None = None, header_row: int | None = None, sheet: str | None = None
) -> Sheet:
    """A metadata sheet. The header is row ``header_row`` if given; otherwise the first of the
    first 20 rows with a column called ``expect``; otherwise row 1. Rows with nothing in them
    (or only "-" placeholders) are left out."""
    raw = _raw_rows(Path(path), sheet)
    if header_row:
        at = header_row - 1
    elif expect:
        want = norm(expect)
        at = next((i for i, r in enumerate(raw[:20]) if any(norm(c) == want for c in r)), 0)
    else:
        at = 0
    headers = [str(h).strip() for h in raw[at]] if raw else []
    rows, lines = [], []
    for i, r in enumerate(raw[at + 1 :], start=at + 2):
        if not any(str(c).strip() not in ("", "-") for c in r):
            continue
        rows.append({h: (r[j].strip() if j < len(r) else "") for j, h in enumerate(headers) if h})
        lines.append(i)
    return Sheet(headers, rows, lines, at + 1)
