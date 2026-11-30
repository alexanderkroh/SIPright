"""Reading and writing the CSVs every step passes along. UTF-8 with a header row, so they open
in a spreadsheet and come back after someone has edited them."""

import csv
from collections.abc import Iterable
from pathlib import Path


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
