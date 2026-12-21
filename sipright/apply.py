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
    """A path in the sheet, its separators made /; spaces in it are part of the name."""
    return PurePosixPath((rel or "").replace("\\", "/")).as_posix()


def _place(root: Path, rel: str) -> str | None:
    """Where a path in the sheet leads, its folders followed through any links, compared
    case aside; None if it leads outside the collection. Used only to refuse: two paths
    that may be one place are treated as one, never two that may differ as the same copy."""
    try:
        p = _inside(root, rel)
        inside = (p.parent.resolve() / p.name).relative_to(root)
    except (ValueError, OSError, RuntimeError):
        return None
    return inside.as_posix().casefold()


def _not_a_folder(root: Path, rel: str) -> str:
    """The first folder on the way to a path that's there but isn't a folder, if any."""
    try:
        parts = PurePosixPath(_norm(rel)).parts[:-1]
    except ValueError:
        return ""
    for n in range(1, len(parts) + 1):
        step = root.joinpath(*parts[:n])
        if os.path.lexists(step) and not step.is_dir():
            return "/".join(parts[:n])
    return ""


def _quarantined(key: str | None) -> bool:
    q = QUARANTINE.casefold()
    return key is not None and (key == q or key.startswith(q + "/"))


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


def _file(path: Path, rel: str) -> None:
    """A real file, safe to read: there, not a link, not a folder or device."""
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


def _regular(root: Path, path: Path, rel: str) -> None:
    """A real file in the collection: not a link, not resolving outside it, not in
    quarantine."""
    _file(path, rel)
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
    plan = _Plan(root, rows, act, group, delete) if grouped else None
    order = list(range(len(rows)))
    if grouped:  # moves first, so a copy that's moved vouches from where it went
        order = [i for i in order if act[i] in MOVES] + [i for i in order if act[i] not in MOVES]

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
            if plan is not None:
                # Only what the plan allowed, decided before anything was touched; the files
                # as they are now can narrow that, never widen it
                if i in plan.refused:
                    raise ValueError(plan.refused[i])
                if _identity(src) != plan.identity[i]:
                    raise ValueError(
                        f"a different file is at {rel} now than when the sheet was read"
                    )
            if plan is not None and group[i] and action == "remove":
                record.update(_remove_grouped(root, i, src, rel, plan, do, delete))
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
                if plan is not None and action in MOVES:  # it's where the plan put it
                    plan.moved(i, dest if do else src)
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


def _ancestors(key: str) -> list[str]:
    parts = key.split("/")
    return ["/".join(parts[:n]) for n in range(1, len(parts))]


class _Plan:
    """A sheet with grouped removals, decided once, from the files as they are before
    anything is touched, and the same for a preview and a run: which moves and removals may
    happen, where each file the sheet names will be, and which copies may vouch for each
    removal. A run then does only what the plan allows, checked against the files as they
    are at that moment, which can only take things away from it: so a run never removes
    anything its preview (with the same sheet, files and --delete) didn't show it would.

    Paths are compared by where they lead (through linked folders, case aside), and only to
    refuse. Rows whose outcome would depend on another's (a move onto or of a file being
    removed; two actions where one's file is the other's file, or a folder on its way; a
    removal leading outside the collection; a move into a "folder" that's a file) are
    refused, both of them."""

    def __init__(self, root, rows, act, group, delete):
        self.root, self.rows, self.act, self.group = root, rows, act, group
        self.identity = {}  # which file each row means: device and inode, or None
        for i, r in enumerate(rows):
            try:
                self.identity[i] = _identity(_inside(root, r["path"]))
            except ValueError:
                self.identity[i] = None
        self.members: dict[str, list[int]] = {}
        for i, g in enumerate(group):
            if g:
                self.members.setdefault(g, []).append(i)
        evidence = {g: _evidence([rows[i] for i in ids]) for g, ids in self.members.items()}
        self.sha = {g: e[0] for g, e in evidence.items()}
        key = {i: _place(root, r["path"]) for i, r in enumerate(rows)}
        moves = [i for i, a in enumerate(act) if a in MOVES]
        removals = [i for i, a in enumerate(act) if a == "remove"]
        dest = {i: self.destination(i) for i in moves}
        dest_key = {i: _place(root, dest[i]) for i in moves}
        slot_key = {}  # where a removal puts its file: a path in quarantine, unless deleting
        if not delete:
            for i in removals:
                slot_key[i] = _place(root, f"{QUARANTINE}/{rows[i]['path']}")
        removal_keys = {key[i] for i in removals if key[i] is not None}
        self.removing_ids = {self.identity[i] for i in removals if self.identity[i]}
        refused: dict[int, str] = {}

        def refuse(i: int, why: str) -> None:
            refused.setdefault(i, why)

        for i in removals:
            if key[i] is None:
                refuse(i, f"{rows[i]['path']} leads outside the collection, through a link")
        for i in moves:
            here, there = rows[i]["path"], dest[i]
            if dest_key[i] is not None and dest_key[i] in removal_keys:
                refuse(i, f"it would go to {there}, which this sheet removes; neither is done, "
                          f"so {there} isn't left empty")  # fmt: skip
                for j in removals:
                    if key[j] == dest_key[i]:
                        refuse(j, f"{here} is to be moved to {there}; neither is done, so "
                                  f"{there} isn't left empty")  # fmt: skip
            if key[i] is not None and key[i] in removal_keys:
                refuse(i, f"this sheet also removes {here}; neither is done")
                for j in removals:
                    if key[j] == key[i]:
                        refuse(j, f"this sheet also moves {here}; neither is done")
            if wrong := _not_a_folder(root, there):
                refuse(i, f"{wrong} isn't a folder, so nothing can be moved into it")
        # Two actions whose files are one, or where one's file is a folder on the other's
        # way: what each finds would depend on the other, so neither is done. A folder that
        # two moves both create along the way is no conflict.
        ends: list[tuple[int, str]] = []
        for i in moves:
            ends += [(i, k) for k in (key[i], dest_key[i]) if k is not None]
        ends += [(i, k) for i, k in slot_key.items() if k is not None]
        for x, (i, a) in enumerate(ends):
            for j, b in ends[x + 1 :]:
                if i != j and (a == b or a in _ancestors(b) or b in _ancestors(a)):
                    why = ("it and another action in this sheet use the same path, or one "
                           "inside the other, so what each finds would depend on the other; "
                           "neither is done")  # fmt: skip
                    refuse(i, why)
                    refuse(j, why)
        # Moves the plan allows: refused above, or not possible with the files as they are
        for i in moves:
            src = root / _norm(rows[i]["path"])
            if i in refused:
                continue
            if not (rows[i].get("target") or "").strip():
                refuse(i, f"{act[i]} needs a target")
            elif not src.is_file():
                refuse(i, "not there")
            elif os.path.lexists(root / dest[i]):
                refuse(i, f"{dest[i]} already exists")
        # Where each file the sheet names will be: moved if its move is allowed, or where it is
        self.place = {}
        for i, r in enumerate(rows):
            if self.identity[i]:
                self.place.setdefault(self.identity[i], (_norm(r["path"]), key[i]))
        for i in moves:
            if i not in refused and self.identity[i]:
                self.place[self.identity[i]] = (dest[i], dest_key[i])
        self.arrived: set[tuple] = set()  # files whose allowed move has happened (or would)
        self.where_now = {ident: root / _norm(rows[i]["path"])
                          for i in range(len(rows)) if (ident := self.identity[i])}  # fmt: skip
        # Removals the plan allows, and the copies that may vouch for each
        self.keepers: dict[int, list[tuple]] = {}
        for i in removals:
            if i in refused:
                continue
            if not group[i]:
                if not (root / _norm(rows[i]["path"])).is_file():
                    refuse(i, "not there")
                elif not delete and os.path.lexists(root / QUARANTINE / _norm(rows[i]["path"])):
                    refuse(i, f"{QUARANTINE}/{rows[i]['path']} already exists")
                continue
            if evidence[group[i]][1]:
                refuse(i, f"{evidence[group[i]][1]}; nothing in the group is removed")
                continue
            if not delete and os.path.lexists(root / QUARANTINE / _norm(rows[i]["path"])):
                refuse(i, f"{QUARANTINE}/{rows[i]['path']} already exists")
                continue
            ok, reasons = [], []
            for k in self.members[group[i]]:
                if act[k] not in KEEPS + MOVES:
                    continue
                name = rows[k]["path"]
                ident = self.identity[k]
                if ident is None:
                    reasons.append(f"{name} wasn't there when the sheet was read")
                    continue
                final, final_key = self.place[ident]
                if ident == self.identity[i]:
                    reasons.append(f"{name} is the same file as {rows[i]['path']}")
                elif final_key is None:
                    reasons.append(f"{final} is outside the collection, through a link")
                elif _quarantined(final_key):
                    reasons.append(f"{final} is in quarantine")
                elif ident in self.removing_ids or final_key in removal_keys:
                    reasons.append(f"{final} is being removed too")
                else:
                    ok.append((k, ident, final))
            if not ok:
                if not any(act[k] in KEEPS + MOVES for k in self.members[group[i]]):
                    reasons.append(f"no row keeps a copy in group {group[i]}")
                refuse(i, "no verified surviving copy: " + "; ".join(reasons))
            self.keepers[i] = ok
        self.refused = refused

    def destination(self, i: int) -> str:
        target = (self.rows[i].get("target") or "").strip()
        if self.act[i] == "rename" and target and "/" not in target:
            return _norm((PurePosixPath(_norm(self.rows[i]["path"])).parent / target).as_posix())
        return _norm(target)

    def moved(self, i: int, now: Path) -> None:
        """A move the plan allowed has happened (or, in a preview, would): its file is read
        from ``now``, which in a run is where the plan put it."""
        if self.identity[i]:
            self.where_now[self.identity[i]] = now
            self.arrived.add(self.identity[i])

    def survivor(self, i: int, sha: str, candidate: tuple) -> tuple[str, Path, tuple]:
        """A copy the plan allowed to vouch for row i's removal, found where the plan put
        it and read just now with the group's SHA-256; or Unsure, saying why none is."""
        reasons = []
        for k, ident, final in self.keepers[i]:
            name = self.rows[k]["path"]
            try:
                moving = self.act[k] in MOVES and k not in self.refused
                if moving and ident not in self.arrived:
                    raise Unsure(f"{name} wasn't moved as planned; preview again")
                path = self.where_now[ident]
                if path == self.root / final:  # read where it's judged: in place, or moved
                    _regular(self.root, path, final)
                else:  # a preview: read where it is now; judged by the plan where it's going
                    _file(path, name)
                if _identity(path) != ident:
                    raise Unsure(f"a different file is at {final} now than {name} was")
                if ident == candidate[:2]:
                    raise Unsure(f"{name} is the same file as {self.rows[i]['path']}")
                digest, snap = _read(path, final)
                if digest != sha:
                    raise Unsure(f"{final} doesn't match the group's SHA-256 now")
                return final, path, snap
            except Unsure as e:
                reasons.append(str(e))
        raise Unsure("no verified surviving copy: " + "; ".join(reasons))


def _remove_grouped(root, i, src, rel, plan, do, delete) -> dict:
    """Remove (or, in a preview, say it would remove) one copy in a duplicate group, which
    the plan allowed, only while a copy the plan allowed to vouch for it is verified to
    survive. The copy is read first, then its survivor; both are checked again just before
    the removal. Raises ValueError (skipped) or OSError (failed) saying why not."""
    sha = plan.sha[plan.group[i]]
    try:
        _regular(root, src, rel)
        digest, snap = _read(src, rel)
        if digest != sha:
            raise Unsure(f"{rel} doesn't match the group's SHA-256 now; check it again")
        kept, kept_path, kept_snap = plan.survivor(i, sha, snap)
    except Unsure as e:
        raise ValueError(str(e)) from None
    dest = None if delete else _inside(root, f"{QUARANTINE}/{rel}")
    if dest is not None and os.path.lexists(dest):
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
