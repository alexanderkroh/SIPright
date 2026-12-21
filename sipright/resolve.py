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

A decision covers the findings that were in front of the curator when it was made, and no
others (#16). Each finding has evidence: what it is about and what it was checked against:

file      its path and the SHA-256 the inventory recorded, the rule, kind and material, and
          the requirement as it took effect (check.requirement: the constraint's own values)
duplicate the group's full SHA-256, and the copy's path
object    the object as the sheet names it, the finding, and its files with their SHA-256s

decisions.csv records each decision's findings (members) with it, and a decision applies to
a finding only while its evidence is the same: a new file, a replaced one, a changed
threshold or a changed recommendation needs a decision of its own. The numbered issue names
(image-dpi-2, duplicate-3f2a9c1e) are only for finding issues to decide; they can change
from one check to the next. Decisions made before this was recorded close nothing: their
files are open again, with a note of who decided what, when and why, until decided again.

The evidence is the inventory's: a quick inventory reuses the checksum of a file whose size
and modification time haven't changed, so a file replaced by one of the same size with its
time put back can keep its decision. A full inventory reads every file again.
"""

import hashlib
import json
import re
from pathlib import Path, PurePosixPath

import yaml

from sipright import csvio, fixes, submission
from sipright.objects import name_key, split_names

FIELDS = ["issue", "resolution", "rule", "file", "found", "expected", "why", "recommended",
          "status", "decided_by", "reason", "note"]  # fmt: skip
SHA256 = re.compile(r"[0-9a-f]{64}")
BINDING = ("accept", "recommended")  # decisions that close a finding, or approve its fix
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


def gather(folder, spec: dict | None = None, tools: dict | None = None,
           notices: list | None = None) -> list[dict]:  # fmt: skip
    """Every file of every outstanding issue, from the results in folder. notices, if given,
    gets a line for each earlier decision that no longer matches any finding."""
    folder = Path(folder)
    spec = spec or {}
    tools = fixes.tools() if tools is None else tools
    found = csvio.read(folder / "issues.csv") if (folder / "issues.csv").is_file() else []
    fix_for = _fixes(folder, found)
    inv = folder / "inventory.csv"
    sha = {r["path"]: r.get("sha256", "") for r in csvio.read(inv)} if inv.is_file() else None

    def stale(pairs) -> str:
        """Why a report's findings don't describe the files the inventory has now, or ""."""
        if sha is None:
            return "there's no inventory.csv to compare the report with"
        for path, digest in pairs:
            if path not in sha:
                return f"{path} isn't in the inventory any more"
            if sha[path] != digest:
                return f"{path} has changed since the report was made"
        return ""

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
        ev, old = None, ""
        if r.get("requirement") and "sha256" in r:  # what was required, of which contents
            ev = {
                "rule": rule,
                "kind": kind,
                "material": r.get("material", ""),
                "requirement": r["requirement"],
                "path": r["path"],
                "sha256": r["sha256"],
            }
            old = stale([(r["path"], r["sha256"])])  # fmt: skip
        rows.append({"issue": issue, "rule": rule, "file": r["path"], "found": r.get("found", ""),
                     "expected": r.get("expected", ""), "why": r.get("why", ""),
                     "_kind": kind, "_meta": meta, "_fix": fix, "_ev": ev, "_stale": old,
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
    dups = csvio.read(dup_path) if dup_path.is_file() else []
    short = _prefixes({d.get("sha256", "") for d in dups})
    for d in dups:
        group = d.get("sha256", "")
        name = short.get(group) or d["group"]  # numbered groups renumber; their contents don't
        ev = ({"rule": "duplicate", "group": group, "path": d["path"], "sha256": group}
              if SHA256.fullmatch(group) else None)  # fmt: skip
        rows.append({"issue": slug("duplicate", name), "rule": "duplicate",
                     "file": d["path"], "found": f"same contents as {name}",
                     "expected": "one copy", "why": "Files with the same contents.",
                     "_meta": {"resolution": "decision"}, "_ev": ev,
                     "_stale": stale([(d["path"], group)]),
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
        ev = _object_evidence(o, o.get("evidence", ""))
        old = stale(ev["members"]) if ev else ""
        rows.append({"issue": issue, "rule": status, "file": file, "found": o.get("detail", ""),
                     "expected": "", "why": "The files and the metadata don't agree.",
                     "_meta": {"resolution": "decision"}, "_recommended": rec,
                     "_object": obj, "_ev": ev, "_stale": old})  # fmt: skip

    for row in rows:
        _resolve(row, tools)
        row.setdefault("note", "")
        if row.get("_stale"):  # the report is older than the files: nothing decided applies
            row["status"] = "open"
            row["note"] = f"check again: {row['_stale']}"
    log = submission.decisions(folder)
    unmatched: list[dict] = []
    _apply_decisions(rows, [d for d in log if d["action"] == "split"], unmatched)
    _one_resolution(rows)
    _apply_decisions(rows, [d for d in log if d["action"] != "split"], unmatched)
    _separate_routes(rows)
    _renamed(rows, log)
    _unmatched(rows, unmatched, notices)
    for row in rows:
        for k in [k for k in row if k.startswith("_") and k not in ("_object", "_ev", "_stale")]:
            del row[k]
    return sorted(rows, key=lambda r: (RESOLUTIONS.index(r["resolution"]), r["issue"], r["file"]))


def _prefixes(shas: set[str]) -> dict[str, str]:
    """A short name for each duplicate group: the shortest prefix of its SHA-256, at least 8
    characters, that no other group shares."""
    shas = {s for s in shas if s}
    for n in range(8, 65):
        if len({s[:n] for s in shas}) == len(shas):
            return {s: s[:n] for s in shas}
    return {s: s for s in shas}


PER_NAME = ("no file", "same name twice", "object folder", "numbering")  # one name each


def _object_evidence(row: dict, text: str) -> dict | None:
    """An object finding's evidence from its orphans.csv row, or None if it wasn't recorded
    (matched by an earlier SIPright), can't be read, doesn't say which object and finding,
    or isn't about this row: another file, another name, or a rule of its own."""
    try:
        ev = json.loads(text) if text else None
    except ValueError:
        return None
    if not isinstance(ev, dict) or "rule" in ev:  # the row says what the finding is
        return None
    status = row.get("status", "")
    ev = {"rule": status, **ev}
    if not _valid(ev):
        return None
    obj, members, path = ev["object"], ev["members"], row.get("path") or ""
    if status in ("no metadata", "same name twice") and members[0][0] != path:
        return None  # about one file: this row's
    if status == "no metadata":
        return ev if not obj else None
    name = row.get("name") or ""
    if status == "same name twice":  # the row has the file's name, the evidence the sheet's
        if name_key(obj.get("name") or "") != name_key(name):  # as the matcher found it
            return None
    elif status in PER_NAME and obj.get("name") != name:
        return None
    if status not in PER_NAME and obj.get("names") != name:  # file count: the row's cell
        return None
    return ev


def _text(v, empty=False) -> bool:
    return isinstance(v, str) and (empty or bool(v))


def _digest(v) -> bool:
    return isinstance(v, str) and (v == "" or bool(SHA256.fullmatch(v)))


def _valid(m) -> bool:
    """Whether a finding's evidence, or a decision's member, is whole: every part there, of
    the right type, and enough to say which finding it is. Anything else binds nothing."""
    if not isinstance(m, dict):
        return False
    m = dict(m)
    if "recommended" in m and not _text(m.pop("recommended"), empty=True):
        return False
    keys = set(m)
    if keys == {"unbound", "path"}:
        return _text(m["unbound"]) and _text(m["path"])
    if keys == {"rule", "group", "path", "sha256"}:
        return (m["rule"] == "duplicate" and _text(m["path"])
                and bool(SHA256.fullmatch(m["group"] if _text(m["group"]) else ""))
                and m["sha256"] == m["group"])  # fmt: skip
    if keys == {"rule", "kind", "material", "requirement", "path", "sha256"}:
        return (all(_text(m[k]) for k in ("rule", "requirement", "path"))
                and _text(m["kind"], True) and _text(m["material"], True)
                and _digest(m["sha256"]))  # fmt: skip
    if keys == {"rule", "object", "finding", "members"}:
        obj, members = m["object"], m["members"]
        if not (_text(m["rule"]) and _text(m["finding"]) and isinstance(obj, dict)
                and all(_text(k) and _text(v, True) for k, v in obj.items())
                and isinstance(members, list)):  # fmt: skip
            return False
        if not all(isinstance(x, list) and len(x) == 2 and _text(x[0]) and _digest(x[1])
                   for x in members):  # fmt: skip
            return False
        if m["rule"] in ("no metadata", "same name twice"):  # about one file: that file
            return len(members) == 1
        return any(obj.get(k) for k in ("id", "name", "names"))  # about an object: which
    return False


def _shas(ev: dict) -> list[str]:
    if "members" in ev:
        return [m[1] for m in ev["members"]]
    return [ev.get("sha256", "")]


def unbindable(row: dict) -> str:
    """Why a decision can't be bound to this finding, or "" if it can."""
    ev = row.get("_ev")
    if row.get("_stale"):
        return f"the report is older than the inventory ({row['_stale']}): check again"
    if ev is None:
        return ("it was found by an earlier SIPright, which didn't record what was checked, "
                "or its record can't be read")  # fmt: skip
    if not all(SHA256.fullmatch(s or "") for s in _shas(ev)):
        return "the inventory has no checksum for it (it couldn't be read)"
    return ""


def evidence(row: dict, action: str) -> dict:
    """What a decision of this kind about this finding binds to: its evidence, and for taking
    the recommended option, what was recommended (a copy to keep, a fix's target)."""
    ev = row.get("_ev") or {"unbound": row["rule"], "path": row["file"]}
    return {**ev, "recommended": row["recommended"]} if action == "recommended" else ev


def _key(member) -> str:
    return json.dumps(member, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _binds(m: dict) -> bool:
    """Whether a member can carry a closing decision (decide's rule, applied again on reading
    it back): bound to its contents, with a checksum for every file."""
    if "unbound" in m:
        return False
    return all(SHA256.fullmatch(x) for x in _shas(m))


def _members(d: dict) -> list | None:
    """A decision's members, or None if it has none it can be trusted with: made before
    evidence was recorded, recorded in a way this SIPright can't read, or closing findings
    that decide wouldn't have let it close."""
    if d.get("evidence_version") != submission.EVIDENCE_VERSION:
        return None
    try:
        members = json.loads(d.get("members") or "")
    except ValueError:
        return None
    if not isinstance(members, list) or not all(_valid(m) for m in members):
        return None
    if d.get("action") in BINDING and not all(_binds(m) for m in members):
        return None
    return members


def _when(d: dict) -> str:
    return (d.get("when") or "")[:10] or "an unknown date"


def _renamed(rows: list[dict], log: list[dict]) -> None:
    """An open file with the same contents, for the same requirement, as a file decided
    under another name: a clue that it was renamed, for the curator to confirm by deciding
    again. Never a decision itself."""

    def bare(ev):
        return _key({k: v for k, v in ev.items() if k not in ("path", "recommended")})

    decided: dict[str, list[tuple[str, dict]]] = {}
    for d in log:
        if d["action"] in BINDING:
            for m in _members(d) or []:
                if m.get("path") and SHA256.fullmatch(m.get("sha256") or ""):
                    decided.setdefault(bare(m), []).append((m["path"], d))
    if not decided:
        return
    now: dict[str, int] = {}
    for r in rows:
        if r.get("_ev") and "path" in r["_ev"]:
            now[bare(r["_ev"])] = now.get(bare(r["_ev"]), 0) + 1
    for r in rows:
        ev = r.get("_ev")
        if r["status"] != "open" or not ev or "path" not in ev or r["note"]:
            continue
        elsewhere = [(p, d) for p, d in decided.get(bare(ev), []) if p != r["file"]]
        if not elsewhere:
            continue
        p, d = elsewhere[-1]
        what = "accepted" if d["action"] == "accept" else "decided"
        if now[bare(ev)] > 1 or len({q for q, _ in elsewhere}) > 1:
            r["note"] = (f"files with these contents were {what} under other names (such as "
                         f"{p}); several files share them, so which was renamed, if any, "
                         "can't be told: decide this one again if it's the same")  # fmt: skip
        else:
            r["note"] = (f"the same contents were {what} as {p} by {d.get('by') or 'someone'} "
                         f"on {_when(d)}: if it was renamed, decide again")  # fmt: skip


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


def _apply_decisions(rows: list[dict], log: list[dict], unmatched: list[dict]) -> None:
    """Splits, changed resolutions, requests and closings from decisions.csv, in order. A
    decision applies to the findings whose evidence is the same as when it was made, whatever
    their issue is called now, unless the report is older than the inventory. One made
    before evidence was recorded closes nothing; one that matches nothing now is noted."""
    for d in log:
        members = _members(d)
        if members is None:
            if not _legacy(rows, d):
                unmatched.append(d)
            continue
        keys = {_key(m) for m in members}
        targets = [r for r in rows if not r.get("_stale")
                   and _key(evidence(r, d["action"])) in keys]  # fmt: skip
        _apply(targets, d)


def _apply(targets: list[dict], d: dict) -> None:
    action = d["action"]
    if action == "split":
        for r in targets:
            r["issue"] = d.get("detail") or f"{d['issue']}.2"
        return
    for r in targets:
        if action == "resolution" and d.get("resolution") in RESOLUTIONS:
            r["resolution"] = d["resolution"]
            r["status"] = "open"
            r["_routed"] = True
            if d["resolution"] == "producer" and not r["recommended"].startswith("Please send"):
                r["recommended"] = _ask(r)
        elif action == "request sent" and r["status"] == "open":
            r["status"] = "requested"
        elif action == "recommended" and r["resolution"] == "fix":
            r["status"] = "approved"  # open until the fix is made and checked again
        elif action in CLOSED:
            r["status"] = CLOSED[action]
        else:
            continue
        r["decided_by"], r["reason"], r["note"] = d.get("by", ""), d.get("reason", ""), ""


def _legacy(rows: list[dict], d: dict) -> bool:
    """A decision without evidence: made before SIPright recorded it, or unreadable. A split
    or a request sent that names its files still applies to those paths (neither closes
    anything). One that closed, approved or rerouted files closes nothing now: its files are
    open again, with a note of the decision, until decided again."""
    files = set(filter(None, (d.get("files") or "").split(";")))
    mine = [r for r in rows if r["issue"] == d["issue"] and (not files or r["file"] in files)
            and not r.get("_stale")]  # fmt: skip
    unreadable = bool(d.get("evidence_version"))
    if d["action"] in ("split", "request sent") and files and not unreadable:
        _apply(mine, d)
        return True  # applied, or nothing to apply to: neither closes anything
    if d["action"] not in ("accept", "recommended", "resolution", "split", "request sent"):
        return True  # an override is a record of packaging, not a decision about findings
    what = {"accept": "accepted as it is", "recommended": "given its recommended option",
            "resolution": f"routed to {d.get('resolution') or 'another resolution'}",
            "split": "split off", "request sent": "requested"}[d["action"]]  # fmt: skip
    why = f' ("{d["reason"]}")' if d.get("reason") else ""
    scope = "the whole issue" if not files else "this file"
    cause = (
        "the record of which files it covered can't be read"
        if unreadable
        else "it was made before SIPright recorded which files and contents it covered"
    )
    for r in mine:
        r["note"] = (f"needs review: {scope} was {what} by {d.get('by') or 'someone'} on "
                     f"{_when(d)}{why}, but {cause}; decide again to confirm it")  # fmt: skip
    return bool(mine)


def describe(d: dict) -> str:
    """One earlier decision, for a notice: what, about which issue, by whom, when, why."""
    files = [f for f in (d.get("files") or "").split(";") if f]
    scope = (
        "the whole issue"
        if not files
        else ", ".join(files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else "")
    )
    why = f' ("{d["reason"]}")' if d.get("reason") else ""
    return (f"{d['issue']}: {d['action']} for {scope}, by {d.get('by') or 'someone'} on "
            f"{_when(d)}{why}")  # fmt: skip


def _unmatched(rows: list[dict], unmatched: list[dict], notices: list | None) -> None:
    """Earlier decisions that match no finding now: their issue names have changed (duplicate
    groups were numbered), or the findings are gone. They close nothing, and which findings
    they were about isn't guessed; but they're shown, so nobody thinks they still hold."""
    review = [d for d in unmatched
              if d["action"] in ("accept", "recommended", "resolution")]  # fmt: skip
    if notices is not None:
        notices += [f"an earlier decision no longer applies, review it: {describe(d)}"
                    for d in review]  # fmt: skip
    if any(d["issue"].startswith("duplicate-") for d in review):
        for r in rows:
            if r["rule"] == "duplicate" and r["status"] in OPEN and not r["note"]:
                r["note"] = ("needs review: duplicates were decided before SIPright named "
                             "groups by their contents, so those decisions can't be matched "
                             "to groups now (see decisions.csv); decide again")  # fmt: skip


def _separate_routes(rows: list[dict]) -> None:
    """One resolution per issue. A reroute covers the files it was made for; a file found
    since keeps its own resolution, so the rerouted files become an issue of their own
    (image-dpi-as-decision), each with its own options."""
    by_issue: dict[str, list[dict]] = {}
    for r in rows:
        by_issue.setdefault(r["issue"], []).append(r)
    for issue, mine in by_issue.items():
        kinds = {r["resolution"] for r in mine}
        if len(kinds) == 1:
            continue
        unrouted = [r["resolution"] for r in mine if not r.get("_routed")]
        keep = unrouted[0] if unrouted else mine[0]["resolution"]
        for r in mine:
            if r["resolution"] != keep:
                r["issue"] = f"{issue}-as-{r['resolution']}"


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
            for name in split_names(r["_object"]) or [r["_object"]]:  # a cell can name several
                names.setdefault(name, []).append(r["issue"])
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
    notices: list[str] = []
    rows = gather(folder, spec_for(folder, spec_path), tools, notices)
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
    stale = sum(1 for r in rows if r.get("_stale"))
    if stale:
        log(f"{stale} finding{'s are' if stale != 1 else ' is'} from a report older than the "
            "inventory, and held until the submission is checked again")  # fmt: skip
    for n in notices:
        log(n)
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
    chosen_files = set(split or files)
    selected = [r for r in rows if r["issue"] == issue
                and (not chosen_files or r["file"] in chosen_files)]  # fmt: skip
    action = ("resolution" if as_ else "accept" if accept else "split" if split
              else "recommended")  # fmt: skip
    if action in BINDING:  # it closes findings, or approves fixes: it must know which
        cant = [(r["file"], unbindable(r)) for r in selected if unbindable(r)]
        if cant:
            shown = "; ".join(f"{f}: {why}" for f, why in cant[:10])
            more = f" (and {len(cant) - 10} more)" if len(cant) > 10 else ""
            raise ValueError(
                f"{issue} can't be decided for {len(cant)} of its files, because a decision "
                f"must record the contents it covers: {shown}{more}. Run the inventory again "
                "(in full, so every file is read) and check again, or leave these out with "
                "--file for each of the others. Nothing was recorded."
            )
    members = [evidence(r, action) for r in selected]
    bad = [r["file"] for r, m in zip(selected, members, strict=True) if not _valid(m)]
    if bad:  # never record what replay couldn't read back
        raise ValueError(
            f"{issue}: what was found about {', '.join(bad[:10])} can't be "
            "recorded with a decision: check again. Nothing was recorded."
        )
    record = {"members": members, "profile": _profile(folder, spec_path)}
    if as_:
        if as_ not in RESOLUTIONS:
            raise ValueError(f"a resolution is one of {', '.join(RESOLUTIONS)}")
        if not reason:
            raise ValueError("changing an issue's resolution needs --reason")
        if as_ == "fix" and not _fixable(folder, it):
            raise ValueError(f"{issue} has no safe fix: run sipright fix to see what can be "
                             "fixed, or choose producer or decision")  # fmt: skip
        return submission.decide(folder, issue, "resolution", files, resolution=as_,
                                 reason=reason, by=by, **record)  # fmt: skip
    if accept:
        if not reason:
            raise ValueError("accepting an issue as it is needs --reason")
        return submission.decide(folder, issue, "accept", files, it["resolution"], reason, by,
                                 **record)  # fmt: skip
    if split:
        if set(split) == set(it["files"]):
            raise ValueError("a split leaves at least one file in the issue it came from")
        n = 2
        taken = set(found)
        while f"{issue}.{n}" in taken:
            n += 1
        return submission.decide(folder, issue, "split", split, it["resolution"], reason, by,
                                 detail=f"{issue}.{n}", **record)  # fmt: skip
    # The recommended option.
    mine = selected
    if it["resolution"] == "producer":
        raise ValueError(f"{issue} is a request to the producer: draft it with sipright "
                         "request, or accept the files as they are with --accept")  # fmt: skip
    if it["resolution"] == "fix":
        n = _approve(folder, {r["file"] for r in mine}, it["rule"])
        detail = f"{n} fix{'es' if n != 1 else ''} approved in fixes.csv"
    else:
        detail = "; ".join(sorted({r["recommended"] for r in mine if r["recommended"]}))
    return submission.decide(folder, issue, "recommended", files, it["resolution"],
                             reason or "recommended option", by, detail, **record)  # fmt: skip


def _profile(folder: Path, spec_path=None) -> str:
    """The SHA-256 of the profile the findings were checked against, for provenance: which
    policy was in force. Decisions bind to each finding's requirement, not to the file."""
    spec_path = spec_path or submission.read(folder).get("spec")
    if not spec_path or not Path(spec_path).is_file():
        return ""
    return hashlib.sha256(Path(spec_path).read_bytes()).hexdigest()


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
    grouped: dict[str, list[dict]] = {}
    for r in rows:
        grouped.setdefault(r["issue"], []).append(r)
    today = submission.now()[:10]
    profile = _profile(folder, spec_path)
    for issue, mine in grouped.items():
        submission.decide(folder, issue, "request sent", [r["file"] for r in mine], "producer",
                          "", by, detail=name, profile=profile,
                          members=[evidence(r, "request sent") for r in mine])  # fmt: skip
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
