"""dupes: files with the same contents (the same SHA-256), grouped, with a suggestion of
which copy to keep.

Writes duplicates.csv: one row per copy, a group number, and a `suggested` column (keep or
remove). The suggestion keeps the copy that looks most like the original: not in a folder or
file named like a backup or copy, then the shortest path, then the oldest. It's only a
suggestion: put your decision in the `action` column (keep or remove), then give the file
to `apply`.
"""

import re
from collections import defaultdict

from backlog_kit import csvio

FIELDS = ["group", "sha256", "size", "path", "modified", "suggested", "action"]
COPYISH = re.compile(
    r"(^|[\s/_-])(copy|copy of|backup|bak|old|duplicate|dup)([\s/_.()-]|\d|$)"
    r"|\(\d+\)",
    re.IGNORECASE,
)


def _rank(row: dict):
    path = row["path"]
    return (bool(COPYISH.search(path)), path.count("/"), len(path), row.get("modified", ""))


def run(inventory, out, log=print) -> int:
    groups = defaultdict(list)
    for row in csvio.read(inventory):
        if row.get("sha256") and int(row.get("size") or 0) > 0:
            groups[row["sha256"]].append(row)
    rows, wasted = [], 0
    for n, (sha, copies) in enumerate(
        sorted(
            ((s, c) for s, c in groups.items() if len(c) > 1),
            key=lambda sc: -int(sc[1][0]["size"]) * len(sc[1]),
        ),
        1,
    ):
        ranked = sorted(copies, key=_rank)
        wasted += int(ranked[0]["size"]) * (len(ranked) - 1)
        for i, row in enumerate(ranked):
            rows.append(
                {
                    **row,
                    "group": n,
                    "sha256": sha,
                    "suggested": "keep" if i == 0 else "remove",
                    "action": "",
                }
            )
    csvio.write(out, rows, FIELDS)
    groups_n = len({r["group"] for r in rows})
    log(
        f"{groups_n:,} group{'s' if groups_n != 1 else ''} of identical files "
        f"({len(rows):,} copies); removing the extras would free {wasted / 1e9:,.2f} GB"
    )
    return groups_n
