"""apply: carry out the decisions someone made in a CSV, carefully.

Reads a CSV with `path` and `action` columns (duplicates.csv after review, or any sheet you
make) and, for each row: `remove` moves the file into a quarantine folder (`_removed/` at
the top of the folder, keeping its path) unless you pass --delete; `move` and `rename` take
it to `target`; `keep` or blank does nothing.

Nothing happens without --do: by default it prints what it would do, by the same checks.
Every action is checked first (the file is there; its SHA-256 still matches the inventory,
if the CSV has one), and written to a log CSV, so the weeding can be shown and, from
quarantine, undone.

A copy in a duplicate group (rows sharing a `group`) is removed only while another copy is
verified to survive: a different file (not the same file under another name, a link, or a
path listed twice), in the collection and not in quarantine, not itself being removed by
any row, read just before the removal and found to have the group's SHA-256. The file being
removed is read first, then its survivor, and both are checked again just before the
removal; anything missing, changed, unreadable or uncertain leaves the copy where it is,
and the log says why. In a sheet with such removals, moves and renames run first, so a copy
that's moved can vouch from where it went. See docs/apply.md.
"""

import hashlib
import os
import re
import shutil
import stat
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from sipright import csvio
from sipright.inventory import QUARANTINE

LOG_FIELDS = ["when", "action", "path", "target", "result", "detail"]
MOVES = ("move", "rename")
KEEPS = ("", "keep")  # with moves and renames, the actions that leave a copy in place
SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(8 * 1024 * 1024):
            h.update(block)
    return h.hexdigest()


def _inside(root: Path, rel: str) -> Path:
    p = PurePosixPath(rel.replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts:
        raise ValueError(f"{rel!r} isn't a path inside the folder")
    return root / p


def _norm(rel: str) -> str:
    return PurePosixPath((rel or "").strip().replace("\\", "/")).as_posix()


def _identity(path: Path) -> tuple | None:
    """Which file a path is (device and inode, its own, not a link's target), or None."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return st.st_dev, st.st_ino


def _snapshot(path: Path) -> tuple:
    """A file's identity and state: any write changes its change time, even one with its
    date put back, and nothing can set the change time back."""
    st = os.lstat(path)
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


class Unsure(ValueError):
    """A copy that can't be trusted, and why."""


def _regular(root: Path, path: Path, rel: str) -> None:
    """A real file in the collection: not a link, not resolving outside it, not in
    quarantine."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        raise Unsure(f"{rel} isn't there") from None
    except OSError as e:
        raise Unsure(f"{rel} couldn't be read ({e.strerror or e})") from None
    if stat.S_ISLNK(st.st_mode):
        raise Unsure(f"{rel} is a link, not a copy")
    if not stat.S_ISREG(st.st_mode):
        raise Unsure(f"{rel} isn't a file")
    try:
        inside = path.resolve().relative_to(root)
    except ValueError:
        raise Unsure(f"{rel} is outside the collection, through a link") from None
    if inside.parts and inside.parts[0] == QUARANTINE:
        raise Unsure(f"{rel} is in quarantine")


def _read(path: Path, rel: str) -> tuple[str, tuple]:
    """Its SHA-256, read now, and its state, which mustn't change while it's read."""
    try:
        before = _snapshot(path)
        digest = _sha256(path)
        after = _snapshot(path)
    except OSError as e:
        raise Unsure(f"{rel} couldn't be read ({e.strerror or e})") from None
    if before != after:
        raise Unsure(f"{rel} changed while it was read")
    return digest, after


def _evidence(rows: list[dict]) -> tuple[str, str]:
    """A group's SHA-256, from its rows, and what's wrong with it if it can't be trusted."""
    found = {(r.get("sha256") or "").strip().lower() for r in rows}
    if "" in found:
        return "", "a row in the group has no SHA-256 to check the copies against"
    if len(found) > 1:
        return "", "the group's rows give different SHA-256s"
    (sha,) = found
    if not SHA256.match(sha):
        return "", f"the group's SHA-256 ({sha}) isn't a SHA-256"
    return sha, ""


def run(root, decisions, log_path, do=False, delete=False, log=print) -> dict:
    root = Path(root).resolve()
    rows = csvio.read(decisions)
    if rows and ("path" not in rows[0] or "action" not in rows[0]):
        raise SystemExit("the CSV needs `path` and `action` columns")
    act = [(r.get("action") or "").strip().lower() for r in rows]
    group = [(r.get("group") or "").strip() for r in rows]
    grouped = any(g and a == "remove" for g, a in zip(group, act, strict=True))

    # The plan, before anything is touched: which file each row means, which paths are being
    # removed, and what each group's copies must be
    planned = {}
    for i, r in enumerate(rows):
        try:
            planned[i] = _identity(_inside(root, r["path"]))
        except ValueError:
            planned[i] = None
    removing = {_norm(rows[i]["path"]) for i, a in enumerate(act) if a == "remove"}
    removing_ids = {planned[i] for i, a in enumerate(act) if a == "remove" and planned[i]}
    members: dict[str, list[int]] = {}
    for i, g in enumerate(group):
        if g:
            members.setdefault(g, []).append(i)
    evidence = {g: _evidence([rows[i] for i in ids]) for g, ids in members.items()}

    def destination(i: int) -> str:
        target = (rows[i].get("target") or "").strip()
        if act[i] == "rename" and target and "/" not in target:
            return _norm((PurePosixPath(_norm(rows[i]["path"])).parent / target).as_posix())
        return _norm(target)

    # A move onto a path being removed: run first, it would find the path taken, and the
    # removal would then leave it empty. Neither is done.
    conflict: dict[int, str] = {}
    if grouped:
        for i, a in enumerate(act):
            if a in MOVES and destination(i) in removing:
                dest = destination(i)
                conflict[i] = (f"it would go to {dest}, which this sheet removes; "
                               f"neither is done, so {dest} isn't left empty")  # fmt: skip
                for j, b in enumerate(act):
                    if b == "remove" and _norm(rows[j]["path"]) == dest:
                        conflict[j] = (f"{rows[i]['path']} is to be moved to {dest}; "
                                       f"neither is done, so {dest} isn't left empty")  # fmt: skip

    # Where each row's file is as the run goes on: what to read, and where it's meant to be
    where = {i: (root / _norm(r["path"]), _norm(r["path"])) for i, r in enumerate(rows)}
    order = list(range(len(rows)))
    if grouped:  # moves first, so a copy that's moved vouches from where it went
        order = [i for i in order if act[i] in MOVES] + [i for i in order if act[i] not in MOVES]

    def survivor(i: int, sha: str, candidate: tuple) -> tuple[str, Path, tuple]:
        """A verified copy for row i's file to be removed against, or Unsure, saying why
        each possible one isn't."""
        reasons = []
        keepers = [k for k in members[group[i]] if act[k] in KEEPS + MOVES]
        for k in keepers:
            path, rel = where[k]
            try:
                if rel == _norm(rows[i]["path"]):
                    raise Unsure(f"{rel} is the file being removed, listed again")
                _regular(root, path, rel)
                ident = _identity(path)
                if ident == candidate[:2]:
                    raise Unsure(f"{rel} is the same file as {rows[i]['path']}, by another name")
                if _norm(rows[k]["path"]) in removing or rel in removing or ident in removing_ids:
                    raise Unsure(f"{rel} is being removed too")
                digest, snap = _read(path, rel)
                if digest != sha:
                    raise Unsure(f"{rel} doesn't match the group's SHA-256 now")
                return rel, path, snap
            except Unsure as e:
                reasons.append(str(e))
        if not keepers:
            reasons.append(f"no row keeps a copy in group {group[i]}")
        raise Unsure("no verified surviving copy: " + "; ".join(reasons))

    done = {"done": 0, "would do": 0, "skipped": 0, "failed": 0}
    records = []
    for i in order:
        r, action = rows[i], act[i]
        if action in KEEPS:
            continue
        rel, target = r["path"], (r.get("target") or "").strip()
        record = {
            "when": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "action": action,
            "path": rel,
            "target": target,
        }
        try:
            src = _inside(root, rel)
            if action not in ("remove", *MOVES):
                raise ValueError(f"unknown action {action!r} (keep, remove, move or rename)")
            if i in conflict:
                raise ValueError(conflict[i])
            if group[i] and action == "remove":
                record.update(_remove_grouped(root, i, src, rel, evidence[group[i]], planned,
                                              survivor, do, delete))  # fmt: skip
            else:
                if not src.is_file():
                    raise ValueError("not there")
                if r.get("sha256") and _sha256(src) != r["sha256"]:
                    raise ValueError("its contents changed since the inventory; check it again")
                if action == "remove":
                    dest = None if delete else _inside(root, f"{QUARANTINE}/{rel}")
                else:
                    if not target:
                        raise ValueError(f"{action} needs a target")
                    dest = _inside(root, target)
                    if action == "rename" and "/" not in target:
                        dest = src.with_name(target)
                if dest is not None and dest.exists():
                    raise ValueError(f"{dest.relative_to(root)} already exists")
                record["target"] = dest.relative_to(root).as_posix() if dest else "(deleted)"
                if not do:
                    record["result"] = "would do"
                else:
                    if dest is None:
                        src.unlink()
                    else:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(src), str(dest))
                    record["result"] = "done"
                if action in MOVES:  # it vouches from where it went (or would go)
                    final = dest.relative_to(root).as_posix()
                    where[i] = (dest if do else src, final)
        except (ValueError, OSError) as exc:
            record["result"], record["detail"] = (
                ("failed" if isinstance(exc, OSError) else "skipped"),
                str(exc),
            )
        done[record["result"]] += 1
        records.append(record)
        log(
            f"{record['result']:<9} {action:<7} {rel}"
            + (f" -> {record['target']}" if record.get("target") else "")
            + (f"  ({record['detail']})" if record.get("detail") else "")
        )
    csvio.write(log_path, records, LOG_FIELDS)
    if not do:
        log(
            f"Nothing changed: {done['would do']} action(s) would be done, {done['skipped']} "
            "skipped. Run again with --do to carry them out."
        )
    else:
        log(
            f"{done['done']} done, {done['skipped']} skipped, {done['failed']} failed; "
            f"log in {log_path}"
        )
    return done


def _remove_grouped(root, i, src, rel, evidence, planned, survivor, do, delete) -> dict:
    """Remove (or, in a preview, say it would remove) one copy in a duplicate group, only
    while another is verified to survive. The copy is read first, then its survivor; both
    are checked again just before the removal. Raises ValueError (skipped) or OSError
    (failed) saying why not."""
    sha, wrong = evidence
    if wrong:
        raise ValueError(f"{wrong}; nothing in the group is removed")
    try:
        _regular(root, src, rel)
        if _identity(src) != planned[i]:
            raise Unsure(f"a different file is at {rel} now than when the sheet was read")
        digest, snap = _read(src, rel)
        if digest != sha:
            raise Unsure(f"{rel} doesn't match the group's SHA-256 now; check it again")
        kept, kept_path, kept_snap = survivor(i, sha, snap)
    except Unsure as e:
        raise ValueError(str(e)) from None
    dest = None if delete else _inside(root, f"{QUARANTINE}/{rel}")
    if dest is not None and dest.exists():
        raise ValueError(f"{dest.relative_to(root)} already exists")
    detail = f"verified surviving copy: {kept} (SHA-256 {sha})"
    out = {"target": dest.relative_to(root).as_posix() if dest else "(deleted)", "detail": detail}
    if not do:
        return {**out, "result": "would do"}
    # Both again, just before: the same files, as they were when they were read
    try:
        same = _snapshot(src) == snap and _snapshot(kept_path) == kept_snap
    except OSError:
        same = False
    if not same:
        raise ValueError(f"{rel} or {kept} changed while they were checked; nothing removed")
    if dest is None:
        src.unlink()
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))
    return {**out, "result": "done"}
