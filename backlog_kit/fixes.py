"""fix: fixes for the problems a check finds: the ones that can be made safely, with approval,
and what to do about the rest. Every change made is recorded as a PREMIS event.

Proposing (``propose``) writes fixes.csv, one row per fix, of three kinds:

- ready: changes that don't alter any file's content, or that can be proven not to have:
  clutter and duplicate copies moved to quarantine; files renamed to the naming rules
  (lowercase, underscores, page numbers padded with zeros), with the metadata sheet's names
  corrected to match; files moved out of another object's folder; FFV1 video rewrapped from
  .mov or .avi into .mkv, which copies the video and sound without re-encoding them.
- needs a tool: a fix that could be made, but the tool for it isn't installed; the row gives
  the command to run, and how to get the tool.
- by hand: problems no tool should "fix": a low-resolution scan enlarged, a JPEG converted to
  TIFF, sound resampled, a colour profile guessed. They'd pass the check and defeat its
  purpose. The row says what to do instead.

Applying (``apply``) carries out the rows marked approved, and only those, carefully:

- each file must still be the one the inventory saw (same SHA-256), or it's left alone;
- nothing is overwritten, and an original that's replaced or removed is moved to the
  quarantine folder (_removed/ in the batch), never deleted;
- each change is checked after it's made: a renamed or moved file has the same size and is
  the same file; a rewrapped file's video and sound packets are identical to the original's
  (FFmpeg's framemd5 of both, compared stream by stream);
- each change is appended to history.csv as a PREMIS event (what, when, the file before and
  after with their checksums, the program and the person who approved it, the outcome and
  how it was checked), which `package` writes into each object's METS;
- renamed files are corrected in a copy of the metadata sheet; the original isn't touched.
"""

import csv
import getpass
import hashlib
import os
import re
import shutil
import subprocess
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

import yaml

from backlog_kit import __version__, check, csvio
from backlog_kit.dupes import _rank
from backlog_kit.inventory import QUARANTINE
from backlog_kit.objects import DEFAULT_SEQUENCE, Index, sequence_problems, split_names

FIELDS = ["id", "fix", "status", "path", "target", "why", "tool", "command", "sha256",
          "approve", "rule"]  # fmt: skip
HISTORY_FIELDS = ["event", "when", "type", "path", "new_path", "sha256", "new_sha256",
                  "program", "approved_by", "outcome", "detail", "basis"]  # fmt: skip
# How an event is known: "verified", made and checked by backlog-kit; "reported", a change a
# person made and described; "observed", a change backlog-kit saw that no one has described.
EVENT_TYPES = "http://id.loc.gov/vocabulary/preservation/eventType"  # PREMIS's event vocabulary
INSTALL = {
    "ffmpeg": "Install FFmpeg: on a Mac, brew install ffmpeg; on Windows, see ffmpeg.org",
}
BY_HAND = {
    "dpi": "Scan it again at the right resolution. Enlarging a scan adds no detail, only size.",
    "bit_depth": "Make it again at the right bit depth; converting adds no information.",
    "sample_rate": "Transfer it again at the right sample rate. Resampling adds no detail.",
    "color_mode": "Scan it again in colour (RGB), if the original calls for it.",
    "icc_profile": "Assign the colour profile the scanner used, in your image software. The "
    "app can't know which it was.",
    "compression": "Save it again uncompressed from the master, or ask how it was compressed: "
    "a lossless TIFF can be uncompressed, a JPEG one can't be recovered.",
    "extension": "Make it again in the right format. Converting a JPEG to TIFF doesn't "
    "recover what the compression lost.",
    "images_in_file": "Save the main image alone, without its reduced copies, in your image "
    "software.",
    "folder depth": "Move the files up, or into one folder per object.",
    "folder name": "Rename the folder without spaces or symbols.",
    "file name": "Rename it to the naming rules.",
    "access copy": "Make an access copy (.mp4) from the preservation file.",
    "bwf": "Add a Broadcast WAV description (for example with BWF MetaEdit, from MediaArea).",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while block := fh.read(8 * 1024 * 1024):
            h.update(block)
    return h.hexdigest()


def tools() -> dict[str, str | None]:
    return {"ffmpeg": shutil.which("ffmpeg")}


def tidy_name(name: str) -> str:
    """A name in lowercase letters, numbers and underscores: accents dropped, every run of
    anything else made one underscore, the extension lowercased."""
    p = PurePosixPath(name)
    stem = unicodedata.normalize("NFKD", p.stem).encode("ascii", "ignore").decode().lower()
    stem = re.sub(r"[^a-z0-9]+", "_", stem).strip("_")
    return stem + p.suffix.lower()


def _sheet_cells(sheet_path, cfg: dict):
    """(object or file names in the sheet) for working out object renames."""
    sheet = csvio.read_sheet(sheet_path, expect=cfg["files"], header_row=cfg.get("header_row"),
                             sheet=cfg.get("sheet"))  # fmt: skip
    col = sheet.require(cfg["files"])
    return [n for row in sheet.rows for n in split_names(row.get(col))]


def propose(inventory, spec_path, out, sheet=None, map_path=None, log=print) -> list[dict]:
    rows = [r for r in csvio.read(inventory) if not r.get("error")]
    with open(spec_path, encoding="utf-8") as fh:
        spec = yaml.safe_load(fh) or {}
    cfg = {}
    if map_path:
        with open(map_path, encoding="utf-8") as fh:
            cfg = yaml.safe_load(fh) or {}
    by_path = {r["path"]: r for r in rows}
    issues = list(check.issues(rows, spec))
    names_rule = (spec.get("filenames") or {}).get("files") or {}
    name_rx = re.compile(names_rule["pattern"]) if names_rule.get("pattern") else None
    have: dict[str, set[str]] = {}  # what's there, by name in lowercase: some drives ignore case
    for p in by_path:
        have.setdefault(p.lower(), set()).add(p)
    fixes: list[dict] = []
    claimed: set[str] = set()  # paths with a fix already
    handles = {"rename": "file name", "move": "object folder", "rewrap": "video_codec"}
    handled: set[tuple[str, str]] = set()  # (path, rule) a fix takes care of
    targets: set[str] = set()

    def add(fix, path, target="", why="", tool="", command="", status="ready"):
        if path in claimed and status == "ready":
            return False
        if target and status == "ready":
            others = have.get(target.lower(), set()) - {path}  # any other file of that name
            if target.lower() in targets or others:
                fixes.append({"fix": "by hand", "status": "by hand", "path": path,
                              "why": f"{why} It would become {target}, but that name is taken: "
                                     "rename it by hand."})  # fmt: skip
                claimed.add(path)
                handled.add((path, handles.get(fix, "*")))  # the note says what to do
                return False
            targets.add(target.lower())
        handled.add((path, handles.get(fix, "*")))
        fixes.append({"fix": fix, "status": status, "path": path, "target": target, "why": why,
                      "tool": tool, "command": command,
                      "sha256": by_path.get(path, {}).get("sha256", "")})  # fmt: skip
        claimed.add(path)
        return True

    # 1. Clutter, and the extra copies of duplicates, to quarantine.
    for i in issues:
        if i["rule"] == "system file":
            add("quarantine", i["path"], why="Operating-system clutter, not part of the batch.")
    groups: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("sha256") and int(r.get("size") or 0) > 0:
            groups.setdefault(r["sha256"], []).append(r)
    for copies in groups.values():
        if len(copies) > 1:
            keep, *extra = sorted(copies, key=_rank)
            for r in extra:
                add("quarantine", r["path"], why=f"The same file as {keep['path']}.")

    # 2. Renames: tidy names, and pad page numbers of multi-page objects.
    new_names: dict[str, str] = {}
    for i in issues:
        if i["rule"] == "file name" and i["path"] not in claimed:
            tidy = tidy_name(PurePosixPath(i["path"]).name)
            if tidy and (not name_rx or name_rx.match(tidy)):
                new_names[i["path"]] = tidy
    seq_cfg = cfg.get("sequence") or {}
    seq = seq_cfg.get("pattern", DEFAULT_SEQUENCE)
    padded: set[str] = set()
    if sheet and cfg.get("files"):
        index = Index(((r["path"], r) for r in rows if r["path"] not in claimed), sequence=seq)
        for name in _sheet_cells(sheet, cfg):
            hit = index.resolve(name)
            bad = hit.complex and sequence_problems(hit.sequences, seq_cfg.get("leading_zero"))
            if not bad or any("missing" in b or "twice" in b for b in bad):
                continue  # gaps and repeats need a person: which page is which?
            top = max(int(s) for s in hit.sequences)
            width = max(len(s) for s in hit.sequences)
            if seq_cfg.get("leading_zero"):
                width = max(width, len(str(top)) + 1, 3)
            for s, r in zip(hit.sequences, hit.files, strict=True):
                current = new_names.get(r["path"], PurePosixPath(r["path"]).name)
                p = PurePosixPath(current)
                m = re.search(seq, p.stem)
                if m and len(s) != width:
                    new_names[r["path"]] = (
                        p.stem[: m.start(1)] + s.zfill(width) + p.stem[m.end(1) :] + p.suffix
                    )
                    padded.add(r["path"])
    for path, new in sorted(new_names.items()):
        old = PurePosixPath(path)
        if new == old.name:
            continue
        why = []
        if tidy_name(old.name) != old.name:
            why.append("lowercase letters, numbers and underscores only")
        if path in padded:
            why.append("page numbers padded with zeros, so they sort and never run out")
        add("rename", path, str(old.with_name(new)) if old.parent.name else new,
            why=f"{'; '.join(why).capitalize()}.")  # fmt: skip

    # 3. Files filed in another object's folder: up one level, beside the folder.
    for i in issues:
        if i["rule"] == "object folder" and i["path"] not in claimed:
            p = PurePosixPath(i["path"])
            parent = p.parent.parent
            target = str(parent / p.name) if parent.name else p.name
            add(
                "move", i["path"], target, why=f"It belongs to another object than {p.parent.name}."
            )

    # 4. FFV1 in .mov or .avi: rewrapped into .mkv, if the spec accepts FFV1 there.
    video_rules = ((spec.get("kinds") or {}).get("video") or {}).get("require", [])
    ffmpeg = tools()["ffmpeg"]
    for i in issues:
        r = by_path.get(i["path"], {})
        if i["rule"] != "video_codec" or i["path"] in claimed:
            continue
        if (r.get("video_codec") or "").lower() != "ffv1":
            continue
        as_mkv = {
            **r,
            "path": str(PurePosixPath(i["path"]).with_suffix(".mkv")),
            "extension": "mkv",
        }
        if any(
            check._check(rule, as_mkv) for rule in video_rules if rule["field"] == "video_codec"
        ):
            continue
        p = PurePosixPath(i["path"])
        target = str(p.with_suffix(".mkv"))
        command = f'ffmpeg -i "{p.name}" -map 0:v -map 0:a? -c copy "{p.with_suffix(".mkv").name}"'
        why = "FFV1 is accepted in .mkv: the video and sound are copied, not re-encoded."
        if ffmpeg:
            add("rewrap", i["path"], target, why=why, tool="ffmpeg", command=command)
        else:
            add("rewrap", i["path"], target, status="needs a tool", tool="ffmpeg",
                why=f"{why} {INSTALL['ffmpeg']}, or run the command yourself.",
                command=command)  # fmt: skip

    # 5. The rest: what only a person can do.
    seen = set()
    wrong_format = {i["path"] for i in issues if i["rule"] == "extension"}
    for i in issues:
        if i["rule"] == "compression" and i["path"] in wrong_format:
            continue  # the format's wrong: remaking it covers the compression too
        advice = BY_HAND.get(i["rule"])
        key = (i["path"], i["rule"])
        quarantined = (i["path"], "*") in handled
        if advice and key not in seen and key not in handled and not quarantined:
            seen.add(key)
            why = f"{i['why'] or i['rule']}: {advice}"
            fixes.append({"fix": "by hand", "status": "by hand", "path": i["path"], "why": why,
                          "rule": i["rule"]})  # fmt: skip

    for n, f in enumerate(fixes, 1):
        f["id"] = str(n)
    csvio.write(out, fixes, FIELDS)
    ready = sum(1 for f in fixes if f["status"] == "ready")
    log(
        f"{ready} fix{'es' if ready != 1 else ''} ready to approve, "
        f"{sum(1 for f in fixes if f['status'] == 'needs a tool')} needing a tool, "
        f"{sum(1 for f in fixes if f['status'] == 'by hand')} to do by hand; see {out}"
    )
    return fixes


# ---- applying ----


def _program(tool: str) -> str:
    if tool == "ffmpeg":
        try:
            first = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True,
                                   timeout=30).stdout.splitlines()[0]  # fmt: skip
            m = re.match(r"ffmpeg version (\S+)", first)
            return f"FFmpeg {m.group(1)}" if m else "FFmpeg"
        except (OSError, IndexError, subprocess.SubprocessError):
            return "FFmpeg"
    return f"backlog-kit {__version__}"


def _inside(root: Path, rel: str) -> Path:
    p = PurePosixPath(rel.replace("\\", "/"))
    if not rel or p.is_absolute() or ".." in p.parts:
        raise ValueError(f"{rel!r} isn't a path inside the batch")
    return root / p


def _free(path: Path) -> Path:
    """path, or path with a number added if something's there already."""
    n, candidate = 1, path
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return candidate


def _move(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and src.exists() and os.path.samefile(src, dest):
        # Only the case differs, on a drive that ignores case (a Mac's, Windows'): go round.
        step = src.with_name(f"{src.name}.backlog-kit-renaming")
        src.rename(step)
        step.rename(dest)
    elif dest.exists():
        raise ValueError(f"{dest.name} is there already")
    else:
        shutil.move(str(src), str(dest))


def _packets(path: Path) -> list[tuple[str, str, str]]:
    """Each video and sound packet's stream, size and MD5, as FFmpeg reads them unchanged.
    Timestamps aren't compared: containers count time differently."""
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v", "-map", "0:a?", "-c", "copy",
         "-f", "framemd5", "-"],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    packets = []
    for line in out.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        cells = [c.strip() for c in line.split(",")]
        packets.append((cells[0], cells[4], cells[5]))
    return packets


def _rewrap(src: Path, dest: Path) -> str:
    """src's streams copied into a Matroska file at dest, proven packet for packet."""
    if dest.exists():
        raise ValueError(f"{dest.name} is there already")
    part = dest.with_name(f".{dest.name}.backlog-kit-part")
    try:
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(src), "-map", "0:v", "-map", "0:a?",
             "-c", "copy", "-f", "matroska", str(part)],
            capture_output=True, text=True, check=True,
        )  # fmt: skip
        before, after = _packets(src), _packets(part)
        if not before or before != after:
            raise ValueError("the rewrapped file's packets don't match the original's")
        part.rename(dest)
    except subprocess.CalledProcessError as e:
        raise ValueError(f"FFmpeg couldn't rewrap it: {(e.stderr or '').strip()[-300:]}") from e
    finally:
        if part.exists():
            part.unlink()
    streams = len({s for s, _, _ in before})
    return (f"{len(before):,} packets in {streams} stream{'s' if streams != 1 else ''} "
            "identical to the original's (FFmpeg framemd5)")  # fmt: skip


def _event(type_, path, new_path, sha, new_sha, program, who, outcome, detail,
           basis="verified") -> dict:  # fmt: skip
    return {"event": str(uuid.uuid4()),
            "when": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "type": type_, "path": path, "new_path": new_path, "sha256": sha,
            "new_sha256": new_sha, "program": program, "approved_by": who,
            "outcome": outcome, "detail": detail, "basis": basis}  # fmt: skip


def _append(history: Path, events: list[dict]) -> None:
    if not events:
        return
    history.parent.mkdir(parents=True, exist_ok=True)
    new = not history.exists()
    if not new:  # a history written by an earlier version: bring its columns up to date
        with history.open(newline="", encoding="utf-8") as fh:
            header = next(csv.reader(fh), [])
        if header != HISTORY_FIELDS:
            csvio.write(history, csvio.read(history), HISTORY_FIELDS)
    with history.open("a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=HISTORY_FIELDS, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerows(events)


def correct_sheet(sheet, map_path, renamed: dict[str, str], out_dir) -> Path | None:
    """A copy of the metadata sheet with renamed files' names (and multi-page objects' names,
    where their files' names changed) corrected. The original is left as it was."""
    with open(map_path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh) or {}
    sheet = Path(sheet)
    seq = re.compile((cfg.get("sequence") or {}).get("pattern", DEFAULT_SEQUENCE))
    names = {PurePosixPath(o).name.lower(): PurePosixPath(n).name for o, n in renamed.items()}
    for o, n in list(names.items()):  # objects: the name before the page number
        mo, mn = seq.search(PurePosixPath(o).stem), seq.search(PurePosixPath(n).stem)
        if mo and mn and mo.start() > 0:
            names.setdefault(
                PurePosixPath(o).stem[: mo.start()], PurePosixPath(n).stem[: mn.start()]
            )
    parsed = csvio.read_sheet(sheet, expect=cfg["files"], header_row=cfg.get("header_row"),
                              sheet=cfg.get("sheet"))  # fmt: skip
    col_name = parsed.require(cfg["files"])
    col = parsed.headers.index(col_name)
    changed = 0

    def fix(cell: str) -> str:
        nonlocal changed
        parts = re.split(r"(\s*\|\s*)", cell or "")
        for i in range(0, len(parts), 2):
            new = names.get(parts[i].strip().lower())
            if new and new != parts[i].strip():
                parts[i] = new
                changed += 1
        return "".join(parts)

    out = Path(out_dir) / f"{sheet.stem}.corrected{sheet.suffix}"
    if sheet.suffix.lower() in (".xlsx", ".xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(sheet)
        ws = wb[cfg["sheet"]] if cfg.get("sheet") in wb.sheetnames else wb.worksheets[0]
        for row in ws.iter_rows(min_row=parsed.header_line + 1):
            c = row[col] if col < len(row) else None
            if c is not None and isinstance(c.value, str):
                c.value = fix(c.value)
        if changed:
            wb.save(out)
    else:
        with sheet.open(newline="", encoding="utf-8-sig") as fh:
            table = list(csv.reader(fh))
        for r in table[parsed.header_line :]:
            if col < len(r):
                r[col] = fix(r[col])
        if changed:
            with out.open("w", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerows(table)
    return out if changed else None


ORDER = {"quarantine": 0, "rename": 1, "move": 2, "rewrap": 3}


def apply(root, fixes_csv, history, do=False, ids=None, sheet=None, map_path=None, out_dir=None,
          approved_by=None, log=print) -> dict:  # fmt: skip
    """Carry out the approved fixes: rows whose `approve` is yes, or whose id is in ``ids``.
    Without ``do``, only says what it would do."""
    root = Path(root).resolve()
    rows = csvio.read(fixes_csv)
    wanted = {str(i) for i in ids} if ids is not None else None
    chosen = [
        r for r in rows
        if r.get("status") == "ready"
        and (r["id"] in wanted if wanted is not None
             else (r.get("approve") or "").strip().lower() in ("yes", "y", "x", "true"))
    ]  # fmt: skip
    chosen.sort(key=lambda r: (ORDER.get(r["fix"], 9), int(r["id"])))
    who = approved_by or getpass.getuser()
    result = {"done": 0, "failed": 0, "would do": 0, "renamed": {}, "sheet": None, "events": 0}
    history = Path(history)
    for r in chosen:
        fix, rel, target = r["fix"], r["path"], r.get("target") or ""
        if not do:
            log(f"would {fix}  {rel}{f'  ->  {target}' if target else ''}")
            result["would do"] += 1
            continue
        events = []
        program = _program(r.get("tool") or "")
        try:
            src = _inside(root, rel)
            if not src.is_file():
                raise ValueError("it isn't there any more")
            before = sha256(src)
            if r.get("sha256") and before != r["sha256"]:
                raise ValueError("it has changed since the inventory; check the batch again")
            if fix == "quarantine":
                dest = _free(_inside(root, f"{QUARANTINE}/{rel}"))
                _move(src, dest)
                if not dest.is_file():
                    raise ValueError("the file didn't arrive in quarantine")
                new = dest.relative_to(root).as_posix()
                events.append(_event("quarantine", rel, new, before, before, program, who,
                                     "success", f"moved to {QUARANTINE}/: {r['why']}"))  # fmt: skip
            elif fix in ("rename", "move"):
                dest = _inside(root, target)
                size = src.stat().st_size
                _move(src, dest)
                if not dest.is_file() or dest.stat().st_size != size:
                    raise ValueError("the file didn't arrive under its new name")
                events.append(_event("filename change", rel, target, before, before, program,
                                     who, "success",
                                     f"{'renamed' if fix == 'rename' else 'moved'}: {r['why']} "
                                     "Same size; same contents (not rewritten)."))  # fmt: skip
                result["renamed"][rel] = target
            elif fix == "rewrap":
                if not shutil.which("ffmpeg"):
                    raise ValueError(INSTALL["ffmpeg"])
                dest = _inside(root, target)
                proof = _rewrap(src, dest)
                after = sha256(dest)
                events.append(_event("migration", rel, target, before, after, program, who,
                                     "success", f"rewrapped as Matroska: {proof}"))  # fmt: skip
                quarantined = _free(_inside(root, f"{QUARANTINE}/{rel}"))
                _move(src, quarantined)
                events.append(_event("quarantine", rel, quarantined.relative_to(root).as_posix(),
                                     before, before, f"backlog-kit {__version__}", who,
                                     "success", f"the original, replaced by {target}"))  # fmt: skip
                result["renamed"][rel] = target
            else:
                raise ValueError(f"no such fix: {fix}")
            result["done"] += 1
            log(f"done  {fix}  {rel}{f'  ->  {target}' if target else ''}")
        except (ValueError, OSError) as e:
            result["failed"] += 1
            events.append(_event(
                {"quarantine": "quarantine", "rewrap": "migration"}.get(fix, "filename change"),
                rel, target, r.get("sha256", ""), "", program, who, "failure", str(e),
            ))  # fmt: skip
            log(f"failed  {fix}  {rel}: {e}")
        _append(history, events)
        result["events"] += len(events)
    if do and sheet and map_path and result["renamed"]:
        corrected = correct_sheet(sheet, map_path, result["renamed"], out_dir or history.parent)
        if corrected:
            result["sheet"] = str(corrected)
            _append(history, [_event("metadata modification", str(sheet), str(corrected),
                                     sha256(Path(sheet)), sha256(corrected),
                                     f"backlog-kit {__version__}", who, "success",
                                     "the sheet's names corrected to match renamed files; "
                                     "the original sheet unchanged")])  # fmt: skip
            result["events"] += 1
            log(f"The metadata sheet with the new names is {corrected}")
    if do:
        log(f"{result['done']} done, {result['failed']} failed; recorded in {history}")
    return result


# ---- the history, as PREMIS ----

PREMIS = "http://www.loc.gov/premis/v3"


def read_history(path) -> list[dict]:
    path = Path(path) if path else None
    return csvio.read(path) if path and path.is_file() else []


def events_for(rel: str, history: list[dict]) -> list[dict]:
    """The events in a file's past: whatever made it its present name, followed back through
    earlier names (a rewrapped .mkv's .mov, and that original's quarantine)."""
    found, seen_paths, frontier = [], {rel}, [rel]
    while frontier:
        p = frontier.pop()
        for e in history:
            if e in found or p not in (e.get("path"), e.get("new_path")):
                continue
            found.append(e)
            for q in (e.get("path"), e.get("new_path")):
                if q and q not in seen_paths:
                    seen_paths.add(q)
                    frontier.append(q)
    return sorted(found, key=lambda e: e.get("when", ""))


def premis_event(e: dict):
    """A history row as a PREMIS 3 event."""
    import xml.etree.ElementTree as ET

    def q(tag):
        return f"{{{PREMIS}}}{tag}"

    def sub(parent, tag, text=None, **attrs):
        el = ET.SubElement(parent, q(tag), attrs)
        if text is not None:
            el.text = text
        return el

    ev = ET.Element(q("event"))
    ident = sub(ev, "eventIdentifier")
    sub(ident, "eventIdentifierType", "UUID")
    sub(ident, "eventIdentifierValue", e["event"])
    sub(ev, "eventType", e["type"], authority="eventType", authorityURI=EVENT_TYPES)
    sub(ev, "eventDateTime", e["when"])
    detail = f"{e['path']} -> {e['new_path']}" if e.get("new_path") else e["path"]
    sums = f"SHA-256 before {e['sha256']}" if e.get("sha256") else ""
    if e.get("new_sha256") and e.get("new_sha256") != e.get("sha256"):
        sums += f", after {e['new_sha256']}"
    if e["type"] == "policy assignment":  # the batch's rules, not a file: say which and what
        detail = (f"Policy profile pinned to the batch ({e.get('new_path') or e['path']}); "
                  f"SHA-256 over its files {e.get('new_sha256')}")  # fmt: skip
        sums = ""
    sub(sub(ev, "eventDetailInformation"), "eventDetail",
        f"{detail}{'; ' + sums if sums else ''}")  # fmt: skip
    outcome = sub(ev, "eventOutcomeInformation")
    sub(outcome, "eventOutcome", e["outcome"])
    if e.get("detail"):
        sub(sub(outcome, "eventOutcomeDetail"), "eventOutcomeDetailNote", e["detail"])
    person = {"reported": "implementer", "observed": None}.get(e.get("basis") or "", "authorizer")
    for value, role in ((e.get("program"), "executing program"),
                        (e.get("approved_by") if person else None, person)):  # fmt: skip
        if value:
            agent = sub(ev, "linkingAgentIdentifier")
            sub(agent, "linkingAgentIdentifierType", "local")
            sub(agent, "linkingAgentIdentifierValue", value)
            sub(agent, "linkingAgentRole", role)
    for value, role in ((e.get("path"), "source"), (e.get("new_path"), "outcome")):
        if value and e["type"] != "policy assignment":
            obj = sub(ev, "linkingObjectIdentifier")
            sub(obj, "linkingObjectIdentifierType", "local")
            sub(obj, "linkingObjectIdentifierValue", value)
            sub(obj, "linkingObjectRole", role)
    return ev


# ---- replacing a file by hand ----


def replace(root, rel, new_file, history, target="", type_="capture", description="",
            program="", approved_by=None, sheet=None, map_path=None, out_dir=None,
            log=print) -> dict:  # fmt: skip
    """Put a new file (a rescan, a re-transfer) in place of one in the batch: the original set
    aside in quarantine, the new one copied in and checked against its source, and both
    recorded, the replacement as a change a person reported."""
    root = Path(root).resolve()
    new_file = Path(new_file).expanduser().resolve()
    src = _inside(root, rel)
    if not src.is_file():
        raise ValueError(f"{rel} isn't in the batch")
    if not new_file.is_file():
        raise ValueError(f"There's no file at {new_file}")
    if new_file == src.resolve():
        raise ValueError("That's the file being replaced; choose the new one")
    if not description.strip():
        raise ValueError("Say what was done: how the new file was made, and with what")
    target = (target or str(PurePosixPath(rel).with_name(new_file.name))).replace("\\", "/")
    dest = _inside(root, target)
    if dest.exists() and dest.resolve() != src.resolve():
        raise ValueError(f"{target} is in the batch already")
    who = approved_by or getpass.getuser()
    before, new_sha = sha256(src), sha256(new_file)
    quarantined = _free(_inside(root, f"{QUARANTINE}/{rel}"))
    _move(src, quarantined)
    events = [_event("quarantine", rel, quarantined.relative_to(root).as_posix(), before, before,
                     f"backlog-kit {__version__}", who, "success",
                     f"the original, replaced by {target}")]  # fmt: skip
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(f".{dest.name}.backlog-kit-part")
        shutil.copy2(new_file, part)
        if sha256(part) != new_sha:
            part.unlink()
            raise ValueError("the copy doesn't match the new file; nothing was replaced")
        part.rename(dest)
    except (OSError, ValueError):
        _move(quarantined, src)  # put the original back
        events.append(_event("unquarantine", quarantined.relative_to(root).as_posix(), rel,
                             before, before, f"backlog-kit {__version__}", who, "success",
                             "put back: the replacement couldn't be copied in"))  # fmt: skip
        _append(Path(history), events)
        raise
    events.append(_event(type_ or "capture", rel, target, before, new_sha,
                         program.strip() or "not given", who, "success",
                         f"Reported: {description.strip()}. Observed: copied in from "
                         f"{new_file.name}, identical to it (SHA-256); the original set aside "
                         f"in {QUARANTINE}/.", "reported"))  # fmt: skip
    _append(Path(history), events)
    result = {"target": target, "sheet": None}
    if sheet and map_path and PurePosixPath(target).name != PurePosixPath(rel).name:
        corrected = correct_sheet(sheet, map_path, {rel: target}, out_dir or Path(history).parent)
        if corrected:
            result["sheet"] = str(corrected)
            _append(Path(history), [_event(
                "metadata modification", str(sheet), str(corrected), sha256(Path(sheet)),
                sha256(corrected), f"backlog-kit {__version__}", who, "success",
                f"the sheet's name for {rel} changed to {target}; the original sheet unchanged",
            )])  # fmt: skip
    log(f"Replaced {rel} with {new_file.name}{f' as {target}' if target != rel else ''}")
    return result
