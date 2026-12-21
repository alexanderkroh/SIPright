"""Packages carry only bytes that match their evidence (issue #14).

A file replaced after its inventory (a rescan under the same name, the same size, its date
put back) must not go out under the old file's checksums. Each test builds its own batch in a
temporary folder: two single-file objects, a metadata sheet and a column map.
"""

import hashlib
import os
import zipfile
from pathlib import Path

import pytest

from sipright import csvio, inventory, package

quiet = {"log": lambda *_: None}
FORMS = ["zips", "manifests", "archivematica"]
MAP = """files: File Name
object_id: File Name
mods:
  - {column: Title, element: titleInfo/title}
manifest:
  title: Title
"""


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


def _inventory(tmp_path, root, md5=True) -> Path:
    inv = tmp_path / "results" / "inventory.csv"
    inventory.run(root, inv, md5=md5, **quiet)
    return inv


def _swap(path: Path, flip: int = 0) -> None:
    """Different bytes, the same length, the date put back: what size and date can't see."""
    st = path.stat()
    data = bytearray(path.read_bytes())
    data[flip] ^= 0xFF
    path.write_bytes(bytes(data))
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


def _digests(data: bytes) -> dict:
    return {"md5": hashlib.md5(data).hexdigest(), "sha256": hashlib.sha256(data).hexdigest()}


def _exported(out: Path, form: str, oid: str) -> dict[str, bytes]:
    """The payload as it went out: name -> bytes."""
    if form == "zips":
        with zipfile.ZipFile(out / f"{oid}.zip") as z:
            return {n: z.read(n) for n in z.namelist() if n.endswith(".tif")}
    folder = out / oid / oid if form == "archivematica" else out / oid
    return {p.name: p.read_bytes() for p in folder.glob("*.tif")}


def _listed(out: Path, form: str, oid: str) -> dict[str, str]:
    """The SHA-256 each payload file is listed under in the package itself."""
    if form == "zips":
        with zipfile.ZipFile(out / f"{oid}.zip") as z:
            text = z.read("checksums.sha256").decode()
        return {line.split("  ", 1)[1]: line.split("  ", 1)[0] for line in text.splitlines()}
    if form == "archivematica":
        text = (out / oid / "metadata" / "checksum.sha256").read_text()
        return {line.split("  ", 1)[1].split("/", 1)[1]: line.split("  ", 1)[0]
                for line in text.splitlines()}  # fmt: skip
    found = {}
    for line in (out / f"{oid}.checkm").read_text().splitlines():
        if line.startswith("#"):
            continue
        cells = line.split(" | ")
        if cells[5].endswith(".tif"):
            found[cells[5]] = cells[2]
    return found


def _report(out: Path) -> dict[str, dict]:
    return {r["object_id"]: r for r in csvio.read(out / "packages.csv")}


def _batch_manifest(out: Path) -> str:
    """The batch manifest(s) write_batches makes: batch-manifest.checkm, or -1, -2 ..."""
    return "".join(p.read_text() for p in sorted(out.glob("batch-manifest*.checkm")))


def _assert_batch(out: Path, form: str, made: set, failed: set) -> None:
    """The objects made are in this batch, and the failed ones aren't. Merritt's forms list
    them in the batch manifest; Archivematica has none, so each transfer is its own folder."""
    if form == "archivematica":
        assert not list(out.glob("batch-manifest*"))
        for oid in made:
            assert (out / oid / "metadata" / "checksum.sha256").is_file()
        return
    text = _batch_manifest(out)
    assert text.startswith("#%checkm_0.7")
    entries = [line.split(" | ")[5] for line in text.splitlines() if not line.startswith("#")]
    suffix = ".zip" if form == "zips" else ".checkm"
    assert sorted(entries) == sorted(f"{oid}{suffix}" for oid in made)
    assert not any(e.startswith(tuple(failed)) for e in entries) if failed else True


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("md5", [True, False], ids=["md5+sha256", "sha256 only"])
def test_a_file_replaced_after_its_inventory_is_not_packaged(batch, tmp_path, form, md5):
    root, sheet, mapping = batch
    inv = _inventory(tmp_path, root, md5=md5)
    before = inv.read_bytes()
    evidence = {r["path"]: r for r in csvio.read(inv)}
    _swap(root / "obj2.tif")
    out = tmp_path / "out"
    result = package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)

    assert result["made"] == 1 and result["problems"] == 1
    report = _report(out)
    bad = report["obj2"]
    assert not bad["package"]
    assert "obj2.tif" in bad["problem"] and "inventory" in bad["problem"]
    _assert_batch(out, form, made={"obj1"}, failed={"obj2"})
    assert not (out / "obj2.zip").exists() and not (out / "obj2").exists()
    assert not (out / "obj2.checkm").exists()
    assert not [p for p in out.rglob("*") if ".part" in p.name]  # nothing half-made left

    # The good object went out with bytes that match the inventory, and lists them so
    good = report["obj1"]
    assert good["package"] and not good["problem"]
    assert "verified against the inventory" in good["fixity"]
    payload = _exported(out, form, "obj1")
    assert set(payload) == {"obj1.tif"}
    sums = _digests(payload["obj1.tif"])
    assert sums["sha256"] == evidence["obj1.tif"]["sha256"]
    if md5:
        assert sums["md5"] == evidence["obj1.tif"]["md5"]
    assert _listed(out, form, "obj1") == {"obj1.tif": sums["sha256"]}
    assert inv.read_bytes() == before  # the approved inventory is never refreshed


@pytest.mark.parametrize("form", FORMS)
def test_without_an_inventory_digests_are_computed_and_said_so(batch, tmp_path, form):
    root, sheet, mapping = batch
    out = tmp_path / "out"
    result = package.run(root, sheet, mapping, out, form=form, **quiet)
    assert result["made"] == 2
    for oid in ("obj1", "obj2"):
        row = _report(out)[oid]
        assert "computed while packaging" in row["fixity"]
        assert "verified" not in row["fixity"]
        data = _exported(out, form, oid)[f"{oid}.tif"]
        assert data == (root / f"{oid}.tif").read_bytes()
        assert _listed(out, form, oid) == {f"{oid}.tif": _digests(data)["sha256"]}
    _assert_batch(out, form, made={"obj1", "obj2"}, failed=set())


@pytest.mark.parametrize("form", FORMS)
def test_a_missing_digest_is_computed_and_the_rest_compared(batch, tmp_path, form):
    root, sheet, mapping = batch
    inv = _inventory(tmp_path, root)
    rows = csvio.read(inv)
    for r in rows:
        if r["path"] == "obj1.tif":
            r["sha256"] = r["md5"] = ""
    csvio.write(inv, rows, list(rows[0]))
    out = tmp_path / "out"
    assert package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)["made"] == 2
    report = _report(out)
    assert "computed while packaging" in report["obj1"]["fixity"]
    assert "verified against the inventory" in report["obj2"]["fixity"]
    data = _exported(out, form, "obj1")["obj1.tif"]
    assert _listed(out, form, "obj1") == {"obj1.tif": _digests(data)["sha256"]}


@pytest.mark.parametrize("form", FORMS)
def test_a_file_that_cant_be_read_fails_its_object_only(batch, tmp_path, form, monkeypatch):
    root, sheet, mapping = batch
    inv = _inventory(tmp_path, root)
    real = package._blocks

    def failing(path):
        if Path(path).name == "obj2.tif":
            raise OSError(5, "Input/output error")
        yield from real(path)

    monkeypatch.setattr(package, "_blocks", failing)
    out = tmp_path / "out"
    result = package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)
    assert result["made"] == 1
    bad = _report(out)["obj2"]
    assert not bad["package"] and "obj2.tif" in bad["problem"]
    assert "Input/output error" in bad["problem"]
    assert _report(out)["obj1"]["package"]


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("with_inventory", [True, False], ids=["inventory", "no inventory"])
def test_a_file_changed_while_being_packaged_fails(batch, tmp_path, form, with_inventory,
                                                   monkeypatch):  # fmt: skip
    """The file changes after its object was assembled, before its bytes are read: without an
    inventory, no digest could catch it, so the change itself must."""
    root, sheet, mapping = batch
    inv = _inventory(tmp_path, root) if with_inventory else None
    real = package._blocks

    def changing(path):
        if Path(path).name == "obj2.tif":
            target = root / "obj2.tif"
            target.write_bytes(target.read_bytes()[:-1] + b"!")
            os.utime(target, ns=(1, 1_000_000_000))  # a different date
        yield from real(path)

    monkeypatch.setattr(package, "_blocks", changing)
    out = tmp_path / "out"
    result = package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)
    assert result["made"] == 1
    bad = _report(out)["obj2"]
    assert not bad["package"] and "obj2.tif" in bad["problem"]
    if not with_inventory:
        assert "changed while" in bad["problem"]


def _replace(path: Path, flip: int = 0) -> None:
    """A rescan saved as a new file in place of the old (as most software saves): the same
    length, the date put back, but a new file, not the old one rewritten."""
    st = path.stat()
    data = bytearray(path.read_bytes())
    data[flip] ^= 0xFF
    new = path.with_name(path.name + ".new")
    new.write_bytes(bytes(data))
    os.replace(new, path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


@pytest.mark.parametrize("form", FORMS)
def test_an_earlier_good_package_is_kept_when_a_rerun_fails(batch, tmp_path, form):
    root, sheet, mapping = batch
    inv = _inventory(tmp_path, root)
    out = tmp_path / "out"
    assert package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)["made"] == 2
    earlier = {p.relative_to(out): p.read_bytes() for p in out.rglob("*")
               if p.is_file() and "obj2" in str(p.relative_to(out))}  # fmt: skip
    assert earlier
    _replace(root / "obj2.tif")
    result = package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)
    assert result["made"] == 1
    after = {p.relative_to(out): p.read_bytes() for p in out.rglob("*")
             if p.is_file() and "obj2" in str(p.relative_to(out))}  # fmt: skip
    assert after == earlier  # left exactly as the earlier run made it
    bad = _report(out)["obj2"]
    assert not bad["package"] and "earlier run is unchanged" in bad["problem"]
    _assert_batch(out, form, made={"obj1"}, failed={"obj2"})


@pytest.mark.parametrize("form", ["manifests", "archivematica"])
def test_an_earlier_package_sharing_a_rewritten_file_is_reported_not_kept(batch, tmp_path, form):
    """Manifests and transfers hard-link their files to the batch's. A file rewritten in
    place changes the earlier package too: it can't be kept, so it's said plainly."""
    root, sheet, mapping = batch
    inv = _inventory(tmp_path, root)
    out = tmp_path / "out"
    package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)
    _swap(root / "obj2.tif")  # rewritten in place: the same file, new bytes
    package.run(root, sheet, mapping, out, inventory=inv, form=form, **quiet)
    bad = _report(out)["obj2"]
    assert not bad["package"]
    assert "no longer matches its own checksums" in bad["problem"]
    assert "obj2.tif" in bad["problem"].split("earlier run")[1] and "don't use it" in bad["problem"]
    assert "unchanged" not in bad["problem"]


def test_an_earlier_zip_is_kept_even_when_the_file_is_rewritten_in_place(batch, tmp_path):
    root, sheet, mapping = batch
    inv = _inventory(tmp_path, root)
    out = tmp_path / "out"
    package.run(root, sheet, mapping, out, inventory=inv, **quiet)
    earlier = (out / "obj2.zip").read_bytes()
    _swap(root / "obj2.tif")
    package.run(root, sheet, mapping, out, inventory=inv, **quiet)
    assert (out / "obj2.zip").read_bytes() == earlier  # a zip holds its own copy
    assert "earlier run is unchanged" in _report(out)["obj2"]["problem"]
