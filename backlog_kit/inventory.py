"""inventory: every file under a folder, in one CSV.

For each file: its path (relative to the folder), size, date modified, SHA-256 (and MD5 if
asked), format, and the properties a spec cares about. Hashing a large share takes hours, so
give `--previous` the last inventory: files whose size and date haven't changed keep their
hashes and nothing is read again.
"""

import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path

from backlog_kit import csvio, probe

FIELDS = [
    "path",
    "size",
    "modified",
    "sha256",
    "md5",
    "kind",
    "format_id",
    "format_name",
    "format_version",
    "mime",
    "basis",
    "warning",
    "width",
    "height",
    "dpi",
    "color_mode",
    "icc_profile",
    "bit_depth",
    "compression",
    "images_in_file",
    "duration",
    "bit_rate",
    "video_codec",
    "frame_rate",
    "pixel_format",
    "audio_codec",
    "sample_rate",
    "channels",
    "bwf",
    "error",
]
CHUNK = 8 * 1024 * 1024


def hashes(path: Path, md5: bool) -> dict:
    sha = hashlib.sha256()
    m = hashlib.md5() if md5 else None
    with path.open("rb") as fh:
        while block := fh.read(CHUNK):
            sha.update(block)
            if m:
                m.update(block)
    return {"sha256": sha.hexdigest(), "md5": m.hexdigest() if m else ""}


QUARANTINE = "_removed"  # where apply and fix put what they take out of a batch


def walk(root: Path):
    """Every file under root, in a stable order; links aren't followed. The quarantine folder
    at the top (_removed/) is left out: what's in it has been taken out of the batch."""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        if Path(dirpath) == Path(root) and QUARANTINE in dirnames:
            dirnames.remove(QUARANTINE)
        dirnames.sort()
        for name in sorted(filenames):
            p = Path(dirpath) / name
            if p.is_file() and not p.is_symlink():
                yield p


def run(
    root: Path,
    out: Path,
    previous: Path | None = None,
    md5: bool = False,
    no_hash: bool = False,
    log=print,
) -> int:
    root = Path(root).resolve()
    known = {}
    if previous and Path(previous).is_file():
        known = {r["path"]: r for r in csvio.read(previous)}
    log(f"identifying formats under {root} ...")
    sf = probe.siegfried(root)
    if not sf:
        log("Siegfried (sf) isn't installed: formats are recognised by signature instead")

    def rows():
        n = reused = 0
        for path in walk(root):
            rel = path.relative_to(root).as_posix()
            if out.resolve() == path:
                continue
            st = path.stat()
            modified = datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(
                timespec="seconds"
            )
            row = {"path": rel, "size": st.st_size, "modified": modified}
            old = known.get(rel)
            if (
                old
                and old.get("size") == str(st.st_size)
                and old.get("modified") == modified
                and old.get("sha256")
                and (old.get("md5") or not md5)
            ):
                row.update({"sha256": old["sha256"], "md5": old.get("md5", "")})
                reused += 1
            elif not no_hash:
                try:
                    row.update(hashes(path, md5))
                except OSError as exc:
                    row["error"] = f"couldn't read: {exc}"
            ident = sf.get(str(path)) or probe.sniff(path)
            row.update({k: v for k, v in ident.items() if k != "kind"})
            row["kind"] = probe.sniff(path).get("kind", "other") if sf else ident.get("kind")
            if row["kind"] == "image":
                row.update(probe.image(path))
            elif row["kind"] in ("audio", "video"):
                row.update(probe.av(path))
                if path.suffix.lower() in (".wav", ".bwf"):
                    row["bwf"] = "yes" if probe.bwf(path) else "no"
            n += 1
            if n % 500 == 0:
                log(f"  {n:,} files ...")
            yield row
        log(
            f"{n:,} file{'s' if n != 1 else ''}" + (f", {reused:,} hashes reused" if reused else "")
        )

    return csvio.write(out, rows(), FIELDS)
