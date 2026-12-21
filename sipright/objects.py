"""Which files belong to a row of metadata.

A metadata sheet names each object's files in one column. Templates do this in different ways,
and all of these are understood:

- an exact file name: ``letter_0001.tif`` (a simple object);
- several names separated by ``|``: ``reel1.mkv|reel1.mp4``;
- an object name with no extension, standing for every file named after it with a sequence
  number: ``meap1234_bk_044`` for ``meap1234_bk_044_0001.tif``, ``_0002.tif`` ... (a complex,
  multi-page object, the way the MEAP template asks for it).

``companions`` (extensions, from the column map) brings in files that share an exact name's
stem: a sheet that lists ``reel1.mp4`` gets ``reel1.avi`` too, where an object is delivered as
a preservation file and an access file under one row. Names are matched without regard to case
or folders.
"""

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

DEFAULT_SEQUENCE = r"_(\d+)$"


@dataclass
class Found:
    """The files one name resolved to."""

    name: str
    files: list = field(default_factory=list)  # whatever was indexed: paths, rows ...
    complex: bool = False  # an object name standing for numbered files
    sequences: list[str] = field(default_factory=list)  # the numbers as written, in order
    companions: list = field(default_factory=list)


def split_names(cell: str | None) -> list[str]:
    """The names in a cell: separated by |, blanks and a lone "-" (a placeholder) dropped."""
    return [n.strip() for n in (cell or "").split("|") if n.strip() and n.strip() != "-"]


def _clean(name: str) -> str:
    return PurePosixPath(name.strip().replace("\\", "/")).name.lower()


def name_key(name: str) -> str:
    """A name as the Index looks it up: its last part, whatever its case."""
    return _clean(name)


class Index:
    """Files by name, for resolving the names in a sheet. ``items`` are (path, thing) pairs:
    the thing is what comes back (a Path, an inventory row)."""

    def __init__(self, items, sequence: str = DEFAULT_SEQUENCE, companions=()):
        self.by_name: dict[str, list] = {}
        self.by_stem: dict[str, list[tuple[str, object]]] = {}
        self.by_object: dict[str, list[tuple[str, object]]] = {}
        self.companions = {c.lower().lstrip(".") for c in companions or ()}
        seq = re.compile(sequence)
        for path, thing in items:
            name = _clean(str(path))
            p = PurePosixPath(name)
            self.by_name.setdefault(name, []).append(thing)
            self.by_stem.setdefault(p.stem, []).append((p.suffix.lstrip("."), thing))
            m = seq.search(p.stem)
            if m and m.start() > 0:
                obj = p.stem[: m.start()]
                self.by_object.setdefault(obj, []).append((m.group(1), thing))

    def resolve(self, name: str) -> Found:
        key = _clean(name)
        found = Found(name=name.strip())
        if key in self.by_name:
            found.files = list(self.by_name[key])
            p = PurePosixPath(key)
            if self.companions and p.suffix.lstrip(".") in self.companions:
                found.companions = [
                    thing
                    for ext, thing in self.by_stem.get(p.stem, [])
                    if ext != p.suffix.lstrip(".") and ext in self.companions
                ]
            return found
        if key in self.by_object:
            numbered = sorted(self.by_object[key], key=lambda st: (int(st[0]), st[0]))
            found.complex = True
            found.sequences = [s for s, _ in numbered]
            found.files = [thing for _, thing in numbered]
        return found


def sequence_problems(sequences: list[str], leading_zero: bool = False) -> list[str]:
    """What's wrong with an object's file numbers: gaps, repeats, mixed widths, and (if asked)
    no room left: the highest number should still begin with a 0 (_099, not _99)."""
    if not sequences:
        return []
    out = []
    numbers = [int(s) for s in sequences]
    widths = {len(s) for s in sequences}
    if len(widths) > 1:
        out.append(f"numbers of different widths ({', '.join(sorted(set(sequences))[:3])} ...)")
    repeated = sorted({n for n in numbers if numbers.count(n) > 1})
    if repeated:
        out.append(
            f"number{'s' if len(repeated) > 1 else ''} used twice: "
            f"{', '.join(map(str, repeated[:5]))}"
        )
    start = 0 if min(numbers) == 0 else 1
    missing = sorted(set(range(start, max(numbers) + 1)) - set(numbers))
    if missing:
        shown = ", ".join(map(str, missing[:5])) + (" ..." if len(missing) > 5 else "")
        out.append(f"missing {shown}")
    if leading_zero and max(len(s) for s in sequences) <= len(str(max(numbers))):
        width = len(str(max(numbers))) + 1
        out.append(f"no leading 0: numbers up to {max(numbers)} need {width} digits")
    return out
