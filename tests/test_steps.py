"""Each step against the untidy delivery in conftest.py."""

import zipfile
from pathlib import Path

import pytest

from backlog_kit import apply, check, csvio, dupes, inventory, match, package
from backlog_kit.cli import main

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(__file__).parent / "data"
quiet = {"log": lambda *_: None}


def _inventory(delivery, tmp_path) -> dict[str, dict]:
    out = tmp_path / "inventory.csv"
    inventory.run(delivery, out, md5=True, **quiet)
    return {r["path"]: r for r in csvio.read(out)}


def test_inventory(delivery, tmp_path, needs_ffmpeg):
    rows = _inventory(delivery, tmp_path)
    good = rows["batch1/MEAP001_0001.tif"]
    assert good["kind"] == "image" and good["dpi"] == "400" and "sRGB" in good["icc_profile"]
    assert good["compression"] in ("raw", "none") and len(good["sha256"]) == 64
    assert len(good["md5"]) == 32
    assert rows["batch1/MEAP001_0002.tif"]["dpi"] == "300"
    assert not rows["batch1/MEAP001_0002.tif"]["icc_profile"]
    assert rows["audio/MEAP001_tape1.wav"]["bwf"] == "yes"
    assert rows["audio/MEAP001_tape2.wav"]["bwf"] == "no"
    assert rows["audio/MEAP001_tape1.wav"]["audio_codec"] == "pcm_s24le"
    assert rows["video/MEAP001_reel1.mkv"]["video_codec"] == "rawvideo"
    assert rows["video/MEAP001_reel2.mov"]["video_codec"] == "ffv1"
    assert rows["video/MEAP001_reel1.mp4"]["kind"] == "video"
    assert (
        rows["batch1/MEAP001_0001.tif"]["sha256"]
        == rows["batch1/Copy of MEAP001_0001.tif"]["sha256"]
    )


def test_an_unchanged_file_isnt_read_twice(delivery, tmp_path, monkeypatch):
    first = tmp_path / "first.csv"
    inventory.run(delivery, first, **quiet)
    (delivery / "audio/MEAP001_tape2.wav").write_bytes(b"RIFF changed")  # one file changes
    read = []
    real = inventory.hashes
    monkeypatch.setattr(inventory, "hashes",
                        lambda p, md5: read.append(p.name) or real(p, md5))  # fmt: skip
    lines = []
    inventory.run(delivery, tmp_path / "second.csv", previous=first, log=lines.append)
    assert read == ["MEAP001_tape2.wav"]
    assert any("hashes reused" in line for line in lines)


def test_check_against_the_spec(delivery, tmp_path, needs_ffmpeg):
    _inventory(delivery, tmp_path)
    out = tmp_path / "issues.csv"
    check.run(tmp_path / "inventory.csv", ROOT / "specs/meap-example.yaml", out, **quiet)
    found = {(r["path"], r["rule"], r["severity"]) for r in csvio.read(out)}
    issues = {(p, rule) for p, rule, _ in found}
    assert ("batch1/MEAP001_0002.tif", "dpi") in issues
    assert ("batch1/MEAP001_0002.tif", "icc_profile") in issues
    assert ("batch1/photo.jpg", "extension") in issues
    assert ("batch1/.DS_Store", "system file") in issues
    assert ("batch1/Copy of MEAP001_0001.tif", "file name") in issues
    assert ("audio/MEAP001_tape2.wav", "bwf", "warning") in found
    assert ("video/MEAP001_reel2.mov", "video_codec") in issues
    assert ("video/MEAP001_reel2.mov", "access copy") in issues
    # The good files break nothing serious (only the size guideline, for a tiny test image).
    good = [r for r in csvio.read(out) if r["path"] == "batch1/MEAP001_0001.tif"]
    assert [r["rule"] for r in good] == ["size_mb"] and good[0]["severity"] == "warning"
    for path in ("audio/MEAP001_tape1.wav", "video/MEAP001_reel1.mkv", "video/MEAP001_reel1.mp4"):
        assert not [r for r in csvio.read(out) if r["path"] == path], path


def test_duplicates_suggest_the_original(delivery, tmp_path):
    _inventory(delivery, tmp_path)
    out = tmp_path / "duplicates.csv"
    assert dupes.run(tmp_path / "inventory.csv", out, **quiet) == 1
    rows = csvio.read(out)
    assert {r["path"]: r["suggested"] for r in rows} == {
        "batch1/MEAP001_0001.tif": "keep",
        "batch1/Copy of MEAP001_0001.tif": "remove",
    }


def test_match_finds_orphans_both_ways(delivery, tmp_path, sheet, needs_ffmpeg):
    _inventory(delivery, tmp_path)
    out = tmp_path / "orphans.csv"
    counts = match.run(tmp_path / "inventory.csv", sheet, "File Name", out, **quiet)
    rows = csvio.read(out)
    no_metadata = {r["path"] for r in rows if r["status"] == "no metadata"}
    assert "batch1/MEAP001_0002.tif" in no_metadata and "video/MEAP001_reel2.mov" in no_metadata
    assert "batch1/MEAP001_0001.tif" not in no_metadata
    assert [r["name"] for r in rows if r["status"] == "no file"] == ["meap001_0003.tif"]
    assert counts["no file"] == 1
    with pytest.raises(SystemExit, match="no column"):
        match.run(tmp_path / "inventory.csv", sheet, "Filename", out, **quiet)


def test_apply_is_careful(delivery, tmp_path):
    _inventory(delivery, tmp_path)
    decisions = tmp_path / "duplicates.csv"
    dupes.run(tmp_path / "inventory.csv", decisions, **quiet)
    rows = csvio.read(decisions)
    for r in rows:
        r["action"] = r["suggested"]
    csvio.write(decisions, rows, dupes.FIELDS)
    copy = delivery / "batch1/Copy of MEAP001_0001.tif"

    result = apply.run(delivery, decisions, tmp_path / "log.csv", **quiet)
    assert result["would do"] == 1 and copy.exists()  # a dry run changes nothing

    result = apply.run(delivery, decisions, tmp_path / "log.csv", do=True, **quiet)
    assert result["done"] == 1 and not copy.exists()
    assert (delivery / "_removed/batch1/Copy of MEAP001_0001.tif").exists()  # quarantined
    log = csvio.read(tmp_path / "log.csv")
    assert log[0]["result"] == "done" and log[0]["target"].startswith("_removed/")

    # Never every copy of a group; never a file that changed; never outside the folder.
    for r in rows:
        r["action"] = "remove"
    csvio.write(decisions, rows, dupes.FIELDS)
    result = apply.run(delivery, decisions, tmp_path / "log2.csv", do=True, **quiet)
    assert result["done"] == 0 and (delivery / "batch1/MEAP001_0001.tif").exists()
    changed = tmp_path / "changed.csv"
    csvio.write(changed, [
        {"path": "batch1/MEAP001_0002.tif", "action": "remove", "sha256": "0" * 64},
        {"path": "../outside.txt", "action": "remove"},
        {"path": "batch1/photo.jpg", "action": "rename", "target": "MEAP001_0004.jpg"},
    ], ["path", "action", "target", "sha256"])  # fmt: skip
    result = apply.run(delivery, changed, tmp_path / "log3.csv", do=True, **quiet)
    log = {r["path"]: r for r in csvio.read(tmp_path / "log3.csv")}
    assert "changed since the inventory" in log["batch1/MEAP001_0002.tif"]["detail"]
    assert "isn't a path inside" in log["../outside.txt"]["detail"]
    assert (delivery / "batch1/MEAP001_0004.jpg").exists()


def test_packages(delivery, tmp_path, sheet, needs_ffmpeg):
    etree = pytest.importorskip("lxml.etree")
    out = tmp_path / "packages"
    result = package.run(delivery, sheet, ROOT / "maps/ucla-example.yaml", out,
                         base_url="https://files.example.org/meap/", **quiet)  # fmt: skip
    assert result == {"made": 3, "problems": 1}
    report = {r["local_id"]: r for r in csvio.read(out / "packages.csv")}
    assert report["MEAP001_0003"]["problem"] == "MEAP001_0003.tif isn't in the folder"

    z = zipfile.ZipFile(out / "ark-13030-m5x00001.zip")
    assert sorted(z.namelist()) == [
        "ark-13030-m5x00001/MEAP001_0001.tif", "ark-13030-m5x00001/checksums.sha256",
        "ark-13030-m5x00001/mets.xml", "ark-13030-m5x00001/mods.xml",
    ]  # fmt: skip
    text = (
        (DATA / "mets.xsd")
        .read_text()
        .replace(
            "http://www.loc.gov/standards/xlink/xlink.xsd", (DATA / "xlink.xsd").resolve().as_uri()
        )
    )
    schema = etree.XMLSchema(etree.fromstring(text.encode(), base_url=str(DATA / "mets.xsd")))
    doc = etree.fromstring(z.read("ark-13030-m5x00001/mets.xml"))
    assert schema.validate(doc), schema.error_log
    ns = {"m": "http://www.loc.gov/METS/", "mods": "http://www.loc.gov/mods/v3"}
    assert doc.get("OBJID") == "ark:/13030/m5x00001"
    (f,) = doc.findall(".//m:file", ns)
    import hashlib

    data = z.read("ark-13030-m5x00001/MEAP001_0001.tif")
    assert f.get("CHECKSUM") == hashlib.md5(data).hexdigest() and f.get("MIMETYPE") == "image/tiff"
    assert f.find("m:FLocat", ns).get("{http://www.w3.org/1999/xlink}href") == "MEAP001_0001.tif"
    mods = doc.find(".//mods:mods", ns)
    assert mods.findtext("mods:titleInfo/mods:title", namespaces=ns) == "Market day in the old town"
    assert [t.text for t in mods.findall("mods:subject/mods:topic", ns)] == [
        "Markets",
        "Street life",
    ]
    assert mods.find("mods:name/mods:role/mods:roleTerm", ns).text == "creator"
    assert mods.find("mods:accessCondition", ns).get("type") == "use and reproduction"
    assert (
        hashlib.sha256(data).hexdigest() in z.read("ark-13030-m5x00001/checksums.sha256").decode()
    )

    film = zipfile.ZipFile(out / "MEAP001_reel1.zip")
    doc = etree.fromstring(film.read("MEAP001_reel1/mets.xml"))
    assert doc.get("OBJID") == "MEAP001_reel1"  # no ARK: the local identifier
    assert [d.get("LABEL") for d in doc.findall(".//m:structMap//m:div[@TYPE='File']", ns)] == [
        "MEAP001_reel1.mkv", "MEAP001_reel1.mp4",
    ]  # fmt: skip

    lines = (out / "batch-manifest.checkm").read_text().splitlines()
    assert lines[0] == "#%checkm_0.7" and lines[-1] == "#%eof"
    row = next(x for x in lines if "m5x00001" in x).split(" | ")
    assert row[0] == "https://files.example.org/meap/ark-13030-m5x00001.zip"
    assert row[1] == "md5" and row[6] == "ark:/13030/m5x00001" and row[7] == "MEAP001_0001"
    assert row[8:] == ["Studio Lumière", "Market day in the old town", "1964"]


def test_the_command_line(delivery, tmp_path, capsys):
    inv = tmp_path / "inv.csv"
    assert main(["inventory", str(delivery), "-o", str(inv), "--no-hash"]) == 0
    assert inv.exists()
    code = main(["check", str(inv), "--spec", str(ROOT / "specs/meap-example.yaml"),
                 "-o", str(tmp_path / "issues.csv")])  # fmt: skip
    assert code == 1  # errors found: a nonzero exit, for scripts that run it
    assert "with errors" in capsys.readouterr().out


def test_without_siegfried_formats_come_from_signatures(delivery, tmp_path, monkeypatch,
                                                         needs_ffmpeg):  # fmt: skip
    from backlog_kit import probe

    monkeypatch.setattr(probe, "siegfried", lambda root: {})
    rows = _inventory(delivery, tmp_path)
    assert rows["batch1/MEAP001_0001.tif"]["format_name"] == "TIFF"
    assert rows["audio/MEAP001_tape1.wav"]["format_name"] == "WAVE"
    assert rows["video/MEAP001_reel1.mkv"]["format_name"] == "Matroska"
    assert rows["video/MEAP001_reel1.mp4"]["format_name"] == "MPEG-4"
    assert rows["video/MEAP001_reel2.mov"]["format_name"] == "QuickTime"
    assert rows["batch1/photo.jpg"]["mime"] == "image/jpeg"
    assert all(r["basis"] in ("signature", "extension only", "") for r in rows.values())


def test_missing_inputs_are_explained_not_tracebacks(tmp_path, capsys):
    assert main(["inventory", str(tmp_path / "nowhere")]) == 2
    assert main(["dupes", str(tmp_path / "missing.csv")]) == 2
    err = capsys.readouterr().err
    assert "can't find" in err and "nowhere" in err and "Traceback" not in err
