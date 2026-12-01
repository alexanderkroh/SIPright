"""fix: proposals, careful application, the history, and the history in packages."""

import csv
import hashlib
import os
import zipfile
from pathlib import Path

import pytest

from backlog_kit import csvio, fixes, inventory, package
from backlog_kit.cli import main

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "specs/meap-example.yaml"
MAP = ROOT / "maps/meap-example.yaml"
quiet = {"log": lambda *_: None}
BOOK = "meap1234_bk_002/meap1234_bk_002"


def _propose(delivery, tmp_path, sheet=None):
    inventory.run(delivery, tmp_path / "inventory.csv", **quiet)
    return fixes.propose(tmp_path / "inventory.csv", SPEC, tmp_path / "fixes.csv",
                         sheet=sheet, map_path=MAP if sheet else None, **quiet)  # fmt: skip


def _ready(found):
    return {(f["fix"], f["path"], f.get("target") or "") for f in found if f["status"] == "ready"}


def test_proposals(delivery, tmp_path, sheet, needs_ffmpeg):
    found = _propose(delivery, tmp_path, sheet)
    assert _ready(found) == {
        ("quarantine", ".DS_Store", ""),
        ("quarantine", "Copy of meap1234_ph_0001.tif", ""),  # a copy: set aside, not renamed
        ("rename", "MEAP1234_ph_0004.TIF", "meap1234_ph_0004.tif"),
        ("rename", f"{BOOK}_1.tif", f"{BOOK}_001.tif"),
        ("rename", f"{BOOK}_2.tif", f"{BOOK}_002.tif"),
        ("move", "meap1234_bk_002/meap1234_ph_0010.tif", "meap1234_ph_0010.tif"),
        ("rewrap", "video/meap1234_reel_002.mov", "video/meap1234_reel_002.mkv"),
    }  # fmt: skip
    hand = {(f["path"], f["why"].split(":")[0]) for f in found if f["status"] == "by hand"}
    # What no tool should do: enlarge a scan, convert a JPEG, resample sound
    assert ("Old Scans/meap1234_ph_0002.tif", "400 to 600 dpi") in hand
    assert (
        "audio/meap1234_tasc_001_b.wav",
        "96 kHz recommended for the preservation master",
    ) in hand
    advice = [f["why"] for f in found if f["path"] == "photo.jpg"]
    assert any("Converting a JPEG to TIFF" in a for a in advice)
    assert not any("uncompressed from the master" in a for a in advice)  # remaking covers it
    # The .mov is rewrapped, and still needs an access copy: that advice isn't lost
    assert any(f["path"] == "video/meap1234_reel_002.mov" and "access copy" in f["why"]
               for f in found if f["status"] == "by hand")  # fmt: skip
    # Gaps can't be fixed by renaming: which page is missing?
    assert not any("meap1234_bk_001" in f["path"] for f in found if f["fix"] == "rename")
    rows = csvio.read(tmp_path / "fixes.csv")
    assert rows[0].keys() >= {"id", "fix", "status", "path", "target", "why", "approve"}
    assert all(len(r["sha256"]) == 64 for r in rows if r["status"] == "ready")


def test_without_ffmpeg_the_command_is_given(delivery, tmp_path, monkeypatch, needs_ffmpeg):
    inventory.run(delivery, tmp_path / "inventory.csv", **quiet)  # read with FFmpeg
    monkeypatch.setattr(fixes, "tools", lambda: {"ffmpeg": None})
    found = fixes.propose(tmp_path / "inventory.csv", SPEC, tmp_path / "fixes.csv", **quiet)
    (rewrap,) = [f for f in found if f["fix"] == "rewrap"]
    assert rewrap["status"] == "needs a tool"
    assert rewrap["command"] == ('ffmpeg -i "meap1234_reel_002.mov" -map 0:v -map 0:a? '
                                 '-c copy "meap1234_reel_002.mkv"')  # fmt: skip
    assert "brew install ffmpeg" in rewrap["why"]


def test_a_name_thats_taken_is_left_to_a_person(tmp_path):
    from conftest import _tif

    root = tmp_path / "batch"
    _tif(root / "Scan_0001.tif")
    _tif(root / "scan_0001.tif")  # what the first would become
    found = _propose(root, tmp_path)
    assert not [f for f in found if f["fix"] == "rename"]
    (taken,) = [f for f in found if f["path"] == "Scan_0001.tif"]
    assert taken["status"] == "by hand" and "that name is taken" in taken["why"]


def test_tidy_names():
    assert fixes.tidy_name("Copy of Scan (1).TIF") == "copy_of_scan_1.tif"
    assert fixes.tidy_name("Lettre-à-Mamadou  02.Tif") == "lettre_a_mamadou_02.tif"


def test_apply(delivery, tmp_path, sheet, needs_ffmpeg):
    found = _propose(delivery, tmp_path, sheet)
    ids = [f["id"] for f in found if f["status"] == "ready"]
    history = tmp_path / "history.csv"
    before = {p.relative_to(delivery).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in delivery.rglob("*") if p.is_file()}  # fmt: skip

    dry = fixes.apply(delivery, tmp_path / "fixes.csv", history, ids=ids, **quiet)
    assert dry["would do"] == 7 and not history.exists()
    assert (delivery / "MEAP1234_ph_0004.TIF").exists()  # a dry run changes nothing

    done = fixes.apply(delivery, tmp_path / "fixes.csv", history, do=True, ids=ids, sheet=sheet,
                       map_path=MAP, out_dir=tmp_path, **quiet)  # fmt: skip
    assert done["done"] == 7 and done["failed"] == 0
    after = {p.relative_to(delivery).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in delivery.rglob("*") if p.is_file()}  # fmt: skip
    # Renamed and moved: the same contents under the new name
    assert after["meap1234_ph_0004.tif"] == before["MEAP1234_ph_0004.TIF"]
    assert (
        after["meap1234_bk_002/meap1234_bk_002_001.tif"]
        == before["meap1234_bk_002/meap1234_bk_002_1.tif"]
    )
    assert after["meap1234_ph_0010.tif"] == before["meap1234_bk_002/meap1234_ph_0010.tif"]
    # Set aside, not deleted: quarantine holds the originals, unchanged
    assert after["_removed/.DS_Store"] == before[".DS_Store"]
    assert after["_removed/video/meap1234_reel_002.mov"] == before["video/meap1234_reel_002.mov"]
    assert "video/meap1234_reel_002.mkv" in after and "video/meap1234_reel_002.mov" not in after
    assert fixes._packets(delivery / "video/meap1234_reel_002.mkv") == fixes._packets(
        delivery / "_removed/video/meap1234_reel_002.mov"
    )
    assert not list(delivery.rglob("*backlog-kit*"))  # no half-made files left behind

    events = csvio.read(history)
    assert [e["type"] for e in events].count("filename change") == 4
    assert {e["type"] for e in events} == {"quarantine", "filename change", "migration"}
    mig = next(e for e in events if e["type"] == "migration")
    assert mig["program"].startswith("FFmpeg") and "identical to the original's" in mig["detail"]
    assert mig["sha256"] == before["video/meap1234_reel_002.mov"]
    assert mig["new_sha256"] == after["video/meap1234_reel_002.mkv"]
    assert all(e["outcome"] == "success" and e["approved_by"] for e in events)
    assert done["sheet"] is None  # no renamed file is named in this sheet

    # The next inventory leaves quarantine out: those files have left the batch
    inventory.run(delivery, tmp_path / "again.csv", **quiet)
    assert not any(r["path"].startswith("_removed/") for r in csvio.read(tmp_path / "again.csv"))


def test_a_file_changed_since_the_inventory_is_left_alone(delivery, tmp_path):
    found = _propose(delivery, tmp_path)
    (rename,) = [f for f in found if f["path"] == "MEAP1234_ph_0004.TIF"]
    (delivery / "MEAP1234_ph_0004.TIF").write_bytes(b"edited since")
    history = tmp_path / "history.csv"
    done = fixes.apply(delivery, tmp_path / "fixes.csv", history, do=True, ids=[rename["id"]],
                       **quiet)  # fmt: skip
    assert done["failed"] == 1 and (delivery / "MEAP1234_ph_0004.TIF").exists()
    (event,) = csvio.read(history)
    assert event["outcome"] == "failure" and "changed since the inventory" in event["detail"]


def test_approval_from_the_csv(delivery, tmp_path):
    _propose(delivery, tmp_path)
    rows = csvio.read(tmp_path / "fixes.csv")
    for r in rows:
        r["approve"] = "yes" if r["path"] == ".DS_Store" else ""
    csvio.write(tmp_path / "fixes.csv", rows, fixes.FIELDS)
    done = fixes.apply(delivery, tmp_path / "fixes.csv", tmp_path / "h.csv", do=True, **quiet)
    assert done["done"] == 1 and (delivery / "_removed/.DS_Store").exists()
    assert (delivery / "MEAP1234_ph_0004.TIF").exists()  # not approved, not done


def test_a_rename_that_only_changes_case(tmp_path):
    # On a Mac or Windows drive, "A.TIF" and "a.tif" are the same file: the rename goes round.
    src = tmp_path / "A.TIF"
    src.write_bytes(b"scan")
    same = tmp_path / "a.tif"
    os.link(src, same)  # stands in for a drive that ignores case
    fixes._move(src, same)
    assert same.read_bytes() == b"scan" and not src.exists()
    with pytest.raises(ValueError, match="there already"):
        other = tmp_path / "b.tif"
        other.write_bytes(b"x")
        fixes._move(other, same)


def test_the_sheet_is_corrected_in_a_copy(delivery, tmp_path, needs_ffmpeg):
    import openpyxl
    from conftest import make_sheet

    for name in ("metadata.csv", "metadata.xlsx"):
        here = tmp_path / name.replace(".", "_")
        here.mkdir()
        batch = here / "delivery"
        import shutil

        shutil.copytree(delivery, batch)
        sheet = make_sheet(here / name)
        row = ["MEAP1234_ph_0004.TIF | meap1234_ph_0001.tif", "2", "PH-4", "Pair"]
        if name.endswith(".csv"):
            with sheet.open("a", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerow(row)
        else:
            wb = openpyxl.load_workbook(sheet)
            wb["Template"].append(row)
            wb.save(sheet)
        original = sheet.read_bytes()
        found = _propose(batch, here, sheet)
        ids = [f["id"] for f in found if f["fix"] == "rename" and "0004" in f["path"]]
        done = fixes.apply(batch, here / "fixes.csv", here / "history.csv", do=True, ids=ids,
                           sheet=sheet, map_path=MAP, out_dir=here, **quiet)  # fmt: skip
        assert sheet.read_bytes() == original  # the original sheet isn't touched
        corrected = Path(done["sheet"])
        assert corrected.name == f"metadata.corrected{sheet.suffix}"
        names = [n for r in csvio.read_sheet(corrected, expect="File Name",
                                             sheet="Template").rows
                 for n in [r["* File Name"]]]  # fmt: skip
        assert "meap1234_ph_0004.tif | meap1234_ph_0001.tif" in names
        event = csvio.read(here / "history.csv")[-1]
        assert event["type"] == "metadata modification" and event["new_path"] == str(corrected)


def test_packages_carry_their_history(delivery, tmp_path, sheet, needs_ffmpeg):
    import pytest as _pytest

    etree = _pytest.importorskip("lxml.etree")
    from test_steps import _mets_schema

    _, schema = _mets_schema()
    found = _propose(delivery, tmp_path, sheet)
    fixes.apply(delivery, tmp_path / "fixes.csv", tmp_path / "history.csv", do=True,
                ids=[f["id"] for f in found if f["status"] == "ready"], **quiet)  # fmt: skip
    inventory.run(delivery, tmp_path / "inventory.csv", **quiet)  # the history is beside it
    out = tmp_path / "packages"
    package.run(delivery, sheet, MAP, out, inventory=tmp_path / "inventory.csv", **quiet)
    doc = etree.fromstring(zipfile.ZipFile(out / "meap1234_bk_002.zip").read("mets.xml"))
    assert schema.validate(doc), schema.error_log
    ns = {"m": "http://www.loc.gov/METS/", "p": "http://www.loc.gov/premis/v3"}
    events = doc.findall(".//m:digiprovMD/m:mdWrap[@MDTYPE='PREMIS:EVENT']//p:event", ns)
    assert len(events) == 2  # one rename for each page
    assert [e.findtext("p:eventType", namespaces=ns) for e in events] == ["filename change"] * 2
    first = events[0]
    assert [c.tag.split("}")[1] for c in first] == [  # PREMIS 3's order
        "eventIdentifier", "eventType", "eventDateTime", "eventDetailInformation",
        "eventOutcomeInformation", "linkingAgentIdentifier", "linkingAgentIdentifier",
        "linkingObjectIdentifier", "linkingObjectIdentifier",
    ]  # fmt: skip
    assert first.findtext("p:eventOutcomeInformation/p:eventOutcome", namespaces=ns) == "success"
    roles = [r.text for r in first.findall("p:linkingAgentIdentifier/p:linkingAgentRole", ns)]
    assert roles == ["executing program", "authorizer"]
    files = doc.findall(".//m:file", ns)
    assert [f.get("ADMID") for f in files] == ["EVENT1", "EVENT2"]
    # An object nothing was done to has no history section
    plain = etree.fromstring(zipfile.ZipFile(out / "meap1234_ph_0001.zip").read("mets.xml"))
    assert plain.find(".//m:amdSec", ns) is None


def test_a_rewrapped_files_history_reaches_back_to_its_original():
    history = [
        {"event": "1", "when": "1", "type": "migration", "path": "v/a.mov", "new_path": "v/a.mkv"},
        {"event": "2", "when": "2", "type": "quarantine", "path": "v/a.mov",
         "new_path": "_removed/v/a.mov"},
        {"event": "3", "when": "3", "type": "quarantine", "path": "other.tif",
         "new_path": "_removed/other.tif"},
    ]  # fmt: skip
    assert [e["event"] for e in fixes.events_for("v/a.mkv", history)] == ["1", "2"]
    assert fixes.events_for("untouched.tif", history) == []


def test_the_command_line(delivery, tmp_path, capsys):
    inv = tmp_path / "inventory.csv"
    inventory.run(delivery, inv, **quiet)
    out = tmp_path / "fixes.csv"
    assert main(["fix", str(delivery), "--inventory", str(inv), "--spec", str(SPEC),
                 "-o", str(out)]) == 0  # fmt: skip
    rows = csvio.read(out)
    for r in rows:
        r["approve"] = "yes" if r["fix"] == "quarantine" else ""
    csvio.write(out, rows, fixes.FIELDS)
    assert main(["fix", str(delivery), "--apply", str(out)]) == 0
    assert "A dry run" in capsys.readouterr().out and (delivery / ".DS_Store").exists()
    assert main(["fix", str(delivery), "--apply", str(out), "--do"]) == 0
    assert not (delivery / ".DS_Store").exists()
    assert len(csvio.read(tmp_path / "history.csv")) == 2
    assert main(["fix", str(delivery)]) == 2  # neither --inventory/--spec nor --apply
