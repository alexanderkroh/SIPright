"""match: an inventory against a metadata spreadsheet, both ways round.

Writes orphans.csv with two kinds of row: files on disk that no metadata row names ("no
metadata"), and metadata rows naming a file that isn't there ("no file"). Files are matched
by name, ignoring folders and, with --ignore-extension, extensions (a sheet that lists
"MEAP123_0001" for both MEAP123_0001.tif and its .jpg).
"""

from pathlib import PurePosixPath

from backlog_kit import csvio

FIELDS = ["status", "name", "path", "row", "detail"]


def _key(name: str, ignore_ext: bool) -> str:
    p = PurePosixPath(name.strip().replace("\\", "/"))
    return (p.stem if ignore_ext else p.name).lower()


def run(inventory, metadata, column, out, ignore_extension=False, kinds=None, log=print):
    files = [r for r in csvio.read(inventory) if not kinds or r.get("kind") in kinds]
    sheet = csvio.read(metadata)
    if sheet and column not in sheet[0]:
        raise SystemExit(f"the metadata has no column {column!r}; it has: {', '.join(sheet[0])}")
    named: dict[str, int] = {}
    for i, row in enumerate(sheet, start=2):  # row 1 is the header
        for name in (row.get(column) or "").split("|"):  # several files: name|name
            if name.strip():
                named.setdefault(_key(name, ignore_extension), i)
    on_disk: dict[str, list[str]] = {}
    for r in files:
        on_disk.setdefault(_key(r["path"], ignore_extension), []).append(r["path"])
    rows = []
    for key, paths in sorted(on_disk.items()):
        if key not in named:
            rows += [
                {
                    "status": "no metadata",
                    "name": PurePosixPath(p).name,
                    "path": p,
                    "detail": "on disk, but no metadata row names it",
                }
                for p in paths
            ]
        elif len(paths) > 1 and not ignore_extension:
            rows += [
                {
                    "status": "same name twice",
                    "name": PurePosixPath(p).name,
                    "path": p,
                    "row": named[key],
                    "detail": f"{len(paths)} files share this name",
                }
                for p in paths
            ]
    for key, line in sorted(named.items(), key=lambda kv: kv[1]):
        if key not in on_disk:
            rows.append(
                {
                    "status": "no file",
                    "name": key,
                    "row": line,
                    "detail": f"named in row {line} of the metadata, not found on disk",
                }
            )
    csvio.write(out, rows, FIELDS)
    counts = {
        s: sum(1 for r in rows if r["status"] == s)
        for s in ("no metadata", "no file", "same name twice")
    }

    def n(count: int, one: str, many: str) -> str:
        return f"{count:,} {one if count == 1 else many}"

    log(
        f"{n(len(files), 'file', 'files')}, {n(len(named), 'name', 'names')} in the metadata: "
        f"{n(counts['no metadata'], 'file', 'files')} without metadata, "
        f"{n(counts['no file'], 'row', 'rows')} without a file, "
        f"{n(counts['same name twice'], 'name', 'names')} used twice"
    )
    return counts
