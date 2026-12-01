"""apply: carry out the decisions someone made in a CSV, carefully.

Reads a CSV with `path` and `action` columns (duplicates.csv after review, or any sheet you
make) and, for each row: `remove` moves the file into a quarantine folder (`_removed/` at
the top of the folder, keeping its path) unless you pass --delete; `move` and `rename` take
it to `target`; `keep` or blank does nothing.

Nothing happens without --do: by default it prints what it would do. Every action is
checked first (the file is there; its SHA-256 still matches the inventory, if the CSV
has one; a removal never takes the last copy of a duplicate group), and written to a log
CSV, so the weeding can be shown and, from quarantine, undone.
"""

import hashlib
import shutil
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from backlog_kit import csvio
from backlog_kit.inventory import QUARANTINE

LOG_FIELDS = ["when", "action", "path", "target", "result", "detail"]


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


def run(root, decisions, log_path, do=False, delete=False, log=print) -> dict:
    root = Path(root).resolve()
    rows = csvio.read(decisions)
    if rows and ("path" not in rows[0] or "action" not in rows[0]):
        raise SystemExit("the CSV needs `path` and `action` columns")
    # Duplicate groups: never remove every copy.
    kept_in_group: dict[str, int] = {}
    for r in rows:
        if r.get("group") and (r.get("action") or "").strip().lower() != "remove":
            kept_in_group[r["group"]] = kept_in_group.get(r["group"], 0) + 1
    done = {"done": 0, "would do": 0, "skipped": 0, "failed": 0}
    records = []
    for r in rows:
        action = (r.get("action") or "").strip().lower()
        if action in ("", "keep"):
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
            if action not in ("remove", "move", "rename"):
                raise ValueError(f"unknown action {action!r} (keep, remove, move or rename)")
            if r.get("group") and action == "remove" and not kept_in_group.get(r["group"]):
                raise ValueError(f"every copy in duplicate group {r['group']} is marked remove")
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
