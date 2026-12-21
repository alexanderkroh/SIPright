"""check: an inventory against a spec, every problem on its own row.

Reads inventory.csv and a spec (YAML; see profiles/meap/spec.yaml) and writes issues.csv:
which file, which rule, what was expected, what was found, and how serious. Nothing is
changed. Open issues.csv in a spreadsheet, sort by rule, and the patterns show: one camera
set to 300 dpi, one batch saved as JPEG.
"""

import fnmatch
import json
import re
from collections import Counter
from pathlib import PurePosixPath

import yaml

from sipright import csvio, materials

FIELDS = ["path", "kind", "material", "rule", "expected", "found", "severity", "why",
          "requirement", "sha256"]  # fmt: skip
SHOWN = ("expected", "why", "severity", "resolution", "ask")  # words, not the requirement


def requirement(**parts) -> str:
    """The requirement a file was checked against, as it took effect: the constraint's own
    values (a rule's ``expected`` is only how it's described), canonical JSON, so a decision
    about a finding can tell when the requirement behind it has changed."""
    return json.dumps(parts, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _required(kind_name: str, kind: dict, rule: dict) -> str:
    return requirement(kind=kind_name, match=kind.get("match") or {},
                       rule={k: v for k, v in rule.items() if k not in SHOWN})  # fmt: skip


def load(spec_path) -> dict:
    with open(spec_path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _value(row: dict, field: str):
    if field == "extension":
        return PurePosixPath(row["path"]).suffix.lower().lstrip(".")
    if field == "size_mb":
        return round(int(row.get("size") or 0) / 1_000_000, 1)
    if field == "bit_rate_mbps":
        rate = _number(row.get("bit_rate"))
        return round(rate / 1_000_000, 2) if rate else ""
    return row.get(field, "")


def _number(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _check(rule: dict, row: dict) -> tuple[str, str] | None:
    """(expected, found) if the row breaks the rule, else None. A rule's own ``expected``
    (plain words, such as "uncompressed 10-bit video") is reported in place of the values."""
    broken = _broken(rule, row)
    if broken and rule.get("expected"):
        return str(rule["expected"]), broken[1]
    return broken


def _broken(rule: dict, row: dict) -> tuple[str, str] | None:
    if "when_extension" in rule and _value(row, "extension") not in rule["when_extension"]:
        return None
    found = _value(row, rule["field"])
    text = str(found).strip()
    if rule.get("if_present") and not text:  # e.g. a film with no sound has no audio codec
        return None
    if "in" in rule:
        allowed = [str(x).lower() for x in rule["in"]]
        if text.lower() not in allowed:
            return " or ".join(str(x) for x in rule["in"]), text or "(none)"
    if "contains" in rule:  # one piece of text, or a list: any of them will do
        want = rule["contains"] if isinstance(rule["contains"], list) else [rule["contains"]]
        if not any(str(w).lower() in text.lower() for w in want):
            return f"contains {' or '.join(str(w) for w in want)}", text or "(none)"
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


def _name_rules(spec: dict) -> dict:
    """The spec's naming rules. ``filenames: {pattern: ...}`` (one pattern for every part of a
    path) still works; ``filenames: {files: ..., folders: ...}`` sets them apart, since
    a repository's rules for file names can be stricter than for folders."""
    names = spec.get("filenames") or {}
    rules = {}
    for part in ("files", "folders"):
        rule = names.get(part) or (names if names.get("pattern") else None)
        if rule and rule.get("pattern"):
            rules[part] = {**rule, "rx": re.compile(rule["pattern"])}
    return rules


def _issue(row, rule, expected, found, severity, why, kind=None, required=None):
    return {
        "path": row["path"],
        "kind": kind or row.get("kind"),
        "material": row.get("material", ""),
        "rule": rule,
        "expected": expected,
        "found": found,
        "severity": severity,
        "why": why,
        "requirement": requirement(rule=rule, **(required or {})),
    }


def _names(row: dict, spec: dict, rules: dict):
    names = spec.get("filenames") or {}
    p = PurePosixPath(row["path"])
    folders = p.parts[:-1]
    if "folders" in rules:
        r = rules["folders"]
        bad = next((f for f in folders if not r["rx"].match(f)), None)
        if bad:
            yield _issue(
                row,
                "folder name",
                r.get("expected") or f"a name matching {r['pattern']}",
                bad,
                r.get("severity", "warning"),
                r.get("why", "Folder names without spaces, accents or symbols"),
                required={"pattern": r["pattern"]},
            )
    if "files" in rules:
        r = rules["files"]
        if not r["rx"].match(p.name):
            yield _issue(
                row,
                "file name",
                r.get("expected") or f"a name matching {r['pattern']}",
                p.name,
                r.get("severity", "warning"),
                r.get("why", "Names without spaces, accents or symbols"),
                required={"pattern": r["pattern"]},
            )
    depth = names.get("max_depth")
    if depth is not None and len(folders) > depth:
        yield _issue(
            row,
            "folder depth",
            f"at most {depth} folder{'s' if depth != 1 else ''} deep",
            "/".join(folders),
            names.get("depth_severity", "error"),
            "Folders inside folders slow ingest down",
            required={"max_depth": depth},
        )


def issues(rows: list[dict], spec: dict):
    clutter = spec.get("system_files", [])
    rules = _name_rules(spec)
    for row in rows:
        path = row["path"]
        base = PurePosixPath(path).name
        glob = next((g for g in clutter if fnmatch.fnmatch(base, g)), None)
        if glob is not None:
            yield _issue(
                row,
                "system file",
                "not delivered",
                base,
                "warning",
                "Operating-system clutter",
                required={"pattern": glob},
            )
            continue
        if row.get("error"):
            yield _issue(row, "unreadable", "", row["error"], "error", "")
        yield from _names(row, spec, rules)
        for kind_name, kind in (spec.get("kinds") or {}).items():
            match = kind.get("match") or {}
            if "kind" in match and row.get("kind") != match["kind"]:
                continue
            if "extensions" in match and _value(row, "extension") not in match["extensions"]:
                continue
            if "material" in match and row.get("material") not in materials._names(
                match["material"]
            ):  # rules for one kind of original: a photograph, a map
                continue
            for rule in kind.get("require", []):
                broken = _check(rule, row)
                if broken:
                    yield {
                        "path": path,
                        "kind": kind_name,
                        "material": row.get("material", ""),
                        "rule": rule["field"],
                        "expected": broken[0],
                        "found": broken[1],
                        "severity": rule.get("severity", "error"),
                        "why": rule.get("why", ""),
                        "requirement": _required(kind_name, kind, rule),
                    }
    yield from _pairs(rows, spec)
    yield from _object_folders(rows, spec)


def _object_folders(rows: list[dict], spec: dict):
    """A folder named after a multi-page object should hold only that object's numbered files.
    (Whether each object's folder has its name needs the metadata, to know which names are
    objects: `match` checks that.)"""
    rule = (spec.get("filenames") or {}).get("object_folders")
    if not rule:
        return
    seq = re.compile(rule.get("sequence", r"_(\d+)$"))
    by_folder: dict[str, list[tuple[dict, str]]] = {}
    for row in rows:
        p = PurePosixPath(row["path"])
        m = seq.search(p.stem)
        if p.parent.name and m and m.start() > 0:
            by_folder.setdefault(str(p.parent), []).append((row, p.stem[: m.start()].lower()))
    for folder, members in sorted(by_folder.items()):
        name = PurePosixPath(folder).name.lower()
        if name not in {obj for _, obj in members}:
            continue
        for r, obj in members:
            if obj != name:
                yield _issue(
                    r,
                    "object folder",
                    f"only {name}_* files",
                    obj,
                    rule.get("severity", "error"),
                    "An object's folder holds only that object's files",
                    required={"sequence": seq.pattern},
                )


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
                            "requirement": requirement(
                                rule=f"{missing} copy", kind=kind_name,
                                preservation=sorted(pres), access=sorted(acc)),
                        }  # fmt: skip


def run(inventory, spec_path, out, log=print, metadata=None, map_path=None) -> Counter:
    """Write issues.csv. When the spec's rules depend on the material (a photograph, a map),
    each file's is worked out first, from the metadata sheet and column map if given, and
    written to materials.csv beside it."""
    rows = csvio.read(inventory)
    spec = load(spec_path)
    found = []
    if spec.get("materials"):
        cfg = {}
        if map_path:
            with open(map_path, encoding="utf-8") as fh:
                cfg = yaml.safe_load(fh) or {}
        assigned, found = materials.assign(rows, spec, metadata if cfg.get("files") else None, cfg)
        for r in rows:
            if r["path"] in assigned:
                r["material"] = assigned[r["path"]]["material"]
        materials.write(PurePosixPath(str(out)).parent / "materials.csv", assigned)
        for s in materials.summary(assigned):
            how = {"sheet": "from the metadata sheet", "name": "from their names or folders",
                   "assumed": "assumed: nothing said"}[s["source"]]  # fmt: skip
            log(f"  {s['files']:>6,}  {s['label']}, {how}")
    found += list(issues(rows, spec))
    digest = {r["path"]: r.get("sha256", "") for r in rows}
    for i in found:  # anything else (a material warning): its rule and what it expected
        i.setdefault("requirement", requirement(rule=i["rule"], expected=i.get("expected", "")))
        i["sha256"] = digest.get(i["path"], "")  # the contents checked, to tell a stale report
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
