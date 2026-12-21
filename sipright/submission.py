"""A submission's record, and its log of decisions, kept in its results folder.

submission.json  who sent it (a producer ID from the producers list), a contact if it differs
                 from the producer's, where it came from, who is reviewing it, its status, and
                 when a request went to the producer and when to follow up.
decisions.csv    every decision made about its issues: a resolution changed, an issue accepted
                 as it is, a recommended option taken, an issue split, a request sent to the
                 producer, a hold overridden. Each with who, when and why.

Decisions are the curator's record of review, not changes to the files, so they stay here:
they aren't PREMIS events and aren't packaged. Changes to the files are PREMIS events in
history.csv, as before.
"""

import getpass
import json
from datetime import datetime, timezone
from pathlib import Path

from sipright import csvio, producers

RECORD = "submission.json"
DECISIONS = "decisions.csv"
DECISION_FIELDS = ["when", "issue", "action", "resolution", "files", "reason", "by", "detail",
                   "evidence_version", "members", "profile"]  # fmt: skip
EVIDENCE_VERSION = "1"  # how members is written; rows without it predate binding (#16)
ACTIONS = ("resolution", "accept", "recommended", "split", "request sent", "override")
KEYS = ("producer", "contact", "origin", "reviewer", "status", "requested_on", "remind_on")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read(folder) -> dict:
    p = Path(folder) / RECORD
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def write(folder, record: dict) -> Path:
    p = Path(folder) / RECORD
    p.parent.mkdir(parents=True, exist_ok=True)
    keep = {k: record[k] for k in KEYS if record.get(k) not in (None, "")}
    keep.update({k: v for k, v in record.items() if k not in KEYS})  # anything else, kept
    p.write_text(json.dumps(keep, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def update(results, /, **changes) -> dict:
    """Set fields of the record in the results folder. A producer must be in the list."""
    rec = read(results)
    if changes.get("producer"):
        producers.get(changes["producer"])  # refuses an unknown or retired ID
    for k, v in changes.items():
        if v is not None:
            rec[k] = v
    write(results, rec)
    return rec


def reviewer(folder) -> str:
    return read(folder).get("reviewer") or getpass.getuser()


def contact(folder) -> tuple[str, str]:
    """The producer's name and the contact to write to: the submission's own, if it has one."""
    rec = read(folder)
    if not rec.get("producer"):
        return "", rec.get("contact", "")
    try:
        p = producers.get(rec["producer"])
    except ValueError:
        return rec["producer"], rec.get("contact", "")
    return p.get("name", rec["producer"]), rec.get("contact") or p.get("contact", "")


def decisions(folder) -> list[dict]:
    p = Path(folder) / DECISIONS
    return csvio.read(p) if p.is_file() else []


def decide(folder, issue: str, action: str, files=(), resolution="", reason="", by="",
           detail="", members=None, profile="") -> dict:  # fmt: skip
    """Append a decision. members: the findings it covers, as they were when it was made
    (see resolve.evidence); profile: the checksum of the profile they were checked against,
    for provenance."""
    if action not in ACTIONS:
        raise ValueError(f"a decision is one of {', '.join(ACTIONS)}, not {action!r}")
    row = {
        "when": now(),
        "issue": issue,
        "action": action,
        "resolution": resolution,
        "files": ";".join(files),
        "reason": reason,
        "by": by or reviewer(folder),
        "detail": detail,
        "evidence_version": EVIDENCE_VERSION if members is not None else "",
        "members": json.dumps(members, ensure_ascii=False, separators=(",", ":"))
        if members is not None else "",
        "profile": profile,
    }  # fmt: skip
    p = Path(folder) / DECISIONS
    rows = [*decisions(folder), row]
    csvio.write(p, rows, DECISION_FIELDS)
    return row
