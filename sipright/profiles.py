"""profiles: a policy, bundled, chosen once per batch and pinned to it.

A profile is a folder: profile.yaml (its name, version and description), spec.yaml (what the
files should be) and map.yaml (which column of the metadata sheet says what, and how packages
are made; optional). The built-in profiles come with SIPright and are never changed in
place: duplicate one to make your own, which lives in your profiles folder (~/sipright/
profiles, or SIPRIGHT_PROFILES; ~/backlog-kit/profiles from before the rename is still read).

When a batch is first checked, its profile is copied beside the results (profile/) with a
note of where it came from and a checksum of its rules, and the copy is what every later
check, fix and package uses. So a batch is held to the rules it started with, even if the
profile is edited afterwards; the edit is noticed and offered, never applied silently.
Pinning, and every switch to another profile or version, is recorded in the history as a
PREMIS "policy assignment".
"""

import getpass
import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import yaml

from sipright.fixes import _append, _event

HERE = Path(__file__).resolve().parent
FILES = ("profile.yaml", "spec.yaml", "map.yaml")
PINNED = "profile"  # the pinned copy, in a batch's results folder
PIN_META = "pinned.json"
ARCHIVE = "baselines"  # earlier pins go where earlier baselines go


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def builtin_dir() -> Path | None:
    """The built-in profiles: beside the package in a checkout, inside it when installed."""
    for p in (HERE.parent / "profiles", HERE / "examples" / "profiles"):
        if p.is_dir():
            return p
    return None


def user_dir() -> Path:
    """Your profiles: ~/sipright/profiles, or SIPRIGHT_PROFILES. Profiles made before the
    rename, in ~/backlog-kit/profiles, are still found there until a ~/sipright one exists."""
    env = os.environ.get("SIPRIGHT_PROFILES") or os.environ.get("BACKLOG_KIT_PROFILES")
    if env:
        return Path(env)
    new, old = Path.home() / "sipright", Path.home() / "backlog-kit"
    use_old = (old / "profiles").is_dir() and not new.exists()
    return (old if use_old else new) / "profiles"


def checksum(folder) -> str:
    """One SHA-256 over the profile's files, so any change to any rule is noticed."""
    h = hashlib.sha256()
    for name in FILES:
        p = Path(folder) / name
        if p.is_file():
            h.update(name.encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def _yaml(path: Path, what: str) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" at line {mark.line + 1}" if mark else ""
        problem = getattr(e, "problem", None) or "it isn't valid YAML"
        hint = " (put text with a colon in quotes)" if "mapping values" in problem else ""
        raise ValueError(f"{what} in {path.parent.name} can't be read{where}: "
                         f"{problem}{hint}") from None  # fmt: skip
    if not isinstance(data, dict):
        raise ValueError(f"{what} in {path.parent.name} should be a list of settings")
    return data


@dataclass
class Profile:
    path: Path
    name: str
    version: str
    description: str
    based_on: str
    builtin: bool
    checksum: str

    @property
    def id(self) -> str:
        return self.path.name

    @property
    def spec(self) -> Path:
        return self.path / "spec.yaml"

    @property
    def map(self) -> Path | None:
        p = self.path / "map.yaml"
        return p if p.is_file() else None

    def label(self) -> str:
        return f"{self.name} v{self.version}"

    def view(self) -> dict:
        return {"path": str(self.path), "id": self.id, "name": self.name,
                "version": self.version, "description": self.description,
                "based_on": self.based_on, "builtin": self.builtin,
                "checksum": self.checksum, "has_map": self.map is not None}  # fmt: skip


def load(folder, builtin: bool | None = None) -> Profile:
    """A profile folder, read and checked: its spec (and map, if any) must be readable."""
    folder = Path(folder).expanduser().resolve()
    if not (folder / "profile.yaml").is_file():
        raise ValueError(f"{folder} isn't a profile: it has no profile.yaml")
    if not (folder / "spec.yaml").is_file():
        raise ValueError(f"The profile in {folder.name} has no spec.yaml")
    about = _yaml(folder / "profile.yaml", "profile.yaml")
    _yaml(folder / "spec.yaml", "spec.yaml")
    if (folder / "map.yaml").is_file():
        _yaml(folder / "map.yaml", "map.yaml")
    if builtin is None:
        b = builtin_dir()
        builtin = b is not None and folder.parent == b.resolve()
    return Profile(
        path=folder,
        name=str(about.get("name") or folder.name),
        version=str(about.get("version") or 1),
        description=" ".join(str(about.get("description") or "").split()),
        based_on=str(about.get("based_on") or ""),
        builtin=builtin,
        checksum=checksum(folder),
    )


def available(problems: list | None = None) -> list[Profile]:
    """Built-in profiles first, then yours. Folders that aren't readable profiles are left
    out, and said why in ``problems`` (a list of (folder, reason)) if one is given."""
    found = []
    for root, builtin in ((builtin_dir(), True), (user_dir(), False)):
        if not root or not root.is_dir():
            continue
        for d in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if d.is_dir() and (d / "profile.yaml").is_file():
                try:
                    found.append(load(d, builtin))
                except ValueError as e:
                    if problems is not None:
                        problems.append((str(d), str(e)))
    return found


def find(key) -> Profile:
    """A profile by its folder, or by the name or folder name of an available one."""
    p = Path(str(key)).expanduser()
    if p.is_dir():
        return load(p)
    want = str(key).strip().casefold()
    for prof in available():
        if want in (prof.id.casefold(), prof.name.casefold()):
            return prof
    raise ValueError(f"There's no profile called {key}")


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-") or "profile"


def duplicate(src: Profile, name: str, where=None) -> Profile:
    """A copy of a profile to change, as version 1 of a new one, saying what it's based on."""
    if not name.strip():
        raise ValueError("Give the new profile a name.")
    root = Path(where) if where else user_dir()
    root.mkdir(parents=True, exist_ok=True)
    dest, n = root / slug(name), 2
    while dest.exists():
        dest, n = root / f"{slug(name)}-{n}", n + 1
    dest.mkdir()
    for f in FILES[1:]:
        if (src.path / f).is_file():
            shutil.copy2(src.path / f, dest / f)
    about = {"name": name.strip(), "version": 1, "based_on": src.label(),
             "description": src.description}  # fmt: skip
    (dest / "profile.yaml").write_text(
        '# A policy profile: see the README\'s "Policy profiles". Raise version when you\n'
        "# change a rule, so the app can say which version a batch was checked against.\n"
        + yaml.safe_dump(about, sort_keys=False, allow_unicode=True, width=96),
        encoding="utf-8",
    )
    return load(dest, builtin=False)


def pinned(out_dir) -> tuple[Profile, dict] | tuple[None, None]:
    """The profile a batch is held to, and when and why it was pinned."""
    folder = Path(out_dir) / PINNED
    if not (folder / PIN_META).is_file():
        return None, None
    meta = json.loads((folder / PIN_META).read_text(encoding="utf-8"))
    return load(folder, builtin=False), meta


def pin(profile: Profile, out_dir, history=None, reason="", who=None, log=print) -> dict:
    """Copy a profile beside a batch's results; every later step uses the copy. Pinning a
    different profile, or a new version, needs a reason, and keeps the old copy."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    folder = out_dir / PINNED
    current, old = pinned(out_dir)
    if current is not None:
        if current.checksum == profile.checksum and old.get("source") == str(profile.path):
            return old
        if not reason.strip():
            raise ValueError("Say why this batch is changing profiles; the old one is kept.")
        stamp = (old.get("pinned_at") or now()).replace(":", "").replace("+0000", "Z")
        (out_dir / ARCHIVE).mkdir(exist_ok=True)
        shutil.move(folder, out_dir / ARCHIVE / f"profile-{stamp}")
    elif folder.exists():  # a folder by that name that isn't a pin: keep it out of the way
        shutil.move(folder, out_dir / f"{PINNED}-{now().replace(':', '')}")
    folder.mkdir()
    for f in FILES:
        if (profile.path / f).is_file():
            shutil.copy2(profile.path / f, folder / f)
    meta = {
        "name": profile.name,
        "version": profile.version,
        "checksum": profile.checksum,
        "source": str(profile.path),
        "builtin": profile.builtin,
        "based_on": profile.based_on,
        "pinned_at": now(),
        "pinned_by": who or getpass.getuser(),
        "reason": reason.strip(),
        "replaces": f"{old['name']} v{old['version']}" if old else "",
    }
    (folder / PIN_META).write_text(json.dumps(meta, indent=2), encoding="utf-8")
    detail = f"Checked against {profile.label()}"
    if old:
        detail = f"Changed from {meta['replaces']} to {profile.label()}; {meta['reason']}"
    _append(Path(history or out_dir / "history.csv"), [
        _event("policy assignment", "", f"{PINNED}/", "", profile.checksum, "SIPright",
               meta["pinned_by"], "success", detail),
    ])  # fmt: skip
    log(detail)
    return meta


def status(out_dir) -> dict | None:
    """The pinned profile, and whether the one it was copied from has changed since."""
    prof, meta = pinned(out_dir)
    if prof is None:
        return None
    source = Path(meta.get("source") or "")
    state, latest = "missing", None
    if source.is_dir() and (source / "profile.yaml").is_file():
        try:
            latest = load(source)
            state = "same" if latest.checksum == meta["checksum"] else "changed"
        except ValueError:
            state = "unreadable"
    if prof.checksum != meta["checksum"]:
        state = "altered"  # the pinned copy itself was edited by hand
    return {**meta, "state": state, "latest": latest.view() if latest else None,
            "spec": str(prof.spec), "map": str(prof.map) if prof.map else ""}  # fmt: skip


def rules(out_dir, spec="", map_path="") -> tuple[str, str]:
    """The spec and map a step should use: the batch's pinned profile when it has one,
    otherwise the files given."""
    prof, _ = pinned(out_dir) if out_dir else (None, None)
    if prof is not None:
        return str(prof.spec), str(prof.map) if prof.map else ""
    return spec, map_path
