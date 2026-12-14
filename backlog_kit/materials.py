"""materials: what each file is a picture of, so the right rules apply to it.

Some policies set different rules for different originals: FADGI asks 300 ppi for a book
page and 400 for a photographic print. Nothing in an image file says what was scanned, so
each file's material is worked out, in this order, and the reason is kept beside it:

1. the metadata sheet: a column the column map names (`material: Resource Type`, or a list
   of columns, the first that says), its values looked up in the spec's `materials: sheet:`
   table. "still image" -> photographs, "cartographic" -> maps.
2. the file's path: the spec's `materials: names:` patterns, the first that fits.
   "*_ph_*" -> photographs, "negatives/*" -> negatives.
3. the spec's `materials: default:`, reported as assumed, so it can be put right.

Nothing is decided from the pixels: a black-and-white photograph scanned in greyscale looks
like a document page, and judging it as one would pass files that should fail.

A spec without `materials:` has none of this, and its rules apply to every file as before.
"""

import fnmatch
from collections import Counter
from pathlib import PurePosixPath

from backlog_kit import csvio
from backlog_kit.objects import DEFAULT_SEQUENCE, Index, split_names

FIELDS = ["path", "material", "label", "source", "detail"]


def _names(value) -> list[str]:
    if not value:
        return []
    return [value] if isinstance(value, str) else list(value)


def label(spec: dict, material: str) -> str:
    return ((spec.get("materials") or {}).get("labels") or {}).get(material, material)


def _from_sheet(rows, spec, sheet_path, cfg) -> tuple[dict, list]:
    """path -> (material, detail) from the metadata sheet; and the values it didn't know."""
    table = {str(k).strip().casefold(): v for k, v in
             ((spec.get("materials") or {}).get("sheet") or {}).items()}  # fmt: skip
    columns = _names(cfg.get("material"))
    if not (table and columns and sheet_path):
        return {}, []
    sheet = csvio.read_sheet(sheet_path, expect=cfg["files"], header_row=cfg.get("header_row"),
                             sheet=cfg.get("sheet"))  # fmt: skip
    files_col = sheet.require(cfg["files"])
    cols = [(c, sheet.column(c)) for c in columns]
    seq = cfg.get("sequence") or {}
    index = Index(((PurePosixPath(r["path"]).name, r) for r in rows),
                  sequence=seq.get("pattern", DEFAULT_SEQUENCE),
                  companions=cfg.get("companions"))  # fmt: skip
    found, unknown = {}, []
    for line, row in zip(sheet.lines, sheet.rows, strict=True):
        material = detail = None
        said = []
        for name, col in cols:
            if not col:
                continue
            values = [v.strip() for v in str(row.get(col) or "").split("|") if v.strip()]
            said += [(name, v) for v in values]
            known = [v for v in values if v.casefold() in table]
            hits = [table[v.casefold()] for v in known]
            if hits:
                material, detail = hits[0], f"{name}: {known[0]}"
                if len(set(hits)) > 1:
                    others = ", ".join(sorted(set(hits) - {hits[0]}))
                    detail += f" (also {others}; the first is used)"
                break
        targets = []
        for n in split_names(row.get(files_col)):
            hit = index.resolve(n)
            targets += hit.files + hit.companions
        if material:
            for r in targets:
                found.setdefault(r["path"], (material, f"row {line}, {detail}"))
        elif said:
            unknown.append((line, said, [r["path"] for r in targets]))
    return found, unknown


def assign(rows: list[dict], spec: dict, sheet_path=None, cfg=None) -> tuple[dict, list]:
    """Each row's material: path -> {material, label, source, detail}; and warnings (issue
    rows) for sheet values the spec doesn't know. Only kinds the spec's materials apply to
    (`materials: kinds:`, images unless it says) are given one."""
    m = spec.get("materials") or {}
    if not m:
        return {}, []
    kinds = set(_names(m.get("kinds")) or ["image"])
    mine = [r for r in rows if r.get("kind") in kinds]
    sheet, unknown = _from_sheet(mine, spec, sheet_path, cfg or {})
    patterns = m.get("names") or []
    default = m.get("default")
    out = {}
    for r in mine:
        p = r["path"]
        if p in sheet:
            mat, detail = sheet[p]
            out[p] = {"material": mat, "source": "sheet", "detail": detail}
            continue
        rule = next((n for n in patterns
                     if fnmatch.fnmatch(p.lower(), str(n["path"]).lower())), None)  # fmt: skip
        if rule:
            out[p] = {"material": rule["material"], "source": "name",
                      "detail": f"its name or folder fits {rule['path']}"}  # fmt: skip
        elif default:
            out[p] = {
                "material": default,
                "source": "assumed",
                "detail": "nothing in the sheet or the name says; the profile's default",
            }
    for v in out.values():
        v["label"] = label(spec, v["material"])
    warnings = []
    for line, said, paths in unknown:
        values = "; ".join(f"{c}: {v}" for c, v in said)
        for p in paths:
            if p in out:
                warnings.append({
                    "path": p, "kind": "material", "rule": "material",
                    "expected": "a value the profile knows: " + ", ".join(
                        sorted((m.get("sheet") or {}).keys())),
                    "found": values, "severity": "warning", "material": out[p]["material"],
                    "why": f"Row {line} doesn't say which rules apply; checked as "
                           f"{out[p]['label']} ({out[p]['source']})",
                })  # fmt: skip
    return out, warnings


def summary(assigned: dict) -> list[dict]:
    """How many files were judged each way: [{material, label, source, files}]."""
    n = Counter((v["material"], v["label"], v["source"]) for v in assigned.values())
    order = {"sheet": 0, "name": 1, "assumed": 2}
    ranked = sorted(n.items(), key=lambda x: (x[0][1], order[x[0][2]]))
    return [{"material": mat, "label": lab, "source": src, "files": k}
            for (mat, lab, src), k in ranked]  # fmt: skip


def write(path, assigned: dict) -> None:
    csvio.write(path, [{"path": p, **v} for p, v in sorted(assigned.items())], FIELDS)
