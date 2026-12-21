"""match: an inventory against a metadata spreadsheet, both ways round.

Writes orphans.csv: files on disk that no metadata row accounts for ("no metadata"), rows
whose files aren't there ("no file"), names used by more than one file ("same name twice"),
rows whose file count doesn't agree with the sheet's ("file count"), multi-page objects whose
page numbers have gaps, repeats or no leading zero ("numbering"), and multi-page objects kept
in a folder of their own that isn't named for them ("object folder").

Give it the sheet's file column (--column), or a column map (--map) that says which column
names the files, which gives the number of files, and how objects are named; see
objects.py for the ways a row can name its files.
"""

import json
from pathlib import PurePosixPath

import yaml

from sipright import csvio
from sipright.objects import DEFAULT_SEQUENCE, Index, sequence_problems, split_names

FIELDS = ["status", "name", "path", "row", "detail", "evidence"]


def settings(map_path=None, column=None) -> dict:
    """The parts of a column map that matching needs, or just a column."""
    cfg = {}
    if map_path:
        with open(map_path, encoding="utf-8") as fh:
            cfg = yaml.safe_load(fh) or {}
    if column:
        cfg["files"] = column
    if not cfg.get("files"):
        raise SystemExit("say which column names the files: --column, or `files:` in the map")
    return cfg


def _count(value: str):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def identity(row: dict, files_col, oid_col, local_col) -> str:
    """The identifier packaging gives a row's object (package.objects, package.run): its
    object_id, the file's name when that column names the files, or else its local_id; ""
    if it has none."""
    names = split_names(row.get(files_col))
    oid = (row.get(oid_col) or "").strip() if oid_col else ""
    if oid_col == files_col:
        oid = PurePosixPath(names[0]).stem if len(names) == 1 and "." in names[0] else oid
    local = (row.get(local_col) or "").strip() if local_col else ""
    return oid or local


def evidence(obj: dict, finding: str, files: list[dict]) -> str:
    """What a finding is about, for binding a decision to it: the object (its identifier, as
    packaging gives it, and the names its row gives; not the row's number, since rows move),
    the finding, and the files concerned, each with the checksum the inventory recorded (""
    if it couldn't read the file)."""
    members = sorted({(f["path"], f.get("sha256") or "") for f in files})
    return json.dumps({"object": obj, "finding": finding,
                       "members": [list(m) for m in members]},
                      sort_keys=True, ensure_ascii=False, separators=(",", ":"))  # fmt: skip


def run(
    inventory,
    metadata,
    column=None,
    out="orphans.csv",
    ignore_extension=False,
    kinds=None,
    map_path=None,
    log=print,
):
    cfg = settings(map_path, column)
    files = [r for r in csvio.read(inventory) if not kinds or r.get("kind") in kinds]
    sheet = csvio.read_sheet(
        metadata, expect=cfg["files"], header_row=cfg.get("header_row"), sheet=cfg.get("sheet")
    )
    files_col = sheet.require(cfg["files"])
    count_col = sheet.require(cfg["count"]) if cfg.get("count") else None
    oid_col, local_col = sheet.column(cfg.get("object_id")), sheet.column(cfg.get("local_id"))
    seq_cfg = cfg.get("sequence") or {}
    leading_zero = bool(seq_cfg.get("leading_zero"))

    def key(path: str) -> str:
        p = PurePosixPath(path.replace("\\", "/"))
        return p.stem if ignore_extension else p.name

    index = Index(
        ((key(r["path"]), r) for r in files),
        sequence=seq_cfg.get("pattern", DEFAULT_SEQUENCE),
        companions=cfg.get("companions"),
    )
    in_folder: dict[str, int] = {}
    for r in files:
        in_folder[str(PurePosixPath(r["path"]).parent)] = (
            in_folder.get(str(PurePosixPath(r["path"]).parent), 0) + 1
        )
    claimed: dict[str, int] = {}  # inventory path -> first sheet row naming it
    rows, names = [], 0
    for line, row in zip(sheet.lines, sheet.rows, strict=True):
        found_here = []
        obj = {"id": identity(row, files_col, oid_col, local_col),
               "names": row.get(files_col) or ""}  # fmt: skip
        for name in split_names(row.get(files_col)):
            names += 1
            hit = index.resolve(key(name) if ignore_extension else name)
            if not hit.files:
                rows.append(
                    {
                        "status": "no file",
                        "name": name,
                        "row": line,
                        "detail": f"named in row {line} of the metadata, not found on disk",
                        "evidence": evidence({**obj, "name": name}, "not found on disk", []),
                    }
                )
                continue
            if not hit.complex and len(hit.files) > 1 and not ignore_extension:
                rows += [
                    {
                        "status": "same name twice",
                        "name": PurePosixPath(r["path"]).name,
                        "path": r["path"],
                        "row": line,
                        "detail": f"{len(hit.files)} files share this name",
                        "evidence": evidence(
                            {**obj, "name": name}, f"{len(hit.files)} files share this name", [r]
                        ),
                    }
                    for r in hit.files
                ]
            if hit.complex:
                folders = {str(PurePosixPath(r["path"]).parent) for r in hit.files}
                (folder,) = folders if len(folders) == 1 else ("",)
                fname = PurePosixPath(folder).name
                if (
                    fname
                    and fname.lower() != name.lower()
                    and in_folder.get(folder, 0) == len(hit.files)
                ):  # a folder of this object's files alone, under another name
                    rows.append(
                        {
                            "status": "object folder",
                            "name": name,
                            "path": folder,
                            "row": line,
                            "detail": f"the object's folder is called {fname}, not {name}",
                            "evidence": evidence(
                                {**obj, "name": name}, f"folder {fname}", hit.files
                            ),
                        }
                    )
                for problem in sequence_problems(hit.sequences, leading_zero):
                    rows.append(
                        {"status": "numbering", "name": name, "row": line, "detail": problem,
                         "evidence": evidence({**obj, "name": name}, problem, hit.files)}
                    )  # fmt: skip
            found_here += hit.files
            for r in hit.files + hit.companions:
                claimed.setdefault(r["path"], line)
        if count_col:
            want = _count(row.get(count_col))
            if want is None:
                rows.append(
                    {
                        "status": "file count",
                        "name": row.get(files_col),
                        "row": line,
                        "detail": f"{count_col.strip()} is {row.get(count_col)!r}, not a number",
                        "evidence": evidence(obj, f"count {row.get(count_col)!r}", found_here),
                    }
                )
            elif found_here and want != len(found_here):
                rows.append(
                    {
                        "status": "file count",
                        "name": row.get(files_col),
                        "row": line,
                        "detail": f"the sheet says {want}, found {len(found_here)}",
                        "evidence": evidence(obj, f"count {want}", found_here),
                    }
                )
    orphans = [r for r in files if r["path"] not in claimed]
    rows = [
        {
            "status": "no metadata",
            "name": PurePosixPath(r["path"]).name,
            "path": r["path"],
            "detail": "on disk, but no metadata row names it",
            "evidence": evidence({}, "no metadata", [r]),
        }
        for r in sorted(orphans, key=lambda r: r["path"])
    ] + rows
    csvio.write(out, rows, FIELDS)
    statuses = (
        "no metadata",
        "no file",
        "same name twice",
        "file count",
        "numbering",
        "object folder",
    )
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in statuses}

    def n(count: int, one: str, many: str) -> str:
        return f"{count:,} {one if count == 1 else many}"

    log(
        f"{n(len(files), 'file', 'files')}, {n(len(sheet.rows), 'row', 'rows')} of metadata "
        f"naming {n(names, 'object or file', 'objects or files')}: "
        f"{n(counts['no metadata'], 'file', 'files')} without metadata, "
        f"{n(counts['no file'], 'name', 'names')} without a file, "
        f"{n(counts['same name twice'], 'file', 'files')} sharing a name, "
        f"{n(counts['file count'], 'row', 'rows')} with the wrong file count, "
        f"{n(counts['numbering'], 'numbering problem', 'numbering problems')}, "
        f"{n(counts['object folder'], 'misnamed object folder', 'misnamed object folders')}"
    )
    return counts
