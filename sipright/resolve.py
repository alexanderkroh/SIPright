"""Outstanding issues: what is wrong with a submission, grouped, and how each will be resolved.

An issue is one way a submission fails its standard: one rule, every file it applies to, and
what was found in each. The record is kept per file; an issue groups those rows by rule (and,
for rules about a single object, by object). Each file closes on its own, and the issue
closes with its last file.

Every issue gets one of three resolutions:

producer   only the producer can supply a better file: a request to the content producer.
fix        SIPright can fix it safely: a fix that's ready, or that needs a tool you have.
decision   the curator decides: duplicates, files without metadata, wrong counts, what can
           only be done by hand, a fix whose tool isn't installed, and rules marked decision.
           A recommended option is given.

A rule in the spec can set its resolution, and the sentence a producer request uses:

    - {field: dpi, min: 400, resolution: producer,
       ask: "Scan these again at 400 to 600 dpi; enlarging a scan adds no detail."}

and, under `resolutions:`, named rules (file name, folder depth, unreadable, access copy...)
or a field in every kind (a rule's own setting comes first).

Writes outstanding.csv: one row per file per issue. Only errors are issues; warnings stay in
issues.csv as advice. A digital object is on hold, and isn't packaged, while any of its
issues is open.
"""

import re
from pathlib import Path, PurePosixPath

import yaml

from sipright import csvio, fixes, submission

FIELDS = ["issue", "resolution", "rule", "file", "found", "expected", "why", "recommended",
          "status", "decided_by", "reason"]  # fmt: skip
RESOLUTIONS = ("producer", "fix", "decision")
OPEN = ("open", "requested", "approved")  # a file in one of these holds its object
CLOSED = {"accept": "accepted", "recommended": "decided"}
PER_OBJECT = ("preservation copy", "access copy", "object folder")  # rules about one object
MATCH_PER_OBJECT = ("no file", "same name twice", "file count", "numbering", "object folder")
DEFAULTS = {  # named rules, and what resolves them, unless a fix or the spec says otherwise
    "system file": "fix",
    "unreadable": "producer",
    "file name": "decision",
    "folder name": "decision",
    "folder depth": "decision",
    "object folder": "decision",
    "preservation copy": "producer",
    "access copy": "producer",
}
FIX_RULE = {"rename": "file name", "move": "object folder", "rewrap": "video_codec"}
ASK = {
    "unreadable": "Please send these files again: they can't be opened.",
    "preservation copy": "Please send the preservation file for each of these access copies.",
    "access copy": "Please send an access copy (.mp4) of each of these preservation files.",
}


def slug(*parts) -> str:
    text = "-".join(str(p) for p in parts if p)
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "issue"


def _rule_meta(spec: dict, kind: str, rule: str, expected: str) -> dict:
    """The spec's resolution and ask for a rule, if it gives them."""
    found = [
        r
        for r in ((spec.get("kinds") or {}).get(kind) or {}).get("require", [])
        if isinstance(r, dict) and r.get("field") == rule
    ]
    exact = [r for r in found if r.get("expected") == expected]
    for r in exact + found:
        if r.get("resolution") or r.get("ask"):
            return r
    named = (spec.get("resolutions") or {}).get(rule)  # by rule or field name, for any kind
    if named:
        return named if isinstance(named, dict) else {"resolution": named}
    return {}


def _object(path: str) -> str:
    """The object a file belongs to, for rules about one object: its name without the
    extension (a preservation file and its access copy share it)."""
    return PurePosixPath(path).stem


def gather(folder, spec: dict | None = None, tools: dict | None = None) -> list[dict]:
    """Every file of every outstanding issue, from the results in folder."""
    folder = Path(folder)
    spec = spec or {}
    tools = fixes.tools() if tools is None else tools
    found = csvio.read(folder / "issues.csv") if (folder / "issues.csv").is_file() else []
    fix_for = _fixes(folder, found)

    rows: list[dict] = []
    for r in found:
        if r.get("severity") != "error":
            continue
        rule, kind = r["rule"], r.get("kind", "")
        fix = fix_for.get((r["path"], rule))
        meta = _rule_meta(spec, kind, rule, r.get("expected", ""))
        if rule in PER_OBJECT:
            obj = PurePosixPath(r["path"]).parent.name if rule == "object folder" else ""
            issue = slug(rule, obj or _object(r["path"]))
        else:
            issue = slug(kind, r.get("material"), rule)
        rows.append({"issue": issue, "rule": rule, "file": r["path"], "found": r.get("found", ""),
                     "expected": r.get("expected", ""), "why": r.get("why", ""),
                     "_kind": kind, "_meta": meta, "_fix": fix,
                     "_by_hand": fix or fix_for.get((r["path"], "*"))})  # fmt: skip
    # Issues sharing a rule but expecting different things are different issues.
    expects: dict[str, list[str]] = {}
    for row in rows:
        seen = expects.setdefault(row["issue"], [])
        if row["expected"] not in seen:
            seen.append(row["expected"])
    for row in rows:
        n = expects[row["issue"]].index(row["expected"])
        if n:
            row["issue"] = f"{row['issue']}-{n + 1}"

    dup_path = folder / "duplicates.csv"
    for d in csvio.read(dup_path) if dup_path.is_file() else []:
        rows.append({"issue": slug("duplicate", d["group"]), "rule": "duplicate",
                     "file": d["path"], "found": f"same contents as group {d['group']}",
                     "expected": "one copy", "why": "Files with the same contents.",
                     "_meta": {"resolution": "decision"},
                     "_recommended": "keep this copy" if d.get("suggested") == "keep"
                     else "quarantine this copy"})  # fmt: skip
    orphan_path = folder / "orphans.csv"
    for o in csvio.read(orphan_path) if orphan_path.is_file() else []:
        status = o["status"]
        if status == "no metadata":
            issue, file, rec = "no-metadata", o["path"], "add a metadata row, or remove the file"
        else:
            name = o.get("name") or o.get("row")
            issue, file = slug(status, name), o.get("path") or name
            rec = {
                "no file": "ask the producer for the file, or correct the metadata",
                "same name twice": "keep one, and rename or remove the other",
                "file count": "correct the count in the metadata, or ask for the missing files",
                "numbering": "renumber the files, or ask the producer which page is which",
                "object folder": "rename the folder for its object",
            }.get(status, "")
        obj = "" if status == "no metadata" else o.get("name") or ""
        rows.append({"issue": issue, "rule": status, "file": file, "found": o.get("detail", ""),
                     "expected": "", "why": "The files and the metadata don't agree.",
                     "_meta": {"resolution": "decision"}, "_recommended": rec,
                     "_object": obj})  # fmt: skip

    for row in rows:
        _resolve(row, tools)
    log = submission.decisions(folder)
    _apply_decisions(rows, [d for d in log if d["action"] == "split"])
    _one_resolution(rows)
    _apply_decisions(rows, [d for d in log if d["action"] != "split"])
    for row in rows:
        for k in [k for k in row if k.startswith("_") and k != "_object"]:
            del row[k]
    return sorted(rows, key=lambda r: (RESOLUTIONS.index(r["resolution"]), r["issue"], r["file"]))


def _fixes(folder: Path, found: list[dict]) -> dict[tuple[str, str], dict]:
    """fixes.csv by (path, the rule each fix answers); by-hand advice with no rule under *."""
    p = folder / "fixes.csv"
    system = {r["path"] for r in found if r["rule"] == "system file"}
    fix_for: dict[tuple[str, str], dict] = {}
    for f in csvio.read(p) if p.is_file() else []:
        if f["status"] == "by hand":
            fix_for.setdefault((f["path"], f.get("rule") or "*"), f)
            continue
        rule = FIX_RULE.get(f["fix"])
        if f["fix"] == "quarantine":
            rule = "system file" if f["path"] in system else "duplicate"
        fix_for[(f["path"], rule)] = f
    return fix_for


def spec_for(folder, spec_path=None) -> dict:
    """The spec: the one given, or the one outstanding last used for this submission."""
    spec_path = spec_path or submission.read(folder).get("spec")
    return load_spec(spec_path) if spec_path and Path(spec_path).is_file() else {}


def _resolve(row: dict, tools: dict) -> None:
    """The default resolution and recommended option for one file of an issue."""
    meta, fix, by_hand = row.get("_meta") or {}, row.get("_fix"), row.get("_by_hand")
    rec = row.get("_recommended", "")
    if fix and fix["status"] == "ready":
        res = "fix"
        rec = _describe(fix)
    elif fix and fix["status"] == "needs a tool":
        tool = fix.get("tool") or "a tool"
        if tools.get(tool):
            res, rec = "fix", _describe(fix)
        else:
            res = "decision"
            rec = f"install {tool} and fix it safely ({_describe(fix)}), or decide another way"
    elif row["rule"] in DEFAULTS:
        res = DEFAULTS[row["rule"]]
        rec = rec or (by_hand or {}).get("why", "") or fixes.BY_HAND.get(row["rule"], "")
    elif row.get("_kind"):  # a property of the file as made: only the producer can remake it
        res = "producer"
    else:
        res = "decision"
    wanted = meta.get("resolution")
    if wanted in RESOLUTIONS and (wanted != "fix" or res == "fix"):  # a fix must be safe
        res = wanted
    if res == "producer":
        rec = meta.get("ask") or ASK.get(row["rule"]) or _ask(row)
    elif res == "decision" and not rec and by_hand:
        rec = by_hand.get("why", "")
    row["resolution"], row["recommended"] = res, rec
    row.setdefault("status", "approved" if fix and fix.get("approve", "").lower() == "yes"
                   and res == "fix" else "open")  # fmt: skip
    row.setdefault("decided_by", "")
    row.setdefault("reason", "")


def _one_resolution(rows: list[dict]) -> None:
    """One resolution per issue. It's a safe fix only if every file has one; otherwise the
    files that could be fixed say so, and can be split off into an issue of their own."""
    by_issue: dict[str, list[dict]] = {}
    for r in rows:
        by_issue.setdefault(r["issue"], []).append(r)
    for mine in by_issue.values():
        kinds = {r["resolution"] for r in mine}
        if len(kinds) == 1:
            continue
        res = "producer" if "producer" in kinds else "decision"
        for r in mine:
            if r["resolution"] == "fix":
                r["recommended"] = (
                    f"a safe fix is ready ({r['recommended']}): split it off to make it"
                )
                r["status"] = "open"
            elif res == "producer" and r["resolution"] != "producer":
                r["recommended"] = _ask(r)
            r["resolution"] = res


def _describe(fix: dict) -> str:
    if fix["fix"] == "quarantine":
        return "move it to quarantine"
    if fix.get("target"):
        return f"{fix['fix']} to {fix['target']}"
    return fix["fix"]


def _ask(row: dict) -> str:
    what = row["rule"].replace("_", " ")
    want = row["expected"] or "as the standard requires"
    return f"Please send new files: {what} should be {want}."


def _apply_decisions(rows: list[dict], log: list[dict]) -> None:
    """Splits, changed resolutions, requests and closings from decisions.csv, in order."""
    for d in log:
        files = set(filter(None, (d.get("files") or "").split(";")))
        mine = [r for r in rows if r["issue"] == d["issue"]]
        if not mine:
            continue
        if d["action"] == "split":
            new = d.get("detail") or f"{d['issue']}.2"
            for r in mine:
                if r["file"] in files:
                    r["issue"] = new
            continue
        targets = [r for r in mine if not files or r["file"] in files]
        for r in targets:
            if d["action"] == "resolution" and d.get("resolution") in RESOLUTIONS:
                r["resolution"] = d["resolution"]
                r["status"] = "open"
                if d["resolution"] == "producer" and not r["recommended"].startswith("Please send"):
                    r["recommended"] = _ask(r)
            elif d["action"] == "request sent" and r["status"] == "open":
                r["status"] = "requested"
            elif d["action"] == "recommended" and r["resolution"] == "fix":
                r["status"] = "approved"  # open until the fix is made and checked again
            elif d["action"] in CLOSED:
                r["status"] = CLOSED[d["action"]]
            else:
                continue
            r["decided_by"], r["reason"] = d.get("by", ""), d.get("reason", "")


def issues(rows: list[dict]) -> dict[str, dict]:
    """The issues, from the per-file rows: resolution, rule, files, and whether it's open."""
    out: dict[str, dict] = {}
    for r in rows:
        i = out.setdefault(r["issue"], {"issue": r["issue"], "resolution": r["resolution"],
                                        "rule": r["rule"], "files": [], "open": []})  # fmt: skip
        i["files"].append(r["file"])
        if r["status"] in OPEN:
            i["open"].append(r["file"])
    return out


def hold(rows: list[dict]) -> dict[str, dict[str, list[str]]]:
    """What holds packaging: open files by path, and open object-level issues by name."""
    paths: dict[str, list[str]] = {}
    names: dict[str, list[str]] = {}
    for r in rows:
        if r["status"] not in OPEN:
            continue
        if r.get("_object"):
            names.setdefault(r["_object"], []).append(r["issue"])
        else:
            paths.setdefault(r["file"], []).append(r["issue"])
    return {"paths": paths, "names": names}


def load_spec(spec_path) -> dict:
    if not spec_path:
        return {}
    with open(spec_path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def run(folder, spec_path=None, out=None, log=print, tools=None) -> list[dict]:
    """outstanding.csv for the submission whose results are in folder; its status recorded."""
    folder = Path(folder)
    if not (folder / "issues.csv").is_file():
        raise ValueError(f"there's no issues.csv in {folder}: check the submission first")
    if spec_path:  # remembered, so decide and request resolve issues the same way
        submission.update(folder, spec=str(Path(spec_path).resolve()))
    rows = gather(folder, spec_for(folder, spec_path), tools)
    out = Path(out) if out else folder / "outstanding.csv"
    csvio.write(out, [{k: r.get(k, "") for k in FIELDS} for r in rows], FIELDS)
    found = issues(rows)
    still = [i for i in found.values() if i["open"]]
    by = {res: sum(1 for i in still if i["resolution"] == res) for res in RESOLUTIONS}
    waiting = any(r["status"] == "requested" for r in rows)
    status = "ready" if not still else "waiting on producer" if waiting else "issues open"
    submission.update(folder, status=status)
    log(f"{len(still)} open issue{'s' if len(still) != 1 else ''} of {len(found)}: "
        f"{by['producer']} for the producer, {by['fix']} to fix safely, "
        f"{by['decision']} to decide; see {out}")  # fmt: skip
    return rows


def decide(folder, issue: str, *, as_=None, accept=False, recommended=False, split=(),
           files=(), reason="", by="", spec_path=None) -> dict:  # fmt: skip
    """Record a decision about an issue: change its resolution (as_), accept it as it is,
    take its recommended option, or split some files off into an issue of their own."""
    folder = Path(folder)
    chosen = [bool(as_), accept, recommended, bool(split)]
    if sum(chosen) != 1:
        raise ValueError("decide one thing at a time: --as, --accept, --recommended or --split")
    rows = gather(folder, spec_for(folder, spec_path))
    found = issues(rows)
    if issue not in found:
        raise ValueError(f"there's no issue {issue!r}; see outstanding.csv (sipright outstanding)")
    it = found[issue]
    unknown = [f for f in [*files, *split] if f not in it["files"]]
    if unknown:
        raise ValueError(f"{', '.join(unknown)} {'isn' if len(unknown) == 1 else 'aren'}'t "
                         f"part of {issue}")  # fmt: skip
    if as_:
        if as_ not in RESOLUTIONS:
            raise ValueError(f"a resolution is one of {', '.join(RESOLUTIONS)}")
        if not reason:
            raise ValueError("changing an issue's resolution needs --reason")
        if as_ == "fix" and not _fixable(folder, it):
            raise ValueError(f"{issue} has no safe fix: run sipright fix to see what can be "
                             "fixed, or choose producer or decision")  # fmt: skip
        return submission.decide(folder, issue, "resolution", files, resolution=as_,
                                 reason=reason, by=by)  # fmt: skip
    if accept:
        if not reason:
            raise ValueError("accepting an issue as it is needs --reason")
        return submission.decide(folder, issue, "accept", files, it["resolution"], reason, by)
    if split:
        if set(split) == set(it["files"]):
            raise ValueError("a split leaves at least one file in the issue it came from")
        n = 2
        taken = set(found)
        while f"{issue}.{n}" in taken:
            n += 1
        return submission.decide(folder, issue, "split", split, it["resolution"], reason, by,
                                 detail=f"{issue}.{n}")  # fmt: skip
    # The recommended option.
    mine = [r for r in rows if r["issue"] == issue and (not files or r["file"] in files)]
    if it["resolution"] == "producer":
        raise ValueError(f"{issue} is a request to the producer: draft it with sipright "
                         "request, or accept the files as they are with --accept")  # fmt: skip
    if it["resolution"] == "fix":
        n = _approve(folder, {r["file"] for r in mine}, it["rule"])
        detail = f"{n} fix{'es' if n != 1 else ''} approved in fixes.csv"
    else:
        detail = "; ".join(sorted({r["recommended"] for r in mine if r["recommended"]}))
    return submission.decide(folder, issue, "recommended", files, it["resolution"],
                             reason or "recommended option", by, detail)  # fmt: skip


def _fixable(folder: Path, it: dict) -> bool:
    """Every file of the issue has a fix for its rule that's ready, or needs a tool."""
    fix_for = _fixes(folder, csvio.read(folder / "issues.csv"))
    safe = ("ready", "needs a tool")
    return all((fix_for.get((f, it["rule"])) or {}).get("status") in safe for f in it["files"])


def _approve(folder: Path, paths: set[str], rule: str) -> int:
    """approve = yes in fixes.csv for the safe fixes of these files, for this rule."""
    fix_for = _fixes(folder, csvio.read(folder / "issues.csv"))
    ids = {f["id"] for (path, r), f in fix_for.items()
           if path in paths and r == rule and f["status"] in ("ready", "needs a tool")}  # fmt: skip
    p = folder / "fixes.csv"
    rows = csvio.read(p)
    for f in rows:
        if f["id"] in ids:
            f["approve"] = "yes"
    csvio.write(p, rows, fixes.FIELDS)
    return len(ids)


def request(folder, out=None, sent=False, remind_on=None, by="", spec_path=None,
            log=print) -> Path | None:  # fmt: skip
    """request.md: the producer requests of the open issues, drafted from their ask
    sentences, for you to send. With sent, records that it went; remind_on, when to follow
    up. SIPright never sends email itself."""
    folder = Path(folder)
    rows = [r for r in gather(folder, spec_for(folder, spec_path))
            if r["resolution"] == "producer" and r["status"] in OPEN]  # fmt: skip
    if remind_on is not None:
        _date(remind_on)
        submission.update(folder, remind_on=remind_on)
        log(f"Reminder set for {remind_on}")
    if not rows:
        log("No open requests to the content producer.")
        return None
    name, contact = submission.contact(folder)
    grouped: dict[str, list[dict]] = {}
    for r in rows:
        grouped.setdefault(r["issue"], []).append(r)
    rec = submission.read(folder)
    who = re.sub(r"\s*<[^>]*>|\S+@\S+", "", contact).strip(" ,") or name
    what = PurePosixPath(rec.get("folder") or str(folder)).name
    n_files = sum(len(v) for v in grouped.values())
    plural = "s" if n_files != 1 else ""
    lines = [f"Dear {who}," if who else "Hello,", "",
             f"Thank you for {what}. {n_files} file{plural} in it can't be accepted as "
             f"{'they are' if plural else 'it is'}, because what's needed can only come from the "
             f"originals. Please send {'replacements' if plural else 'a replacement'} as "
             "follows.", ""]  # fmt: skip
    for i, files in enumerate(grouped.values(), 1):
        lines.append(f"{i}. {files[0]['recommended']}")
        for f in files:
            got = f["found"] if f["found"] not in ("", "none", "(none)") else ""
            lines.append(f"   {f['file']}" + (f" (received: {got})" if got else ""))
        lines.append("")
    lines += ["You don't need to resend anything else.", "", "With thanks,",
              by or submission.reviewer(folder), "",
              f"Our references: {', '.join(grouped)}", ""]  # fmt: skip
    out = Path(out) if out else folder / "request.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    log(f"Drafted {out}: {len(grouped)} request{'s' if len(grouped) != 1 else ''}, "
        f"{n_files} file{'s' if n_files != 1 else ''}")  # fmt: skip
    if sent:
        mark_sent(folder, by, spec_path, out.name, log)
    return out


def mark_sent(folder, by="", spec_path=None, name="request.md", log=print) -> int:
    """Record that the request for the open producer issues went: a request sent decision for
    each, and the date in submission.json. Returns how many issues."""
    folder = Path(folder)
    rows = [r for r in gather(folder, spec_for(folder, spec_path))
            if r["resolution"] == "producer" and r["status"] == "open"]  # fmt: skip
    grouped: dict[str, list[str]] = {}
    for r in rows:
        grouped.setdefault(r["issue"], []).append(r["file"])
    today = submission.now()[:10]
    for issue, files in grouped.items():
        submission.decide(folder, issue, "request sent", files, "producer", "", by, detail=name)
    if grouped:
        submission.update(folder, requested_on=today, status="waiting on producer")
        log(f"Recorded as sent on {today}")
    return len(grouped)


def _date(text: str) -> None:
    from datetime import date

    try:
        date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{text!r} isn't a date: use YYYY-MM-DD") from None
