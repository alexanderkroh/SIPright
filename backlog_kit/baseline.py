"""baseline: the state a batch started from, and every change since, accounted for.

A baseline is a frozen inventory: every file's path, size, SHA-256 and properties, with when
it was set, by whom, and a note ("as received from the digitization team"). It's kept beside
the other results (baseline.csv, with baseline.json saying when and why) and never edited;
setting a new one archives the old one in baselines/ and needs a reason. Setting it is
recorded in the history ("message digest calculation", with baseline.csv's own checksum).

Comparing a later inventory with it finds every difference: files changed (same path, new
checksum), renamed or moved (the same checksum at a new path), removed and added. Each is
then matched to the history: a change is accounted for when an event since the baseline
explains it, made and checked by backlog-kit ("verified"), described by a person
("reported"), or seen and recorded without a description ("observed"). Changes with no
event are unrecorded: the ones to describe before submitting.

A file whose checksum changed when no one touched it is also how corruption shows up, so a
full verification (every file read again, not trusting sizes and dates) is recorded as a
"fixity check".
"""

import getpass
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from backlog_kit import csvio, inventory
from backlog_kit.fixes import _append, _event, sha256

BASELINE, META, ARCHIVE = "baseline.csv", "baseline.json", "baselines"
WATCHED = [
    "dpi",
    "bit_depth",
    "color_mode",
    "icc_profile",
    "compression",
    "images_in_file",
    "width",
    "height",
    "format_name",
    "video_codec",
    "pixel_format",
    "audio_codec",
    "sample_rate",
    "bit_rate",
    "bwf",
]
# What a person most likely did, by what changed; one of PREMIS's event types.
SUGGESTED = {
    "changed": "modification",
    "renamed": "filename change",
    "removed": "deletion",
    "added": "creation",
}
MANUAL_TYPES = [
    "capture",
    "modification",
    "migration",
    "normalization",
    "filename change",
    "creation",
    "deletion",
    "metadata modification",
]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load(out_dir) -> tuple[list[dict], dict] | tuple[None, None]:
    out_dir = Path(out_dir)
    if not (out_dir / BASELINE).is_file():
        return None, None
    meta = {}
    if (out_dir / META).is_file():
        meta = json.loads((out_dir / META).read_text(encoding="utf-8"))
    return csvio.read(out_dir / BASELINE), meta


def establish(
    inventory_csv, out_dir, note="", reason="", who=None, history=None, log=print
) -> dict:
    """Freeze this inventory as the batch's baseline."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _, old = load(out_dir)
    if old is not None:
        if not reason.strip():
            raise ValueError("Say why you're setting a new baseline; the old one is kept.")
        stamp = (old.get("set_at") or now()).replace(":", "").replace("+0000", "Z")
        (out_dir / ARCHIVE).mkdir(exist_ok=True)
        shutil.move(out_dir / BASELINE, out_dir / ARCHIVE / f"baseline-{stamp}.csv")
        if (out_dir / META).is_file():
            shutil.move(out_dir / META, out_dir / ARCHIVE / f"baseline-{stamp}.json")
    rows = csvio.read(inventory_csv)
    csvio.write(out_dir / BASELINE, rows, inventory.FIELDS)
    meta = {
        "set_at": now(),
        "set_by": who or getpass.getuser(),
        "note": note.strip(),
        "reason": reason.strip(),
        "files": len(rows),
        "bytes": sum(int(r.get("size") or 0) for r in rows),
        "sha256": sha256(out_dir / BASELINE),
        "verified_at": "",
    }
    meta["verified_at"] = meta["set_at"]
    (out_dir / META).write_text(json.dumps(meta, indent=2), encoding="utf-8")
    detail = (
        f"Baseline set: {meta['files']:,} files, {meta['bytes'] / 1e9:.2f} GB"
        f"{'; ' + meta['note'] if meta['note'] else ''}"
        f"{'; new baseline because ' + meta['reason'] if meta['reason'] else ''}"
    )
    _append(
        Path(history or out_dir / "history.csv"),
        [
            _event(
                "message digest calculation",
                "",
                BASELINE,
                "",
                meta["sha256"],
                "backlog-kit",
                meta["set_by"],
                "success",
                detail,
            ),
        ],
    )
    log(detail)
    return meta


def _props(before: dict, after: dict) -> list[str]:
    out = []
    for f in WATCHED:
        a, b = (before.get(f) or "").strip(), (after.get(f) or "").strip()
        if a != b:
            out.append(f"{f.replace('_', ' ')} {a or '(none)'} → {b or '(none)'}")
    return out


def compare(base: list[dict], current: list[dict]) -> list[dict]:
    """Every difference between the baseline and now."""
    was = {r["path"]: r for r in base}
    now_ = {r["path"]: r for r in current}
    new_by_sha: dict[str, list[str]] = {}
    for p, r in now_.items():
        if p not in was and r.get("sha256"):
            new_by_sha.setdefault(r["sha256"], []).append(p)
    changes, moved_to = [], set()
    for p, b in sorted(was.items()):
        c = now_.get(p)
        if c is not None:
            if b.get("sha256") and c.get("sha256") and b["sha256"] != c["sha256"]:
                changes.append(
                    {
                        "kind": "changed",
                        "path": p,
                        "new_path": p,
                        "sha256": b["sha256"],
                        "new_sha256": c["sha256"],
                        "observed": _props(b, c),
                    }
                )
            continue
        candidates = [q for q in new_by_sha.get(b.get("sha256") or "", []) if q not in moved_to]
        if candidates:
            q = candidates[0]
            moved_to.add(q)
            changes.append(
                {
                    "kind": "renamed",
                    "path": p,
                    "new_path": q,
                    "sha256": b["sha256"],
                    "new_sha256": b["sha256"],
                    "observed": [],
                }
            )
        else:
            changes.append(
                {
                    "kind": "removed",
                    "path": p,
                    "new_path": "",
                    "sha256": b.get("sha256", ""),
                    "new_sha256": "",
                    "observed": [],
                }
            )
    for q, c in sorted(now_.items()):
        if q not in was and q not in moved_to:
            changes.append(
                {
                    "kind": "added",
                    "path": "",
                    "new_path": q,
                    "sha256": "",
                    "new_sha256": c.get("sha256", ""),
                    "observed": [],
                }
            )
    for n, ch in enumerate(changes, 1):
        ch["id"] = str(n)
        ch["suggested"] = SUGGESTED[ch["kind"]]
    return changes


def _basis(e: dict) -> str:
    return e.get("basis") or "verified"  # events from before the column were backlog-kit's own


RANK = {"verified": 0, "reported": 1, "observed": 2}


def account(changes: list[dict], history: list[dict], since: str) -> list[dict]:
    """Match each change to the events that explain it (since the baseline was set).

    A file as it is now is explained by an event that left it there with that checksum
    (new_path and new_sha256), following renames back; a file that's gone, by an event that
    took it from its path (renamed, rewrapped, set aside, deleted)."""
    events = [
        e
        for e in history
        if (e.get("when") or "") >= since and e.get("outcome") in ("success", "observed")
    ]

    def arrived(path, sha):
        return [e for e in events if e.get("new_path") == path and e.get("new_sha256") == sha]

    def left(path):
        return [e for e in events if e.get("path") == path and e.get("new_path") != path]

    for ch in changes:
        if ch["kind"] in ("changed", "added"):
            found = arrived(ch["new_path"], ch["new_sha256"])
        elif ch["kind"] == "removed":
            found = left(ch["path"])
        else:  # renamed: what put it at its new name (the last of a chain), or took it away
            found = arrived(ch["new_path"], ch["new_sha256"]) or left(ch["path"])
        found = sorted(found, key=lambda e: RANK.get(_basis(e), 9))
        ch["status"] = _basis(found[0]) if found else "unrecorded"
        ch["events"] = [e["event"] for e in found]
        ch["explained_by"] = found[0].get("detail", "") if found else ""
    return changes


def reconcile(out_dir, inventory_csv, history=None, issues=None) -> dict | None:
    """The baseline, every change since, and whether each is accounted for."""
    base, meta = load(out_dir)
    if base is None:
        return None
    current = csvio.read(inventory_csv)
    history_rows = csvio.read(history) if history and Path(history).is_file() else []
    changes = account(compare(base, current), history_rows, meta.get("set_at", ""))
    problems: dict[str, list[str]] = {}
    for i in issues or []:
        problems.setdefault(i["path"], []).append(i.get("why") or i["rule"])
    for ch in changes:
        if ch["new_path"]:
            ch["now"] = "; ".join(problems.get(ch["new_path"], [])) or "no problems"
    counts = {
        s: sum(1 for c in changes if c["status"] == s)
        for s in ("verified", "reported", "observed", "unrecorded")
    }
    return {"meta": meta, "changes": changes, "counts": counts, "total": len(changes)}


CHANGE_FIELDS = [
    "id",
    "kind",
    "path",
    "new_path",
    "status",
    "observed",
    "now",
    "sha256",
    "new_sha256",
    "type",
    "description",
    "program",
]


def write_changes(result: dict, out) -> int:
    """The changes since the baseline as a CSV: describe the unrecorded ones in its type,
    description and program columns, then give it to ``record``."""
    rows = [
        {
            **c,
            "observed": "; ".join(c.get("observed") or []),
            "type": c["suggested"] if c["status"] == "unrecorded" else "",
        }
        for c in result["changes"]
    ]
    return csvio.write(out, rows, CHANGE_FIELDS)


def record(changes: list[dict], history, who=None) -> int:
    """Changes a person made, into the history: with a description, as reported; without,
    as observed, so nothing that changed goes unrecorded."""
    who = who or getpass.getuser()
    events = []
    for ch in changes:
        said = (ch.get("description") or "").strip()
        seen = (
            "; ".join(ch.get("observed") or [])
            if isinstance(ch.get("observed"), list)
            else (ch.get("observed") or "")
        )
        kind = ch["kind"]
        observation = {
            "changed": "the file's contents changed (new SHA-256)",
            "renamed": f"the same file, now at {ch.get('new_path')}",
            "removed": "the file is no longer in the batch",
            "added": "a file not in the baseline",
        }[kind]
        if seen:
            observation += f"; {seen}"
        if ch.get("now"):
            observation += f"; checked now: {ch['now']}"
        type_ = ch.get("type") or SUGGESTED[kind]
        if said:
            events.append(
                _event(
                    type_,
                    ch.get("path", ""),
                    ch.get("new_path", ""),
                    ch.get("sha256", ""),
                    ch.get("new_sha256", ""),
                    (ch.get("program") or "").strip() or "not given",
                    who,
                    "success",
                    f"Reported: {said}. Observed: {observation}.",
                    "reported",
                )
            )
        else:
            events.append(
                _event(
                    SUGGESTED[kind],
                    ch.get("path", ""),
                    ch.get("new_path", ""),
                    ch.get("sha256", ""),
                    ch.get("new_sha256", ""),
                    "backlog-kit (comparison with the baseline)",
                    who,
                    "observed",
                    f"Observed, not described: {observation}.",
                    "observed",
                )
            )
    _append(Path(history), events)
    return len(events)


def verified(out_dir, result: dict, history=None, who=None) -> None:
    """A full verification against the baseline, into the history as a fixity check."""
    out_dir = Path(out_dir)
    base, meta = load(out_dir)
    if base is None:
        return
    unchanged = meta["files"] - sum(1 for c in result["changes"] if c["path"])
    unrecorded = result["counts"]["unrecorded"]
    detail = (
        f"Every file read again and compared with the baseline of {meta['set_at']}: "
        f"{unchanged:,} unchanged, {result['total']:,} change"
        f"{'s' if result['total'] != 1 else ''} since"
        f"{f', {unrecorded} not recorded' if unrecorded else ', all accounted for'}"
    )
    _append(
        Path(history or out_dir / "history.csv"),
        [
            _event(
                "fixity check",
                "",
                "",
                meta["sha256"],
                "",
                "backlog-kit",
                who or getpass.getuser(),
                "success" if not unrecorded else "changes not recorded",
                detail,
            ),
        ],
    )
    meta["verified_at"] = now()
    (out_dir / META).write_text(json.dumps(meta, indent=2), encoding="utf-8")
