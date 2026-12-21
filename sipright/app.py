"""app: the steps in a page in your browser, for people who'd rather not use a terminal.

    sipright app [--port 8765] [--no-browser]

A small web server on your own computer (it answers only to this computer, never the
network), using nothing outside Python's standard library. Pick a batch folder and its
metadata sheet; it runs inventory, check, dupes and match, and shows what to fix. Then it can
package the batch. Every file it writes is the same CSV or package the command line writes,
in an output folder you choose, so the two can be used together.

The page and the server share a secret made fresh each time the app starts; requests without
it, or addressed to any host but this computer, are refused.
"""

import getpass
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from sipright import (
    __version__,
    baseline,
    check,
    csvio,
    dupes,
    fixes,
    inventory,
    match,
    materials,
    package,
    producers,
    profiles,
    resolve,
    submission,
)

HERE = Path(__file__).resolve().parent
LIMIT = 20_000  # rows sent to the page per table; the CSV has the rest
SHEETS = {".csv", ".xlsx", ".xlsm"}
CONFIGS = {".yaml", ".yml"}


def home_dir() -> Path:
    """Where results go unless you choose: ~/sipright, or ~/backlog-kit while that's the one
    there (from before the rename), so earlier batches keep their baselines and profiles."""
    new, old = Path.home() / "sipright", Path.home() / "backlog-kit"
    return old if old.is_dir() and not new.exists() else new


def default_profile() -> profiles.Profile | None:
    """The profile chosen to begin with: the built-in MEAP example, or the first there is."""
    found = profiles.available()
    return next((p for p in found if p.builtin and p.id == "meap"), found[0] if found else None)


class Job:
    def __init__(self, kind: str):
        self.id = secrets.token_hex(6)
        self.kind = kind
        self.status = "running"
        self.lines: list[str] = []
        self.result: dict | None = None
        self.error = ""
        self.started = time.time()

    def log(self, *parts):
        self.lines.append(" ".join(str(p) for p in parts))
        del self.lines[:-400]  # the newest lines are what the page shows

    def view(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "log": self.lines[-60:],
            "seconds": round(time.time() - self.started),
            "error": self.error,
            "result": self.result if self.status == "done" else None,
        }


def _rows(path: Path, limit: int = LIMIT) -> tuple[list[dict], int]:
    if not path.is_file():
        return [], 0
    rows = csvio.read(path)
    return rows[:limit], len(rows)


def run_check(job: Job, folder: str, out: str, spec: str = "", sheet: str = "",
              map_path: str = "", full: bool = False, profile: str = "", producer: str = "",
              reviewer: str = "", origin: str = ""):  # fmt: skip
    """inventory, check, dupes and (with a sheet) match, into the output folder; and the batch
    against its baseline (set at the first check). ``full`` reads every file again rather than
    reusing checksums of files whose size and date haven't changed.

    With a profile, the first check pins it to the batch, and every later step uses the pinned
    copy, whatever is chosen then; a different choice is reported, and switched to only on
    request (run_profile). Without one, the spec and map files given are used as they are."""
    root, out_dir = Path(folder).expanduser(), Path(out).expanduser()
    if not root.is_dir():
        raise ValueError(f"There's no folder at {root}")
    chosen = profiles.find(profile) if profile else None
    if producer:
        producers.get(producer)  # an unknown or retired ID is refused before any work
    out_dir.mkdir(parents=True, exist_ok=True)
    earlier = submission.read(out_dir).get("folder")
    if earlier and Path(earlier) != root.resolve():  # one results folder, one submission
        raise ValueError(f"{out_dir} already holds the results for {earlier}. Choose another "
                         "folder to save these results in.")  # fmt: skip
    who = reviewer or submission.read(out_dir).get("reviewer") or None  # named in the history
    if chosen is not None and profiles.pinned(out_dir)[0] is None:
        job.log("Pinning the profile to this batch:", chosen.label())
        profiles.pin(chosen, out_dir, history=out_dir / "history.csv", who=who, log=job.log)
    spec, map_path = profiles.rules(out_dir, spec, map_path)
    if not spec:
        raise ValueError("Choose a profile, or a spec file, to check the batch against.")
    if not Path(spec).expanduser().is_file():
        raise ValueError(f"There's no spec at {spec}")
    inv = out_dir / "inventory.csv"
    previous = inv if inv.is_file() and not full else None
    if previous:  # checksums of unchanged files are reused, so a second check is quick
        previous = out_dir / "inventory.previous.csv"
        inv.replace(previous)
    job.log("Reading every file again" if full else "Taking an inventory of", root)
    files = inventory.run(root, inv, previous=previous, md5=True, log=job.log)
    job.log("Checking against", Path(spec).name)
    (out_dir / "materials.csv").unlink(missing_ok=True)  # only a spec with materials writes it
    if not sheet:  # without a sheet nothing is matched: an earlier match no longer applies
        (out_dir / "orphans.csv").unlink(missing_ok=True)
    counts = check.run(inv, Path(spec).expanduser(), out_dir / "issues.csv", log=job.log,
                       metadata=Path(sheet).expanduser() if sheet else None,
                       map_path=Path(map_path).expanduser() if map_path else None)  # fmt: skip
    severities: dict[str, int] = {}
    for (severity, _rule), n in counts.items():
        severities[severity] = severities.get(severity, 0) + n
    job.log("Looking for duplicates")
    groups = dupes.run(inv, out_dir / "duplicates.csv", log=job.log)
    orphans = None
    if sheet:
        job.log("Comparing with", Path(sheet).name)
        orphans = match.run(inv, Path(sheet).expanduser(), out=out_dir / "orphans.csv",
                            map_path=Path(map_path).expanduser() if map_path else None,
                            column=None if map_path else "File Name", log=job.log)  # fmt: skip
    history = out_dir / "history.csv"
    if baseline.load(out_dir)[0] is None:
        job.log("Setting the baseline: the batch as it is now")
        baseline.establish(inv, out_dir, note="set automatically at the first check",
                           history=history, who=who, log=job.log)  # fmt: skip
    state = baseline.reconcile(out_dir, inv, history, csvio.read(out_dir / "issues.csv"))
    if full:
        baseline.verified(out_dir, state, history, who=who)
        state["meta"] = baseline.load(out_dir)[1]
    # The submission's record, the fixes that could be made, and its outstanding issues.
    submission.update(out_dir, producer=producer or None, reviewer=reviewer or None,
                      origin=origin or None, folder=str(root.resolve()),
                      sheet=str(Path(sheet).expanduser().resolve()) if sheet else "",
                      map=str(Path(map_path).expanduser().resolve()) if map_path else "",
                      checked_at=submission.now())  # fmt: skip
    fixes.propose(inv, Path(spec).expanduser(), out_dir / "fixes.csv",
                  sheet=Path(sheet).expanduser() if sheet else None,
                  map_path=Path(map_path).expanduser() if map_path else None,
                  log=lambda *_: None)  # fmt: skip
    resolve.run(out_dir, Path(spec).expanduser(), log=job.log)
    inv_rows = csvio.read(inv)
    kinds: dict[str, dict] = {}
    for r in inv_rows:
        k = kinds.setdefault(r.get("kind") or "other", {"files": 0, "bytes": 0})
        k["files"] += 1
        k["bytes"] += int(r.get("size") or 0)
    issues, n_issues = _rows(out_dir / "issues.csv")
    dup_rows, n_dups = _rows(out_dir / "duplicates.csv")
    orphan_rows, n_orphans = _rows(out_dir / "orphans.csv") if sheet else ([], 0)
    mats = {r["path"]: r for r in csvio.read(out_dir / "materials.csv")} \
        if (out_dir / "materials.csv").is_file() else {}  # fmt: skip
    details = {r["path"]: {**r, **{k: v for k, v in mats.get(r["path"], {}).items()
                                   if k != "path"}}
               for r in inv_rows if r["path"] in {i["path"] for i in issues}}  # fmt: skip
    return {
        "folder": str(root.resolve()),
        "out": str(out_dir.resolve()),
        "files": files,
        "kinds": kinds,
        "severities": severities,
        "issues": issues,
        "issues_total": n_issues,
        "details": details,
        "duplicate_groups": groups,
        "duplicates": dup_rows,
        "duplicates_total": n_dups,
        "matched": sheet != "",
        "orphan_counts": orphans or {},
        "orphans": orphan_rows,
        "orphans_total": n_orphans,
        "history": _rows(out_dir / "history.csv")[0],
        "baseline": state,
        "full": full,
        "profile": profiles.status(out_dir),
        "chosen": chosen.view() if chosen else None,
        "rules": {"spec": str(spec), "map": str(map_path)},
        "guided": guided(out_dir),
        "materials": materials.summary(
            {
                p: {"material": m["material"], "label": m["label"], "source": m["source"]}
                for p, m in mats.items()
            }
        ),
    }


def _who(out_dir) -> str | None:
    """The submission's reviewer, named in the history for what's done here; else the login."""
    return submission.read(out_dir).get("reviewer") or None


def guided(out_dir) -> dict:
    """The submission as the guided screens show it: its record, its issues by resolution,
    its digital objects (ready, on hold, or with a problem), and its decision record."""
    out_dir = Path(out_dir)
    rec = submission.read(out_dir)
    notices: list[str] = []
    rows = resolve.gather(out_dir, resolve.spec_for(out_dir), notices=notices)
    found = resolve.issues(rows)
    by_issue: dict[str, list[dict]] = {}
    for r in rows:
        by_issue.setdefault(r["issue"], []).append(r)
    issues = []
    for iid, it in found.items():
        mine = by_issue[iid]
        issues.append({**it, "why": mine[0]["why"], "recommended": mine[0]["recommended"],
                       "rows": mine, "requested": any(r["status"] == "requested" for r in mine),
                       "closed_as": "" if it["open"] else mine[-1]["status"]})  # fmt: skip
    fix_files = {(f, i["rule"]) for i in issues if i["resolution"] == "fix" for f in i["open"]}
    fix_ids: list[str] = []
    if fix_files and (out_dir / "fixes.csv").is_file():
        fix_for = resolve._fixes(out_dir, csvio.read(out_dir / "issues.csv"))
        have = fixes.tools()
        safe = {
            f["id"]
            for (path, rule), f in fix_for.items()
            if (path, rule) in fix_files
            and (f["status"] == "ready"
                 or (f["status"] == "needs a tool" and have.get(f.get("tool") or "")))
        }  # fmt: skip
        fix_ids = sorted(safe, key=int)
    hold = resolve.hold(rows)
    objs: list[dict] = []
    map_path = rec.get("map") or profiles.rules(out_dir, "", "")[1]
    if rec.get("sheet") and map_path and rec.get("folder"):
        try:
            objs = package.objects(rec["folder"], rec["sheet"], map_path, hold)
        except (OSError, ValueError, KeyError) as e:
            objs = [{"object_id": "", "status": "problem", "problem": str(e), "files": [],
                     "issues": []}]  # fmt: skip
    inv = csvio.read(out_dir / "inventory.csv") if (out_dir / "inventory.csv").is_file() else []
    open_files = {r["file"] for r in rows if r["status"] in resolve.OPEN}
    who = None
    if rec.get("producer"):
        try:
            who = producers.get(rec["producer"])
        except ValueError:
            who = {"id": rec["producer"], "name": rec["producer"]}
    pinned = profiles.status(out_dir)
    req = out_dir / "request.md"
    # Packaged objects, as recorded at each packaging; and objects' statuses with it.
    done = rec.get("packaged") or {}
    failed = rec.get("package_failed") or {}
    for o in objs:
        o["packaged"] = done.get(o["object_id"])
        o["package_failed"] = failed.get(o["object_id"])  # the last attempt, if it failed
    # Advice: warnings, which hold nothing, grouped by rule.
    found_rows = csvio.read(out_dir / "issues.csv") if (out_dir / "issues.csv").is_file() else []
    advice: dict[tuple, dict] = {}
    for r in found_rows:
        if r.get("severity") == "warning":
            a = advice.setdefault((r["rule"], r.get("why", "")), {"rule": r["rule"],
                                  "why": r.get("why", ""), "expected": r.get("expected", ""),
                                  "files": []})  # fmt: skip
            a["files"].append({"file": r["path"], "found": r.get("found", "")})
    # What was read from each file an issue or advice names, for a closer look.
    named = {r["file"] for r in rows} | {f["file"] for a in advice.values() for f in a["files"]}
    keep = ("kind", "format_name", "puid", "extension", "size", "dpi", "bit_depth",
            "color_mode", "icc_profile", "compression", "images_in_file", "duration",
            "video_codec", "pixel_format", "audio_codec", "sample_rate", "bit_rate", "bwf",
            "sha256")  # fmt: skip
    details = {r["path"]: {k: r[k] for k in keep if r.get(k)} for r in inv if r["path"] in named}
    # Integrity: the submission against its baseline.
    state = None
    if inv:
        state = baseline.reconcile(out_dir, out_dir / "inventory.csv", out_dir / "history.csv",
                                   found_rows)  # fmt: skip
    integrity = None
    if state is not None:
        integrity = {"meta": state["meta"], "counts": state["counts"], "total": state["total"],
                     "unrecorded": [c for c in state["changes"] if c["status"] == "unrecorded"],
                     "overwritten": sum(1 for c in state["changes"] if c["kind"] == "overwritten"
                                        and c["status"] == "unrecorded")}  # fmt: skip
    # Fixes that need a tool that isn't installed: what to install, and the command.
    have = fixes.tools()
    proposed = csvio.read(out_dir / "fixes.csv") if (out_dir / "fixes.csv").is_file() else []
    missing = [
        {"file": f["path"], "tool": f.get("tool", ""), "command": f.get("command", ""),
         "why": f.get("why", "")}
        for f in proposed
        if f["status"] == "needs a tool" and not have.get(f.get("tool") or "")
    ]  # fmt: skip
    return {
        "out": str(out_dir),
        "record": rec,
        "producer": who,
        "standard": f"{pinned['name']}, version {pinned['version']}" if pinned else "",
        "profile": pinned,
        "issues": issues,
        "notices": notices,
        "fix_ids": fix_ids,
        "needs_tool": missing,
        "advice": list(advice.values()),
        "details": details,
        "integrity": integrity,
        "objects": objs,
        "files": len(inv),
        "files_ok": sum(1 for r in inv if r["path"] not in open_files),
        "decisions": submission.decisions(out_dir),
        "history": _rows(out_dir / "history.csv")[0],
        "request": req.read_text(encoding="utf-8") if req.is_file() else "",
        "reviewer": submission.reviewer(out_dir),
        "tools": {k: bool(v) for k, v in have.items()},
    }


def submissions() -> list[dict]:
    """Submissions in progress: results folders in the app's own folder with a record."""
    base, found = home_dir(), []
    if not base.is_dir():
        return found
    for d in sorted(base.iterdir()):
        rec = submission.read(d) if d.is_dir() else {}
        if not rec.get("folder"):
            continue
        name = rec.get("producer", "")
        if name in (known := producers.load()):
            name = known[name].get("name", name)
        pinned = profiles.status(d)
        found.append({"name": d.name, "out": str(d), "producer": name,
                      "standard": f"{pinned['name']}, version {pinned['version']}"
                      if pinned else "",
                      "status": rec.get("status", ""), "folder": rec.get("folder", ""),
                      "sheet": rec.get("sheet", ""), "reviewer": rec.get("reviewer", ""),
                      "checked_at": rec.get("checked_at", ""),
                      "packaged": len(rec.get("packaged") or {})})  # fmt: skip
    return sorted(found, key=lambda x: x["checked_at"], reverse=True)


def decide(body: dict) -> dict:
    """A decision about an issue, from the page; the guided view after it."""
    out_dir = Path(body.get("out", "")).expanduser()
    action, issue = body.get("action"), body.get("issue", "")
    reason, files = body.get("reason", ""), body.get("files") or ()
    if action == "recommended":
        resolve.decide(out_dir, issue, recommended=True, files=files, reason=reason)
    elif action == "accept":
        resolve.decide(out_dir, issue, accept=True, files=files, reason=reason)
    elif action == "resolution":
        resolve.decide(out_dir, issue, as_=body.get("resolution"), files=files, reason=reason)
    elif action == "split":
        resolve.decide(out_dir, issue, split=files, reason=reason)
    else:
        raise ValueError("A decision is recommended, accept, resolution or split.")
    resolve.run(out_dir, log=lambda *_: None)
    return guided(out_dir)


def request(body: dict) -> dict:
    """The request to the producer: drafted, saved as edited, marked sent, or a reminder set.
    The app never sends it: that's done in the reviewer's own email."""
    out_dir = Path(body.get("out", "")).expanduser()

    def quiet(*_):
        pass

    action = body.get("action")
    if action == "draft":
        resolve.request(out_dir, log=quiet)
    elif action in ("save", "sent"):
        text = body.get("text", "")
        if text.strip():
            (out_dir / "request.md").write_text(text, encoding="utf-8")
        if action == "sent" and not resolve.mark_sent(out_dir, log=quiet):
            raise ValueError("There are no open requests to the content producer.")
    elif action == "remind":
        resolve._date(body.get("remind_on") or "")
        submission.update(out_dir, remind_on=body["remind_on"])
    else:
        raise ValueError("A request is drafted, saved, sent or given a reminder.")
    resolve.run(out_dir, log=quiet)
    return guided(out_dir)


def run_package(job: Job, folder: str, out: str, sheet: str, map_path: str, form: str = "zips",
                base_url: str = "", override: str = ""):  # fmt: skip
    _, map_path = profiles.rules(Path(out).expanduser(), "", map_path)
    if not map_path:
        raise ValueError("Packaging needs a column map: this batch's profile has none.")
    results = Path(out).expanduser()
    where = {"zips": "packages", "manifests": "manifests", "archivematica": "transfers"}
    out_dir = results / where.get(form, "packages")
    inv = results / "inventory.csv"
    hold = None
    if (results / "outstanding.csv").is_file():  # objects with open issues wait
        hold = resolve.hold(resolve.gather(results, resolve.spec_for(results)))
    result = package.run(
        Path(folder).expanduser(), Path(sheet).expanduser(), Path(map_path).expanduser(),
        out_dir, inventory=inv if inv.is_file() else None, base_url=base_url or None,
        log=job.log, form=form, hold=hold, override=override,
    )  # fmt: skip
    for o in result.get("overridden", []):
        for issue in o["issues"]:
            submission.decide(results, issue, "override", reason=override,
                              detail=f"packaged {o['object']}")  # fmt: skip
    rows, total = _rows(out_dir / "packages.csv")
    if (results / submission.RECORD).is_file():  # which objects are packaged, and when
        rec = submission.read(results)
        done = rec.get("packaged") or {}
        failed = rec.get("package_failed") or {}
        when = submission.now()
        tried = set(result.get("failed", []))
        for row in csvio.read(out_dir / "packages.csv"):
            oid = row["object_id"]
            if row.get("package"):
                done[oid] = {"when": when, "form": form, "package": row["package"],
                             "folder": str(out_dir.resolve())}  # fmt: skip
                failed.pop(oid, None)
            elif oid in tried:
                # Its export failed: not packaged now, whatever an earlier run made. The
                # earlier packaging is kept with the failure, as its history.
                earlier = done.pop(oid, None) or (failed.get(oid) or {}).get("earlier")
                failed[oid] = {"when": when, "form": form, "problem": row.get("problem", ""),
                               "folder": str(out_dir.resolve()), "earlier": earlier}  # fmt: skip
        submission.update(results, packaged=done, package_failed=failed)
    view = guided(results) if hold is not None else None
    return {**result, "out": str(out_dir.resolve()), "packages": rows, "total": total,
            "guided": view}  # fmt: skip


def run_fixes(job: Job, folder: str, out: str, spec: str, sheet: str = "", map_path: str = ""):
    """What can be fixed, from the last check's inventory."""
    out_dir = Path(out).expanduser()
    spec, map_path = profiles.rules(out_dir, spec, map_path)
    inv = out_dir / "inventory.csv"
    if not inv.is_file():
        raise ValueError("Check the batch first; fixes are worked out from what it found.")
    found = fixes.propose(inv, Path(spec).expanduser(), out_dir / "fixes.csv",
                          sheet=Path(sheet).expanduser() if sheet else None,
                          map_path=Path(map_path).expanduser() if map_path else None,
                          log=job.log)  # fmt: skip
    return {"fixes": found, "tools": {k: bool(v) for k, v in fixes.tools().items()}}


def run_apply(job: Job, folder: str, out: str, spec: str, ids: list, sheet: str = "",
              map_path: str = ""):  # fmt: skip
    """The approved fixes, then the batch checked again."""
    out_dir = Path(out).expanduser()
    spec, map_path = profiles.rules(out_dir, spec, map_path)
    if not ids:
        raise ValueError("Choose at least one fix to apply.")
    done = fixes.apply(Path(folder).expanduser(), out_dir / "fixes.csv", out_dir / "history.csv",
                       do=True, ids=[str(i) for i in ids],
                       sheet=Path(sheet).expanduser() if sheet else None,
                       map_path=Path(map_path).expanduser() if map_path else None,
                       out_dir=out_dir, approved_by=_who(out_dir), log=job.log)  # fmt: skip
    job.log("Checking the batch again")
    again = run_check(job, folder, out, spec, done["sheet"] or sheet, map_path)
    return {"applied": {k: v for k, v in done.items() if k != "renamed"}, "check": again}


def run_record(job: Job, folder: str, out: str, spec: str, changes: list, sheet: str = "",
               map_path: str = ""):  # fmt: skip
    """Changes made by hand, described (or not), into the history; then the batch again."""
    out_dir = Path(out).expanduser()
    inv = out_dir / "inventory.csv"
    state = baseline.reconcile(out_dir, inv, out_dir / "history.csv",
                               csvio.read(out_dir / "issues.csv"))  # fmt: skip
    if state is None:
        raise ValueError("There's no baseline yet: check the batch first.")
    said = {str(c.get("id")): c for c in changes}
    chosen = []
    for ch in state["changes"]:
        if ch["status"] == "unrecorded" and ch["id"] in said:
            c = said[ch["id"]]
            chosen.append({**ch, "type": c.get("type") or ch["suggested"],
                           "description": c.get("description", ""),
                           "program": c.get("program", "")})  # fmt: skip
    n = baseline.record(chosen, out_dir / "history.csv", who=_who(out_dir))
    job.log(f"{n} change{'s' if n != 1 else ''} recorded")
    return run_check(job, folder, out, spec, sheet, map_path)


def run_baseline(job: Job, folder: str, out: str, spec: str, reason: str, note: str = "",
                 sheet: str = "", map_path: str = ""):  # fmt: skip
    """A new baseline from the batch as it is now, for a reason; then the batch again."""
    out_dir = Path(out).expanduser()
    if not (out_dir / "inventory.csv").is_file():
        raise ValueError("Check the batch first.")
    baseline.establish(out_dir / "inventory.csv", out_dir, note=note, reason=reason,
                       history=out_dir / "history.csv", who=_who(out_dir), log=job.log)  # fmt: skip
    return run_check(job, folder, out, spec, sheet, map_path)


def run_replace(job: Job, folder: str, out: str, spec: str, path: str, new_file: str,
                description: str, target: str = "", type: str = "capture", program: str = "",
                sheet: str = "", map_path: str = ""):  # fmt: skip
    """A file replaced by a new one (a rescan, say), recorded; then the batch again."""
    out_dir = Path(out).expanduser()
    spec, map_path = profiles.rules(out_dir, spec, map_path)
    done = fixes.replace(Path(folder).expanduser(), path, new_file, out_dir / "history.csv",
                         target=target, type_=type, description=description, program=program,
                         sheet=Path(sheet).expanduser() if sheet else None,
                         map_path=Path(map_path).expanduser() if map_path else None,
                         out_dir=out_dir, approved_by=_who(out_dir), log=job.log)  # fmt: skip
    again = run_check(job, folder, out, spec, done["sheet"] or sheet, map_path)
    return {"replaced": done, "check": again}


def run_profile(job: Job, folder: str, out: str, profile: str, reason: str, sheet: str = ""):
    """The batch moved to another profile, or a newer version of its own, for a reason that's
    recorded; the old pinned copy is kept. Then the batch checked against it."""
    out_dir = Path(out).expanduser()
    if profiles.pinned(out_dir)[0] is None:
        raise ValueError("This batch has no profile yet: check it to pin one.")
    profiles.pin(profiles.find(profile), out_dir, history=out_dir / "history.csv",
                 reason=reason, who=_who(out_dir), log=job.log)  # fmt: skip
    return run_check(job, folder, out, sheet=sheet)


TASKS = {"check": run_check, "package": run_package, "fixes": run_fixes, "apply": run_apply,
         "record": run_record, "baseline": run_baseline, "replace": run_replace,
         "profile": run_profile}  # fmt: skip


def browse(path: str, want: str) -> dict:
    """A folder's sub-folders, and its files of the kind wanted (sheet, config or none)."""
    p = Path(path).expanduser() if path else Path.home()
    if p.is_file():
        p = p.parent
    while not p.exists() and p.parent != p:  # a folder not made yet: start from its parent
        p = p.parent
    p = p.resolve()
    if not p.is_dir():
        raise ValueError(f"There's no folder at {p}")
    exts = {"sheet": SHEETS, "config": CONFIGS}.get(want, set())
    every = want == "any"
    dirs, files = [], []
    try:
        entries = sorted(p.iterdir(), key=lambda e: e.name.lower())
    except PermissionError:
        raise ValueError(f"This computer won't let the app open {p}") from None
    for e in entries:
        if e.name.startswith("."):
            continue
        try:
            if e.is_dir():
                dirs.append(e.name)
            elif every or e.suffix.lower() in exts:
                files.append(e.name)
        except OSError:
            continue
    roots = []
    if os.name == "nt":
        roots = [f"{d}:\\" for d in "CDEFGHIJKLMNOPQRSTUVWXYZ" if Path(f"{d}:\\").exists()]
    elif Path("/Volumes").is_dir():
        roots = [str(v) for v in sorted(Path("/Volumes").iterdir()) if v.is_dir()]
    elif Path("/media").is_dir():
        roots = [str(v) for u in Path("/media").iterdir() if u.is_dir() for v in u.iterdir()]
    return {
        "path": str(p),
        "parent": str(p.parent) if p.parent != p else None,
        "dirs": dirs,
        "files": files,
        "sep": os.sep,
        "home": str(Path.home()),
        "drives": roots,
    }


def reveal(path: str) -> None:
    """Open a folder in the computer's file manager."""
    p = Path(path).expanduser()
    if not p.is_dir():
        raise ValueError(f"There's no folder at {p}")
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    elif os.name == "nt":
        os.startfile(str(p))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(p)])


class App:
    def __init__(self, port: int = 8765):
        self.token = secrets.token_urlsafe(24)
        self.jobs: dict[str, Job] = {}
        self.server = ThreadingHTTPServer(("127.0.0.1", port), self._handler())
        self.port = self.server.server_address[1]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?t={self.token}"

    def start(self, job: Job, task, args: dict):
        def work():
            try:
                job.result = task(job, **args)
                job.status = "done"
                job.log("Done.")
            except (ValueError, SystemExit, FileNotFoundError) as e:
                job.status, job.error = "failed", str(e)
            except Exception as e:  # shown on the page, with the details in the log
                job.status, job.error = "failed", f"Something went wrong: {e}"
                job.log(traceback.format_exc())

        self.jobs[job.id] = job
        threading.Thread(target=work, daemon=True).start()

    def defaults(self) -> dict:
        first = default_profile()
        problems: list = []
        profiles.available(problems)
        return {
            "profile_problems": [{"folder": f, "why": w} for f, w in problems],
            "version": __version__,
            "home": str(Path.home()),
            "out_base": str(home_dir()),
            "profiles": [p.view() for p in profiles.available()],
            "profile": str(first.path) if first else "",
            "profiles_dir": str(profiles.user_dir()),
            "spec": str(first.spec) if first else "",
            "reviewer": getpass.getuser(),
            "map": str(first.map) if first and first.map else "",
        }

    def _handler(self):
        app = self

        class Handler(BaseHTTPRequestHandler):
            server_version = f"sipright/{__version__}"

            def log_message(self, *args):  # keep the terminal quiet
                pass

            def _send(self, code: int, body: bytes, kind: str = "application/json"):
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(body)

            def _json(self, code: int, data):
                self._send(code, json.dumps(data).encode())

            def _allowed(self, token: str | None) -> bool:
                host = (self.headers.get("Host") or "").lower()
                local = host in (f"127.0.0.1:{app.port}", f"localhost:{app.port}")
                return local and token is not None and secrets.compare_digest(token, app.token)

            def do_GET(self):
                url = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(url.query).items()}
                if url.path == "/":
                    if not self._allowed(q.get("t")):
                        return self._send(403, b"Open the address the app printed when it "
                                               b"started.", "text/plain")  # fmt: skip
                    page = (HERE / "app.html").read_text(encoding="utf-8")
                    page = page.replace("__TOKEN__", app.token)
                    return self._send(200, page.encode(), "text/html; charset=utf-8")
                if not self._allowed(self.headers.get("X-Token")):
                    return self._json(403, {"error": "not allowed"})
                try:
                    if url.path == "/api/defaults":
                        return self._json(200, app.defaults())
                    if url.path == "/api/profiles":
                        problems: list = []
                        found = [p.view() for p in profiles.available(problems)]
                        return self._json(200, {"profiles": found, "problems": [
                            {"folder": f, "why": w} for f, w in problems]})  # fmt: skip
                    if url.path == "/api/browse":
                        return self._json(200, browse(q.get("path", ""), q.get("want", "")))
                    if url.path == "/api/producers":
                        return self._json(200, {"producers": [
                            {"id": k, **v} for k, v in sorted(producers.load().items())
                            if not v.get("retired")], "path": str(producers.path())})  # fmt: skip
                    if url.path == "/api/submissions":
                        return self._json(200, {"submissions": submissions()})
                    if url.path == "/api/guided":
                        out_dir = Path(q.get("out", "")).expanduser()
                        if not (out_dir / "issues.csv").is_file():
                            return self._json(
                                404, {"error": "That submission hasn't been checked."}
                            )
                        return self._json(200, guided(out_dir))
                    if url.path.startswith("/api/jobs/"):
                        job = app.jobs.get(url.path.rsplit("/", 1)[-1])
                        if not job:
                            return self._json(404, {"error": "no such job"})
                        return self._json(200, job.view())
                except ValueError as e:
                    return self._json(400, {"error": str(e)})
                return self._json(404, {"error": "not found"})

            def do_POST(self):
                url = urlparse(self.path)
                if not self._allowed(self.headers.get("X-Token")):
                    return self._json(403, {"error": "not allowed"})
                if "application/json" not in (self.headers.get("Content-Type") or ""):
                    return self._json(415, {"error": "send JSON"})
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    return self._json(400, {"error": "that isn't JSON"})
                try:
                    if url.path == "/api/profiles/reveal":  # yours: made if not there yet
                        profiles.user_dir().mkdir(parents=True, exist_ok=True)
                        reveal(str(profiles.user_dir()))
                        return self._json(200, {"ok": True, "path": str(profiles.user_dir())})
                    if url.path == "/api/reveal":
                        reveal(body.get("path", ""))
                        return self._json(200, {"ok": True})
                    if url.path == "/api/producers":
                        e = producers.add(body.get("id", "").strip(), body.get("name", "").strip(),
                                          [n for n in body.get("other_names") or [] if n],
                                          body.get("contact", "").strip(),
                                          body.get("notes", "").strip())  # fmt: skip
                        return self._json(200, e)
                    if url.path == "/api/decide":
                        return self._json(200, decide(body))
                    if url.path == "/api/request":
                        return self._json(200, request(body))
                    if url.path.startswith("/api/run/"):
                        kind = url.path.rsplit("/", 1)[-1]
                        task = TASKS.get(kind)
                        if not task:
                            return self._json(404, {"error": "not found"})
                        busy = [j for j in app.jobs.values() if j.status == "running"]
                        if busy:
                            return self._json(409, {"error": "Wait for the current run to end"})
                        allowed = task.__code__.co_varnames[1 : task.__code__.co_argcount]
                        args = {k: v for k, v in body.items() if k in allowed}
                        job = Job(kind)
                        app.start(job, task, args)
                        return self._json(202, job.view())
                except (ValueError, OSError) as e:
                    return self._json(400, {"error": str(e)})
                return self._json(404, {"error": "not found"})

        return Handler

    def serve(self):
        self.server.serve_forever()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def main(port: int = 8765, open_browser: bool = True) -> int:
    try:
        app = App(port)
    except OSError:
        app = App(0)  # that port's taken: any free one
    print(f"SIPright is running at {app.url}")
    print("Keep this window open while you use it; press Ctrl+C here to stop.")
    if open_browser:
        threading.Timer(0.5, webbrowser.open, [app.url]).start()
    try:
        app.serve()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        app.server.server_close()
    return 0
