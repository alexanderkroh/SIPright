"""Regressions from the review of #17 (issue #14): what verification at export missed.

Each builds its own batch in a temporary folder. Helpers are shared with test_export_fixity.
"""

import errno
import zipfile
from pathlib import Path

import pytest
from test_export_fixity import (
    MAP,
    _assert_batch,
    _digests,
    _exported,
    _inventory,
    _replace,
    _report,
    _swap,
    quiet,
)

from sipright import csvio, package


@pytest.fixture
def pair(tmp_path):
    """One object of two files, a.tif and b.tif, and a second object of one, c.tif."""
    root = tmp_path / "pair"
    root.mkdir()
    for name in ("a", "b", "c"):
        (root / f"{name}.tif").write_bytes(f"{name} file ".encode() * 1000)
    sheet = tmp_path / "pair.csv"
    csvio.write(sheet, [{"Identifier": "ab", "File Name": "a.tif|b.tif", "Title": "Pair"},
                        {"Identifier": "c", "File Name": "c.tif", "Title": "Single"}],
                ["Identifier", "File Name", "Title"])  # fmt: skip
    mapping = tmp_path / "pair.yaml"
    mapping.write_text(MAP.replace("object_id: File Name", "object_id: Identifier"))
    return root, sheet, mapping


@pytest.fixture
def batch(tmp_path):
    root = tmp_path / "batch"
    root.mkdir()
    (root / "obj1.tif").write_bytes(b"first object " * 1000)
    (root / "obj2.tif").write_bytes(b"second object " * 1000)
    sheet = tmp_path / "sheet.csv"
    csvio.write(sheet, [{"File Name": "obj1.tif", "Title": "One"},
                        {"File Name": "obj2.tif", "Title": "Two"}],
                ["File Name", "Title"])  # fmt: skip
    mapping = tmp_path / "map.yaml"
    mapping.write_text(MAP)
    return root, sheet, mapping


def _leftovers(out: Path) -> list:
    return [p for p in out.rglob("*") if ".part" in p.name or ".old" in p.name]


def _rewrite_when_read(monkeypatch, trigger: str, victim: Path):
    """When ``trigger`` is about to be read, rewrite ``victim`` in place: new bytes, the same
    length, its date put back. Only its change time shows it."""
    real = package._blocks

    def blocks(path):
        if Path(path).name == trigger:
            _swap(victim)
        yield from real(path)

    monkeypatch.setattr(package, "_blocks", blocks)


# ---- Finding 1: every staged file rechecked together before publication ------------------


@pytest.mark.parametrize("form", ["manifests", "archivematica"])
def test_a_file_changed_after_its_own_check_stops_its_object(pair, tmp_path, form, monkeypatch):
    """a.tif is verified, then rewritten in place while b.tif is read. Its staged copy is a
    hard link to it, so without a recheck the object would go out with a.tif's new bytes
    under its old checksums."""
    root, sheet, mapping = pair
    inv = _inventory(tmp_path, root)
    _rewrite_when_read(monkeypatch, "b.tif", root / "a.tif")
    out = tmp_path / "out"
    result = package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)
    assert result["made"] == 1 and result["problems"] == 1
    bad = _report(out)["ab"]
    assert not bad["package"] and "a.tif" in bad["problem"] and "changed" in bad["problem"]
    assert not (out / "ab").exists() and not (out / "ab.checkm").exists()
    assert not _leftovers(out)
    _assert_batch(out, form, made={"c"}, failed={"ab"})


def test_a_zip_holds_the_bytes_it_verified_whatever_happens_after(pair, tmp_path, monkeypatch):
    """A zip holds its own copy, so a source changed after its entry was written can't
    change the package: it goes out with the verified bytes."""
    root, sheet, mapping = pair
    inv = _inventory(tmp_path, root)
    evidence = {r["path"]: r["sha256"] for r in csvio.read(inv)}
    _rewrite_when_read(monkeypatch, "b.tif", root / "a.tif")
    out = tmp_path / "out"
    assert package.run(root, sheet, mapping, out, inventory=inv, **quiet)["made"] == 2
    payload = _exported(out, "zips", "ab")
    assert _digests(payload["a.tif"])["sha256"] == evidence["a.tif"]


# ---- Finding 2: source and destination failures per object, told apart ------------------


def _no_link(monkeypatch):
    """As if the package folder were on another drive: no hard links, so files are copied."""

    def link(src, dst, *a, **k):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(package.os, "link", link)


@pytest.mark.parametrize("form", ["manifests", "archivematica"])
def test_copies_across_drives_are_verified_and_separate(batch, tmp_path, form, monkeypatch):
    root, sheet, mapping = batch
    inv = _inventory(tmp_path, root)
    _no_link(monkeypatch)
    out = tmp_path / "out"
    assert package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)["made"] == 2
    placed = out / "obj1" / ("obj1/obj1.tif" if form == "archivematica" else "obj1.tif")
    assert not placed.samefile(root / "obj1.tif")
    assert placed.read_bytes() == (root / "obj1.tif").read_bytes()
    assert "verified against the inventory" in _report(out)["obj1"]["fixity"]


@pytest.mark.parametrize("form", ["manifests", "archivematica"])
def test_a_source_unreadable_while_copied_fails_only_its_object(batch, tmp_path, form,
                                                                monkeypatch):  # fmt: skip
    """The cross-drive copy can't read the first source. That object fails with the path and
    cause, the next one is still made, and on a fresh run packages.csv is written."""
    root, sheet, mapping = batch
    inv = _inventory(tmp_path, root)
    _no_link(monkeypatch)
    real = package._blocks

    def blocks(path):
        if Path(path).name == "obj1.tif":
            raise PermissionError(errno.EACCES, "Permission denied")
        yield from real(path)

    monkeypatch.setattr(package, "_blocks", blocks)
    real_copy = package.shutil.copy2

    def copy2(src, dst, *a, **k):  # the reviewer's case: the copy itself can't read it
        if Path(src).name == "obj1.tif":
            raise PermissionError(errno.EACCES, "Permission denied", str(src))
        return real_copy(src, dst, *a, **k)

    monkeypatch.setattr(package.shutil, "copy2", copy2)
    out = tmp_path / "out"
    result = package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)
    assert result["made"] == 1
    bad = _report(out)["obj1"]["problem"]
    assert "obj1.tif couldn't be read" in bad and "Permission denied" in bad
    assert _report(out)["obj2"]["package"]
    assert not _leftovers(out)
    _assert_batch(out, form, made={"obj2"}, failed={"obj1"})


def test_a_source_gone_before_its_zip_entry_fails_only_its_object(batch, tmp_path,
                                                                  monkeypatch):  # fmt: skip
    """obj1.tif is removed just before its zip entry is made, on a fresh run."""
    root, sheet, mapping = batch
    inv = _inventory(tmp_path, root)
    real = zipfile.ZipInfo.from_file

    def from_file(filename, *a, **k):
        if Path(filename).name == "obj1.tif":
            Path(filename).unlink()
        return real(filename, *a, **k)

    monkeypatch.setattr(zipfile.ZipInfo, "from_file", staticmethod(from_file))
    out = tmp_path / "out"
    result = package.run(root, sheet, mapping, out, inventory=inv, **quiet)
    assert result["made"] == 1
    bad = _report(out)["obj1"]["problem"]
    assert "obj1.tif couldn't be read" in bad and "No such file" in bad
    assert not (out / "obj1.zip").exists() and not _leftovers(out)
    _assert_batch(out, "zips", made={"obj2"}, failed={"obj1"})


@pytest.mark.parametrize("form", ["manifests", "archivematica"])
def test_a_package_that_cant_be_written_is_told_apart_from_a_bad_source(batch, tmp_path, form,
                                                                        monkeypatch):  # fmt: skip
    """The source reads fine, but the package folder can't take the copy."""
    root, sheet, mapping = batch
    inv = _inventory(tmp_path, root)
    _no_link(monkeypatch)
    real = package._open_out

    class Full:
        def __init__(self, fh):
            self.fh = fh

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.fh.close()

        def write(self, block):
            raise OSError(errno.ENOSPC, "No space left on device")

    def open_out(path):
        fh = real(path)
        return Full(fh) if Path(path).name == "obj1.tif" else fh

    monkeypatch.setattr(package, "_open_out", open_out)
    out = tmp_path / "out"
    assert package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)["made"] == 1
    bad = _report(out)["obj1"]["problem"]
    assert "obj1.tif couldn't be written to the package" in bad
    assert "No space left" in bad and "couldn't be read" not in bad
    assert not _leftovers(out)


# ---- Finding 3: putting a package in place is all or nothing -----------------------------


def _tree(path: Path) -> dict:
    if path.is_file():
        return {path.name: path.read_bytes()}
    return {p.relative_to(path).as_posix(): p.read_bytes() for p in path.rglob("*") if p.is_file()}


@pytest.mark.parametrize(
    "form,fail_at",
    [("manifests", k) for k in (1, 2, 3, 4)]
    + [("archivematica", k) for k in (1, 2)]
    + [("zips", k) for k in (1, 2)],
)
def test_a_failed_replacement_puts_the_earlier_package_back(batch, tmp_path, form, fail_at,
                                                            monkeypatch):  # fmt: skip
    """obj1 is packaged, then rescanned (a new file), the batch checked again, and packaged
    again; putting the new package in place fails at one rename or another. The earlier
    package, and for a manifest both its folder and its .checkm, must be as it was."""
    root, sheet, mapping = batch
    out = tmp_path / "out"
    inv = _inventory(tmp_path, root)
    assert package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)["made"] == 2
    names = ("obj1", "obj1.checkm", "obj1.zip")
    earlier = {n: _tree(out / n) for n in names if (out / n).exists()}
    assert earlier
    _replace(root / "obj1.tif")
    inv = _inventory(tmp_path, root)  # checked again: the new file is the one on record
    real, calls = package._move, []

    def move(src, dst):
        if "obj1" in Path(dst).name or "obj1" in Path(src).name:
            calls.append((src, dst))
            if len(calls) == fail_at:
                raise OSError(errno.EIO, "Input/output error")
        return real(src, dst)

    monkeypatch.setattr(package, "_move", move)
    result = package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)
    assert len(calls) >= fail_at  # the failure happened at the rename it was meant to
    assert result["made"] == 1
    bad = _report(out)["obj1"]["problem"]
    assert "couldn't be put in place" in bad and "earlier run is unchanged" in bad
    assert {n: _tree(out / n) for n in earlier} == earlier  # byte for byte, both halves
    assert not _leftovers(out)
    _assert_batch(out, form, made={"obj2"}, failed={"obj1"})


# ---- Codex: an earlier package is judged by its own checksums, not by sharing a file -----


@pytest.mark.parametrize("form", ["manifests", "archivematica"])
def test_an_untouched_earlier_package_isnt_called_damaged(pair, tmp_path, form):
    """b.tif is rescanned as a new file; a.tif is unchanged and still shares its inode with
    the earlier package. That earlier package is intact, and said to be."""
    root, sheet, mapping = pair
    inv = _inventory(tmp_path, root)
    out = tmp_path / "out"
    package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)
    earlier = _tree(out / "ab")
    _replace(root / "b.tif")
    package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)
    bad = _report(out)["ab"]["problem"]
    assert "b.tif isn't the file in the inventory" in bad
    assert "earlier run is unchanged" in bad and "don't use it" not in bad
    assert _tree(out / "ab") == earlier


@pytest.mark.parametrize("form", ["manifests", "archivematica"])
def test_an_earlier_package_damaged_through_a_link_names_the_damaged_file(pair, tmp_path, form):
    root, sheet, mapping = pair
    inv = _inventory(tmp_path, root)
    out = tmp_path / "out"
    package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)
    _swap(root / "b.tif")  # rewritten in place: the earlier package's b.tif is this file
    package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)
    bad = _report(out)["ab"]["problem"]
    about_earlier = bad.split("earlier run")[1]
    assert "no longer matches its own checksums" in about_earlier and "b.tif" in about_earlier
    assert "a.tif" not in about_earlier and "don't use it" in about_earlier


# ---- second review of #17 ---------------------------------------------------------------


def _rewrite_after_read(monkeypatch, name: str, victim: Path):
    """Once ``name`` has been read to its end, rewrite ``victim`` in place (a block already
    read), its date put back, before the read is over."""
    real = package._blocks

    def blocks(path):
        yield from real(path)
        if Path(path).name == name:
            _swap(victim)

    monkeypatch.setattr(package, "_blocks", blocks)


@pytest.mark.parametrize("form", ["manifests", "archivematica"])
def test_a_block_rewritten_during_its_own_read_is_caught(batch, tmp_path, form, monkeypatch):
    """Second review, 1: obj1.tif is rewritten in place, in a block already read, with its
    date put back, before its read finishes. Its published (linked) copy would then differ
    from the SHA-256 recorded for it."""
    root, sheet, mapping = batch
    inv = _inventory(tmp_path, root)
    _rewrite_after_read(monkeypatch, "obj1.tif", root / "obj1.tif")
    out = tmp_path / "out"
    result = package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)
    assert result["made"] == 1
    bad = _report(out)["obj1"]["problem"]
    assert "obj1.tif changed while being packaged" in bad
    assert not (out / "obj1").exists() and not _leftovers(out)
    _assert_batch(out, form, made={"obj2"}, failed={"obj1"})


@pytest.mark.parametrize("form", ["manifests", "archivematica"])
def test_whatever_is_published_matches_what_it_records(batch, tmp_path, form, monkeypatch):
    """The same, without an inventory to compare with: nothing may go out whose bytes
    differ from the checksums it's published under."""
    root, sheet, mapping = batch
    _rewrite_after_read(monkeypatch, "obj1.tif", root / "obj1.tif")
    out = tmp_path / "out"
    package.run(root, sheet, mapping, out, form=form, **quiet)
    for oid in ("obj1", "obj2"):
        if _report(out)[oid]["package"]:
            data = _exported(out, form, oid)
            listed = {n: d for n, d in _listed_sha256(out, form, oid).items()}
            assert {n: _digests(b)["sha256"] for n, b in data.items()} == listed
    assert not _report(out)["obj1"]["package"]


def _listed_sha256(out, form, oid):
    from test_export_fixity import _listed

    return _listed(out, form, oid)


@pytest.mark.parametrize("form", ["zips", "manifests", "archivematica"])
def test_a_copy_or_zip_entry_catches_its_source_rewritten_while_read(batch, tmp_path, form,
                                                                    monkeypatch):  # fmt: skip
    """A source rewritten during its read is caught when it's copied (across drives) or
    written into a zip too, without an inventory: what was read may be neither version."""
    root, sheet, mapping = batch
    if form != "zips":
        _no_link(monkeypatch)
    _rewrite_after_read(monkeypatch, "obj1.tif", root / "obj1.tif")
    out = tmp_path / "out"
    assert package.run(root, sheet, mapping, out, form=form, **quiet)["made"] == 1
    assert "obj1.tif changed while being packaged" in _report(out)["obj1"]["problem"]


def test_an_unreadable_file_found_while_assembling_isnt_left_packaged(app_batch):
    """Second review, 2: in the app, both objects are packaged; on the rerun, obj1.tif
    can't even be examined (its first stat fails). packages.csv says so, and the app no
    longer counts obj1 as packaged, keeping its earlier packaging as history."""
    run, rec, monkeypatch = app_batch
    run()
    first = rec()["packaged"]["obj1"]
    real = package._state

    def state(path):
        if Path(path).name == "obj1.tif":
            raise PermissionError(errno.EACCES, "Permission denied", str(path))
        return real(path)

    monkeypatch.setattr(package, "_state", state)
    result = run()
    assert result["failed"] == ["obj1"]
    now = rec()
    assert set(now["packaged"]) == {"obj2"}
    assert "obj1.tif couldn't be read" in now["package_failed"]["obj1"]["problem"]
    assert now["package_failed"]["obj1"]["earlier"] == first


@pytest.fixture
def app_batch(batch, tmp_path, monkeypatch):
    """The two-object batch packaged through the app's run_package, with a submission
    record, as the guided screens do."""
    from sipright import app as appmod
    from sipright import submission

    root, sheet, mapping = batch
    results = tmp_path / "results"
    results.mkdir()
    _inventory(tmp_path, root)
    submission.update(results, folder=str(root), sheet=str(sheet))

    class Job:
        def log(self, *a):
            pass

    def run():
        return appmod.run_package(Job(), str(root), str(results), str(sheet), str(mapping))

    return run, lambda: submission.read(results), monkeypatch


def test_a_restore_that_keeps_failing_says_exactly_what_to_put_back(batch, tmp_path,
                                                                   monkeypatch):  # fmt: skip
    """Second review, 3: every rename onto obj1.checkm fails, the rollback's included. The
    folder goes back; the manifest stays in its backup, and the report names that backup
    and where it belongs, not another one."""
    root, sheet, mapping = batch
    out = tmp_path / "out"
    inv = _inventory(tmp_path, root)
    package.run(root, sheet, mapping, out, inventory=inv, form="manifests", **quiet)
    folder, checkm = _tree(out / "obj1"), (out / "obj1.checkm").read_bytes()
    _replace(root / "obj1.tif")
    inv = _inventory(tmp_path, root)
    real = package._move

    def move(src, dst):
        if Path(dst).name == "obj1.checkm":
            raise OSError(errno.EIO, "Input/output error")
        return real(src, dst)

    monkeypatch.setattr(package, "_move", move)
    result = package.run(root, sheet, mapping, out, inventory=inv, form="manifests", **quiet)
    assert result["made"] == 1
    bad = _report(out)["obj1"]["problem"]
    backup = out / ".obj1.checkm.old"
    assert str(backup) in bad and str(out / "obj1.checkm") in bad
    assert ".obj1.old" not in bad and "unchanged" not in bad
    assert _tree(out / "obj1") == folder  # the folder went back
    assert backup.read_bytes() == checkm and not (out / "obj1.checkm").exists()
    _assert_batch(out, "manifests", made={"obj2"}, failed={"obj1"})

    # The next run mustn't delete that backup, the only copy of the earlier manifest
    monkeypatch.setattr(package, "_move", real)
    package.run(root, sheet, mapping, out, inventory=inv, form="manifests", **quiet)
    assert backup.read_bytes() == checkm
    again = _report(out)["obj1"]["problem"]
    assert str(backup) in again and "put it back" in again
