"""Producers: the people and organizations who send submissions, as a controlled vocabulary.

Each producer has a stable ID, never reused, a preferred name, any other names it goes by, a
contact, and notes. A submission is recorded against a producer's ID, so its history can be
followed whatever name it arrives under. The list is kept in producers.yaml beside your
profiles folder (~/sipright/producers.yaml), or at SIPRIGHT_PRODUCERS.

    sipright producer list
    sipright producer add ID --name "Preferred name" [--other-name ...] [--contact ...]
    sipright producer edit ID [--name ...] [--other-name ...] [--contact ...] [--notes ...]
    sipright producer retire ID --reason "..."

A producer is retired, never deleted, so its ID can't be given to anyone else.
"""

import os
import re
from pathlib import Path

import yaml

from sipright import profiles

ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
FIELDS = ("name", "other_names", "contact", "notes")


def path() -> Path:
    env = os.environ.get("SIPRIGHT_PRODUCERS")
    return Path(env) if env else profiles.user_dir().parent / "producers.yaml"


def load(where: Path | None = None) -> dict[str, dict]:
    p = where or path()
    if not p.is_file():
        return {}
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    found = data.get("producers") or {}
    if not isinstance(found, dict):
        raise ValueError(f"{p}: producers should be a mapping of ID to details")
    return {str(k): dict(v or {}) for k, v in found.items()}


def save(all_: dict[str, dict], where: Path | None = None) -> Path:
    p = where or path()
    p.parent.mkdir(parents=True, exist_ok=True)
    text = (
        "# Producers: a controlled list. IDs are never reused; retire a producer instead of\n"
        "# deleting it. Managed with `sipright producer`; editing by hand is fine too.\n"
    )
    text += yaml.safe_dump({"producers": all_}, sort_keys=True, allow_unicode=True)
    p.write_text(text, encoding="utf-8")
    return p


def get(pid: str, where: Path | None = None) -> dict:
    """The producer with this ID; an unknown or retired ID is refused."""
    known = load(where)
    if pid not in known:
        hint = f" Add it first: sipright producer add {pid} --name ..." if ID.match(pid) else ""
        raise ValueError(f"{pid!r} isn't in the producers list ({path()}).{hint}")
    if known[pid].get("retired"):
        raise ValueError(f"{pid!r} is retired: {known[pid].get('retired_reason', '')}".rstrip(": "))
    return {"id": pid, **known[pid]}


def add(pid: str, name: str, other_names=(), contact="", notes="", where=None) -> dict:
    if not ID.match(pid or ""):
        raise ValueError("a producer ID is lowercase letters, numbers, - and _ (e.g. ucla-meap)")
    if not name:
        raise ValueError("a producer needs a preferred name (--name)")
    known = load(where)
    if pid in known:
        state = "retired" if known[pid].get("retired") else "in use"
        raise ValueError(f"{pid!r} is already {state}; IDs are never reused")
    taken = _names(known)
    for n in [name, *other_names]:
        if n.casefold() in taken:
            raise ValueError(f"{n!r} is already a name of {taken[n.casefold()]}")
    entry = {"name": name}
    if other_names:
        entry["other_names"] = list(other_names)
    if contact:
        entry["contact"] = contact
    if notes:
        entry["notes"] = notes
    known[pid] = entry
    save(known, where)
    return {"id": pid, **entry}


def edit(pid: str, where=None, **changes) -> dict:
    known = load(where)
    if pid not in known:
        raise ValueError(f"{pid!r} isn't in the producers list")
    entry = known[pid]
    taken = {k: v for k, v in _names(known).items() if v != pid}
    if changes.get("name"):
        if changes["name"].casefold() in taken:
            raise ValueError(f"{changes['name']!r} is already a name of "
                             f"{taken[changes['name'].casefold()]}")  # fmt: skip
        old = entry.get("name")
        entry["name"] = changes["name"]
        if old and old != entry["name"]:  # the old name is kept, so it's still recognised
            entry["other_names"] = sorted({*entry.get("other_names", []), old})
    for n in changes.get("other_names") or []:
        if n.casefold() in taken:
            raise ValueError(f"{n!r} is already a name of {taken[n.casefold()]}")
        entry["other_names"] = sorted({*entry.get("other_names", []), n})
    for k in ("contact", "notes"):
        if changes.get(k) is not None:
            entry[k] = changes[k]
    save(known, where)
    return {"id": pid, **entry}


def retire(pid: str, reason: str, where=None) -> dict:
    if not reason:
        raise ValueError("retiring a producer needs --reason")
    known = load(where)
    if pid not in known:
        raise ValueError(f"{pid!r} isn't in the producers list")
    known[pid]["retired"] = True
    known[pid]["retired_reason"] = reason
    save(known, where)
    return {"id": pid, **known[pid]}


def find_by_name(text: str, where=None) -> str | None:
    """The ID a name (preferred or other) belongs to, case aside."""
    return _names(load(where)).get((text or "").casefold())


def _names(known: dict[str, dict]) -> dict[str, str]:
    out = {}
    for pid, e in known.items():
        for n in [e.get("name", ""), *(e.get("other_names") or [])]:
            if n:
                out[n.casefold()] = pid
    return out
