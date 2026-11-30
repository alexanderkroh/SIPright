"""check: an inventory against a spec, every problem on its own row.

Reads inventory.csv and a spec (YAML; see specs/meap-example.yaml) and writes issues.csv:
which file, which rule, what was expected, what was found, and how serious. Nothing is
changed. Open issues.csv in a spreadsheet, sort by rule, and the patterns show: one camera
set to 300 dpi, one batch saved as JPEG.
"""

import fnmatch
import re
from collections import Counter
from pathlib import PurePosixPath

import yaml

from backlog_kit import csvio

FIELDS = ["path", "kind", "rule", "expected", "found", "severity", "why"]


def load(spec_path) -> dict:
    with open(spec_path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _value(row: dict, field: str):
    if field == "extension":
        return PurePosixPath(row["path"]).suffix.lower().lstrip(".")
    if field == "size_mb":
        return round(int(row.get("size") or 0) / 1_000_000, 1)
    return row.get(field, "")


def _number(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _check(rule: dict, row: dict) -> tuple[str, str] | None:
    """(expected, found) if the row breaks the rule, else None."""
    if "when_extension" in rule and _value(row, "extension") not in rule["when_extension"]:
        return None
    found = _value(row, rule["field"])
    text = str(found).strip()
    if "in" in rule:
        allowed = [str(x).lower() for x in rule["in"]]
        if text.lower() not in allowed:
            return " or ".join(str(x) for x in rule["in"]), text or "(none)"
    if "contains" in rule and rule["contains"].lower() not in text.lower():
        return f"contains {rule['contains']}", text or "(none)"
    if "min" in rule or "max" in rule:
        n = _number(found)
        lo, hi = rule.get("min"), rule.get("max")
        expected = (
            f"{lo} to {hi}"
            if lo is not None and hi is not None
            else (f"at least {lo}" if lo is not None else f"at most {hi}")
        )
        if n is None or (lo is not None and n < lo) or (hi is not None and n > hi):
            return expected, text or "(none)"
    return None


def issues(rows: list[dict], spec: dict):
    clutter = spec.get("system_files", [])
    names = spec.get("filenames") or {}
    pattern = re.compile(names["pattern"]) if names.get("pattern") else None
    for row in rows:
        path = row["path"]
        base = PurePosixPath(path).name
        if any(fnmatch.fnmatch(base, g) for g in clutter):
            yield {
                "path": path,
                "kind": row.get("kind"),
                "rule": "system file",
                "expected": "not delivered",
                "found": base,
                "severity": "warning",
                "why": "Operating-system clutter",
            }
            continue
        if row.get("error"):
            yield {
                "path": path,
                "kind": row.get("kind"),
                "rule": "unreadable",
                "expected": "",
                "found": row["error"],
                "severity": "error",
                "why": "",
            }
        if pattern:
            for part in PurePosixPath(path).parts:
                if not pattern.match(part):
                    yield {
                        "path": path,
                        "kind": row.get("kind"),
                        "rule": "file name",
                        "expected": names["pattern"],
                        "found": part,
                        "severity": names.get("severity", "warning"),
                        "why": "Names without spaces, accents or symbols",
                    }
                    break
        for kind_name, kind in (spec.get("kinds") or {}).items():
            match = kind.get("match") or {}
            if "kind" in match and row.get("kind") != match["kind"]:
                continue
            if "extensions" in match and _value(row, "extension") not in match["extensions"]:
                continue
            for rule in kind.get("require", []):
                broken = _check(rule, row)
                if broken:
                    yield {
                        "path": path,
                        "kind": kind_name,
                        "rule": rule["field"],
                        "expected": broken[0],
                        "found": broken[1],
                        "severity": rule.get("severity", "error"),
                        "why": rule.get("why", ""),
                    }
    yield from _pairs(rows, spec)


def _pairs(rows: list[dict], spec: dict):
    """Files that need a partner of the same name (a video's access copy) and lack it."""
    for kind_name, kind in (spec.get("kinds") or {}).items():
        pairs = kind.get("pairs")
        if not pairs:
            continue
        pres, acc = set(pairs["preservation"]), set(pairs["access"])
        stems: dict[str, set[str]] = {}
        paths: dict[str, list[str]] = {}
        for row in rows:
            p = PurePosixPath(row["path"])
            ext = p.suffix.lower().lstrip(".")
            if ext in pres or ext in acc:
                key = str(p.with_suffix(""))
                stems.setdefault(key, set()).add("preservation" if ext in pres else "access")
                paths.setdefault(key, []).append(row["path"])
        for key, have in sorted(stems.items()):
            stem = PurePosixPath(key).name
            for missing in ("preservation", "access"):
                article = "an" if missing == "access" else "a"
                if missing not in have:
                    for path in paths[key]:
                        yield {
                            "path": path,
                            "kind": kind_name,
                            "rule": f"{missing} copy",
                            "expected": f"{article} {missing} file named {stem}.*",
                            "found": "none",
                            "severity": pairs.get("severity", "error"),
                            "why": "Preservation and access files go in pairs",
                        }


def run(inventory, spec_path, out, log=print) -> Counter:
    rows = csvio.read(inventory)
    spec = load(spec_path)
    found = list(issues(rows, spec))
    csvio.write(out, found, FIELDS)
    counts = Counter((i["severity"], i["rule"]) for i in found)
    bad = len({i["path"] for i in found if i["severity"] == "error"})
    log(
        f"{len(rows):,} files checked against {spec.get('name', spec_path)}: "
        f"{bad:,} with errors, {len(found):,} issues in all"
    )
    for (severity, rule), n in counts.most_common():
        log(f"  {n:>6,}  {severity:<8} {rule}")
    return counts
