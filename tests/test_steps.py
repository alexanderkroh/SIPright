"""Each step against the untidy batch in conftest.py."""

import hashlib
import os
import zipfile
from pathlib import Path

import pytest

from sipright import apply, check, csvio, dupes, inventory, match, package
from sipright.cli import main
from sipright.objects import Index, sequence_problems, split_names

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(__file__).parent / "data"
SPEC = ROOT / "profiles/meap/spec.yaml"
MAP = ROOT / "profiles/meap/map.yaml"
quiet = {"log": lambda *_: None}


def _inventory(delivery, tmp_path) -> dict[str, dict]:
    out = tmp_path / "inventory.csv"
    inventory.run(delivery, out, md5=True, **quiet)
    return {r["path"]: r for r in csvio.read(out)}


def _issues(delivery, tmp_path) -> list[dict]:
    _inventory(delivery, tmp_path)
    out = tmp_path / "issues.csv"
    check.run(tmp_path / "inventory.csv", SPEC, out, **quiet)
    return csvio.read(out)


def test_inventory(delivery, tmp_path, needs_ffmpeg):
    rows = _inventory(delivery, tmp_path)
    good = rows["meap1234_ph_0001.tif"]
    assert good["kind"] == "image" and good["dpi"] == "400" and "sRGB" in good["icc_profile"]
    assert good["compression"] in ("raw", "none") and len(good["sha256"]) == 64
    assert good["bit_depth"] == "8" and good["color_mode"] == "RGB"
    assert good["images_in_file"] == "1" and len(good["md5"]) == 32
    assert rows["meap1234_ph_0005.tif"]["images_in_file"] == "2"  # a pyramid
    assert rows["Old Scans/meap1234_ph_0002.tif"]["dpi"] == "300"
    assert not rows["Old Scans/meap1234_ph_0002.tif"]["icc_profile"]
    a, b = rows["audio/meap1234_tasc_001_a.wav"], rows["audio/meap1234_tasc_001_b.wav"]
    assert a["bwf"] == "yes" and b["bwf"] == "no"
    assert a["audio_codec"] == "pcm_s24le" and a["sample_rate"] == "96000"
    assert a["bit_depth"] == "24"
    reel = rows["video/meap1234_reel_001.mov"]
    assert reel["video_codec"] == "v210" and reel["pixel_format"] == "yuv422p10le"
    assert reel["audio_codec"] == "pcm_s24le" and reel["sample_rate"] == "48000"
    assert rows["video/meap1234_reel_001.mp4"]["video_codec"] == "h264"
    assert int(rows["video/meap1234_reel_001.mp4"]["bit_rate"]) > 0
    assert rows["video/meap1234_reel_003.mkv"]["video_codec"] == "ffv1"
    assert rows["meap1234_ph_0001.tif"]["sha256"] == rows["Copy of meap1234_ph_0001.tif"]["sha256"]


def test_an_unchanged_file_isnt_read_twice(delivery, tmp_path, monkeypatch):
    first = tmp_path / "first.csv"
    inventory.run(delivery, first, **quiet)
    (delivery / "audio/meap1234_tasc_001_b.wav").write_bytes(b"RIFF changed")  # one changes
    read = []
    real = inventory.hashes
    monkeypatch.setattr(inventory, "hashes",
                        lambda p, md5: read.append(p.name) or real(p, md5))  # fmt: skip
    lines = []
    inventory.run(delivery, tmp_path / "second.csv", previous=first, log=lines.append)
    assert read == ["meap1234_tasc_001_b.wav"]
    assert any("hashes reused" in line for line in lines)


def test_check_against_the_spec(delivery, tmp_path, needs_ffmpeg):
    rows = _issues(delivery, tmp_path)
    found = {(r["path"], r["rule"], r["severity"]) for r in rows}
    issues = {(p, rule) for p, rule, _ in found}
    # images
    assert ("Old Scans/meap1234_ph_0002.tif", "dpi") in issues
    assert ("Old Scans/meap1234_ph_0002.tif", "icc_profile") in issues
    assert ("meap1234_ph_0005.tif", "images_in_file", "error") in found
    assert ("photo.jpg", "extension") in issues
    assert (".DS_Store", "system file") in issues
    # names and folders
    assert ("Copy of meap1234_ph_0001.tif", "file name", "error") in found
    # What's expected is said in plain words, not as a pattern or a list of codec names
    expected = {(r["path"], r["rule"]): r["expected"] for r in rows}
    assert expected[("Copy of meap1234_ph_0001.tif", "file name")].startswith(
        "lowercase letters, numbers and underscores"
    )
    assert expected[("Old Scans/meap1234_ph_0002.tif", "folder name")].startswith("letters,")
    assert expected[("video/meap1234_reel_002.mov", "video_codec")] == (
        "uncompressed video (or FFV1 in an .mkv)"
    )
    assert expected[("audio/meap1234_tasc_001_b.wav", "sample_rate")] == "96 kHz"
    assert not any(e.startswith("^") or " or yuv" in e for e in expected.values())
    assert ("MEAP1234_ph_0004.TIF", "file name", "error") in found
    assert ("Old Scans/meap1234_ph_0002.tif", "folder name", "error") in found
    assert ("box1/folder2/meap1234_ph_0009.tif", "folder depth", "error") in found
    assert ("meap1234_bk_002/meap1234_ph_0010.tif", "object folder", "error") in found
    assert not [r for r in rows if r["rule"] == "folder name" and r["found"] == "pages"]
    # audio: the plain WAV at 48 kHz gets warnings, not errors
    assert ("audio/meap1234_tasc_001_b.wav", "bwf", "warning") in found
    assert ("audio/meap1234_tasc_001_b.wav", "sample_rate", "warning") in found
    # video: FFV1 only in .mkv, and every preservation file needs its .mp4
    assert ("video/meap1234_reel_002.mov", "video_codec", "error") in found
    assert ("video/meap1234_reel_002.mov", "access copy") in issues
    # The good files break nothing serious (only the size guideline, for tiny test images).
    for path in ("meap1234_ph_0001.tif", "meap1234_bk_001_001.tif",
                 "meap1234_bk_002/meap1234_bk_002_1.tif"):  # fmt: skip
        assert [r["rule"] for r in rows if r["path"] == path] == ["size_mb"], path
    for path in ("audio/meap1234_tasc_001_a.wav", "video/meap1234_reel_001.mov",
                 "video/meap1234_reel_001.mp4", "video/meap1234_reel_003.mkv",
                 "video/meap1234_reel_003.mp4"):  # fmt: skip
        assert not [r for r in rows if r["path"] == path], path


def test_access_copies_over_the_bit_rate_limit(tmp_path):
    inv = tmp_path / "inv.csv"
    row = {"path": "meap1234_reel_009.mp4", "kind": "video", "video_codec": "h264",
           "bit_rate": "25000000"}  # fmt: skip
    csvio.write(inv, [row], list(row))
    out = tmp_path / "issues.csv"
    check.run(inv, SPEC, out, **quiet)
    rate = [r for r in csvio.read(out) if r["rule"] == "bit_rate_mbps"]
    assert rate and rate[0]["found"] == "25.0" and rate[0]["severity"] == "error"


def test_an_old_style_filenames_rule_still_works(tmp_path):
    rows = [{"path": "Bad Folder/ok.tif", "kind": "other"}]
    spec = {"filenames": {"pattern": r"^[A-Za-z0-9._-]+$", "severity": "warning"}}
    (issue,) = check.issues(rows, spec)
    assert issue["rule"] in ("file name", "folder name") and issue["found"] == "Bad Folder"
    assert issue["expected"] == r"a name matching ^[A-Za-z0-9._-]+$"  # no plain words given


def test_duplicates_suggest_the_original(delivery, tmp_path):
    _inventory(delivery, tmp_path)
    out = tmp_path / "duplicates.csv"
    assert dupes.run(tmp_path / "inventory.csv", out, **quiet) >= 1
    rows = [r for r in csvio.read(out) if "ph_0001" in r["path"]]
    assert {r["path"]: r["suggested"] for r in rows} == {
        "meap1234_ph_0001.tif": "keep",
        "Copy of meap1234_ph_0001.tif": "remove",
    }


def test_sheets_are_read_like_the_meap_template(tmp_path):
    for name in ("sheet.csv", "sheet.xlsx"):
        from conftest import make_sheet

        path = make_sheet(tmp_path / name)
        sheet = csvio.read_sheet(path, expect="File Name", sheet="Template" if
                                 name.endswith("xlsx") else None)  # fmt: skip
        assert sheet.header_line == 2  # under the row of section labels
        assert sheet.column("number of files") == "* Number of files"  # found, spaces and all
        assert sheet.matching("Name.*") == ["Name.author", "Name.role2"]
        assert len(sheet.rows) == 7  # the "-" placeholder row is left out
        assert sheet.rows[0]["* Number of files"] == "1" and sheet.lines[0] == 4


def test_dates_typed_into_excel_come_back_as_dates(tmp_path):
    import datetime

    import openpyxl

    path = tmp_path / "dates.xlsx"
    wb = openpyxl.Workbook()
    wb.active.append(["File Name", "Standardized Date (YYYY-MM-DD)"])
    wb.active.append(["a.tif", datetime.datetime(1964, 7, 4)])
    wb.save(path)
    row = csvio.read_sheet(path, expect="File Name").rows[0]
    assert row["Standardized Date (YYYY-MM-DD)"] == "1964-07-04"


def test_objects_resolve_by_exact_name_or_object_name():
    index = Index(
        [(n, n) for n in ("bk_001_002.tif", "bk_001_001.tif", "bk_0010_001.tif",
                          "reel_001.mp4", "reel_001.avi", "ph_0001.tif")],
        companions=["mp4", "avi"],
    )  # fmt: skip
    book = index.resolve("BK_001")
    assert book.complex and book.files == ["bk_001_001.tif", "bk_001_002.tif"]
    assert index.resolve("ph_0001.tif").files == ["ph_0001.tif"]
    assert not index.resolve("ph_0001").complex  # a simple object's stem isn't an object name
    reel = index.resolve("reel_001.mp4")
    assert reel.files == ["reel_001.mp4"] and reel.companions == ["reel_001.avi"]
    assert split_names("a.tif | b.tif|-|") == ["a.tif", "b.tif"]
    assert sequence_problems(["001", "002", "004"]) == ["missing 3"]
    assert sequence_problems(["1", "2"], leading_zero=True) == [
        "no leading 0: numbers up to 2 need 2 digits"
    ]
    assert sequence_problems(["01", "02"], leading_zero=True) == []
    assert "used twice" in sequence_problems(["001", "001", "002"])[0]
    assert "different widths" in sequence_problems(["01", "002"])[0]


def test_match_with_the_meap_map(delivery, tmp_path, sheet, needs_ffmpeg):
    _inventory(delivery, tmp_path)
    out = tmp_path / "orphans.csv"
    counts = match.run(tmp_path / "inventory.csv", sheet, out=out, map_path=MAP, **quiet)
    rows = csvio.read(out)
    by = {}
    for r in rows:
        by.setdefault(r["status"], []).append(r)
    no_metadata = {r["path"] for r in by["no metadata"]}
    assert "Old Scans/meap1234_ph_0002.tif" in no_metadata
    assert "video/meap1234_reel_002.mov" in no_metadata
    # Claimed by a row: exact names, every page of a book, and a film's preservation file
    for path in ("meap1234_ph_0001.tif", "meap1234_bk_001_004.tif",
                 "pages/meap1234_bk_003_001.tif", "video/meap1234_reel_001.mov"):  # fmt: skip
        assert path not in no_metadata, path
    assert [r["name"] for r in by["no file"]] == ["meap1234_ph_0099.tif"]
    assert [(r["name"], r["detail"]) for r in by["file count"]] == [
        ("meap1234_bk_001", "the sheet says 4, found 3")
    ]
    assert {(r["name"], r["detail"]) for r in by["numbering"]} == {
        ("meap1234_bk_001", "missing 3"),
        ("meap1234_bk_002", "no leading 0: numbers up to 2 need 2 digits"),
    }
    assert [(r["name"], r["path"]) for r in by["object folder"]] == [("meap1234_bk_003", "pages")]
    assert counts["file count"] == 1 and counts["no file"] == 1


def test_match_with_just_a_column(delivery, tmp_path, sheet, needs_ffmpeg):
    _inventory(delivery, tmp_path)
    out = tmp_path / "orphans.csv"
    match.run(tmp_path / "inventory.csv", sheet, "File Name", out, **quiet)
    rows = csvio.read(out)
    assert "meap1234_bk_001_001.tif" not in {r["path"] for r in rows}  # objects still resolve
    assert not [r for r in rows if r["status"] == "file count"]  # no count column given
    with pytest.raises(SystemExit, match="no column"):
        match.run(tmp_path / "inventory.csv", sheet, "Filename", out, **quiet)


def test_apply_is_careful(delivery, tmp_path):
    _inventory(delivery, tmp_path)
    decisions = tmp_path / "duplicates.csv"
    dupes.run(tmp_path / "inventory.csv", decisions, **quiet)
    rows = [r for r in csvio.read(decisions) if "ph_0001" in r["path"]]
    for r in rows:
        r["action"] = r["suggested"]
    csvio.write(decisions, rows, dupes.FIELDS)
    copy = delivery / "Copy of meap1234_ph_0001.tif"

    result = apply.run(delivery, decisions, tmp_path / "log.csv", **quiet)
    assert result["would do"] == 1 and copy.exists()  # a dry run changes nothing

    result = apply.run(delivery, decisions, tmp_path / "log.csv", do=True, **quiet)
    assert result["done"] == 1 and not copy.exists()
    assert (delivery / "_removed/Copy of meap1234_ph_0001.tif").exists()  # quarantined
    log = csvio.read(tmp_path / "log.csv")
    assert log[0]["result"] == "done" and log[0]["target"].startswith("_removed/")

    # Never every copy of a group; never a file that changed; never outside the folder.
    for r in rows:
        r["action"] = "remove"
    csvio.write(decisions, rows, dupes.FIELDS)
    result = apply.run(delivery, decisions, tmp_path / "log2.csv", do=True, **quiet)
    assert result["done"] == 0 and (delivery / "meap1234_ph_0001.tif").exists()
    changed = tmp_path / "changed.csv"
    csvio.write(changed, [
        {"path": "Old Scans/meap1234_ph_0002.tif", "action": "remove", "sha256": "0" * 64},
        {"path": "../outside.txt", "action": "remove"},
        {"path": "photo.jpg", "action": "rename", "target": "meap1234_ph_0011.jpg"},
    ], ["path", "action", "target", "sha256"])  # fmt: skip
    result = apply.run(delivery, changed, tmp_path / "log3.csv", do=True, **quiet)
    log = {r["path"]: r for r in csvio.read(tmp_path / "log3.csv")}
    assert "changed since the inventory" in log["Old Scans/meap1234_ph_0002.tif"]["detail"]
    assert "isn't a path inside" in log["../outside.txt"]["detail"]
    assert (delivery / "meap1234_ph_0011.jpg").exists()


def _mets_schema():
    etree = pytest.importorskip("lxml.etree")
    text = (
        (DATA / "mets.xsd")
        .read_text()
        .replace(
            "http://www.loc.gov/standards/xlink/xlink.xsd", (DATA / "xlink.xsd").resolve().as_uri()
        )
    )
    return etree, etree.XMLSchema(etree.fromstring(text.encode(), base_url=str(DATA / "mets.xsd")))


@pytest.mark.parametrize("sheet_name", ["metadata.csv", "metadata.xlsx"])
def test_packages(delivery, tmp_path, sheet_name, needs_ffmpeg):
    from conftest import make_sheet

    etree, schema = _mets_schema()
    sheet = make_sheet(tmp_path / sheet_name)
    out = tmp_path / "packages"
    result = package.run(delivery, sheet, MAP, out, base_url="https://files.example.org/meap/",
                         **quiet)  # fmt: skip
    assert result == {"made": 5, "problems": 2, "manifests": ["batch-manifest.checkm"],
                      "failed": []}  # fmt: skip
    report = {r["object_id"]: r for r in csvio.read(out / "packages.csv")}
    assert report["meap1234_ph_0001"]["checksum"].startswith("md5:")
    assert report["meap1234_bk_001"]["problem"] == "the sheet says 4 files, found 3"
    assert report["meap1234_ph_0099"]["problem"] == "meap1234_ph_0099.tif isn't in the folder"
    assert report["meap1234_bk_003"]["files"] == "2"  # the misnamed folder is a match issue

    ns = {"m": "http://www.loc.gov/METS/", "mods": "http://www.loc.gov/mods/v3"}
    z = zipfile.ZipFile(out / "meap1234_ph_0001.zip")
    # At the zip's root: Merritt keeps a zip's paths, so a folder would be in every one.
    assert sorted(z.namelist()) == [
        "checksums.sha256", "meap1234_ph_0001.tif", "mets.xml", "mods.xml", "mrt-erc.txt",
    ]  # fmt: skip
    assert z.read("mrt-erc.txt").decode().splitlines() == [
        "erc:", "who: Studio Lumière", "what: Marché du samedi", "when: 1964-07-04",
        "where: meap1234_ph_0001",
    ]  # fmt: skip
    doc = etree.fromstring(z.read("mets.xml"))
    assert schema.validate(doc), schema.error_log
    assert doc.get("OBJID") == "meap1234_ph_0001"  # the object's name, without .tif
    (f,) = doc.findall(".//m:file", ns)
    data = z.read("meap1234_ph_0001.tif")
    assert f.get("CHECKSUM") == hashlib.md5(data).hexdigest() and f.get("MIMETYPE") == "image/tiff"
    assert hashlib.sha256(data).hexdigest() in z.read("checksums.sha256").decode()

    mods = doc.find(".//mods:mods", ns)

    def text(path):
        return [e.text for e in mods.findall(path, ns)]

    assert text("mods:titleInfo/mods:title") == ["Marché du samedi", "Saturday market"]
    assert mods.findall("mods:titleInfo", ns)[1].get("type") == "translated"
    assert text("mods:name/mods:namePart") == ["Studio Lumière"]  # Name.role2 is a placeholder
    assert text("mods:name/mods:role/mods:roleTerm") == ["author"]
    assert len(mods.findall("mods:originInfo", ns)) == 1  # merged
    (key,) = mods.findall("mods:originInfo/mods:dateCreated[@keyDate='yes']", ns)
    assert key.text == "1964-07-04" and key.get("encoding") == "w3cdtf"
    term = mods.find("mods:language/mods:languageTerm", ns)
    assert term.text == "fre" and term.get("type") == "code"
    assert text("mods:typeOfResource") == ["still image"]
    assert text("mods:subject/mods:topic") == ["Markets", "Street life"]
    assert text("mods:location/mods:physicalLocation") == ["Archive of the Coast"]
    assert [e.get("displayLabel") for e in mods.findall("mods:accessCondition", ns)] == [
        "Copyright status", "Publication status", "Services contact",
    ]  # fmt: skip

    book = zipfile.ZipFile(out / "meap1234_bk_002.zip")
    doc = etree.fromstring(book.read("mets.xml"))
    assert schema.validate(doc), schema.error_log
    # In page order, and without the photo filed in the same folder:
    assert [d.get("LABEL") for d in doc.findall(".//m:structMap//m:div[@TYPE='File']", ns)] == [
        "meap1234_bk_002_1.tif", "meap1234_bk_002_2.tif",
    ]  # fmt: skip
    tape = etree.fromstring(zipfile.ZipFile(out / "meap1234_tasc_001_a.zip").read("mods.xml"))
    assert [t.text for t in tape.findall("mods:language/mods:languageTerm", ns)] == ["wol", "fre"]

    film = zipfile.ZipFile(out / "meap1234_reel_001.zip")
    doc = etree.fromstring(film.read("mets.xml"))
    # Its row names the .mp4; the preservation file comes with it:
    assert [d.get("LABEL") for d in doc.findall(".//m:structMap//m:div[@TYPE='File']", ns)] == [
        "meap1234_reel_001.mp4", "meap1234_reel_001.mov",
    ]  # fmt: skip

    text = (out / "batch-manifest.checkm").read_text()
    assert checkm_problems(text) == []
    lines = text.splitlines()
    assert lines[1].endswith("/mrt-container-batch-manifest")
    row = next(x for x in lines if "meap1234_ph_0001.zip" in x).split(" | ")
    assert row[0] == "https://files.example.org/meap/meap1234_ph_0001.zip"
    assert row[1] == "md5" and row[6] == "" and row[7] == "meap1234_ph_0001"
    assert row[8:] == ["Studio Lumière", "Marché du samedi", "1964-07-04"]
    book_row = next(x for x in lines if "meap1234_bk_002.zip" in x).split(" | ")
    assert book_row[8:] == ["", "Carnet", "1961"]


# Merritt's manifest rules, as its own validator checks them (CDLUC3/mrt-doc, manifest/*.js):
# the header and end, a known profile, the prefixes, the fields in order for the profile, no
# row longer than the fields, http(s) URLs, md5 or sha-256 with digests of the right length,
# numeric sizes, ARK-shaped primary identifiers, and unique file names of the right kind.
OBJECT_FIELDS = ["nfo:fileUrl", "nfo:hashAlgorithm", "nfo:hashValue", "nfo:fileSize",
                 "nfo:fileLastModified", "nfo:fileName", "mrt:mimeType"]  # fmt: skip
BATCH_FIELDS = [*OBJECT_FIELDS[:6], "mrt:primaryIdentifier", "mrt:localIdentifier",
                "mrt:creator", "mrt:title", "mrt:date"]  # fmt: skip


def checkm_problems(text: str) -> list[str]:
    import re

    out = []
    if not text.startswith("#%checkm_0.7\n"):
        out.append("no #%checkm_0.7 first")
    if not text.endswith("#%eof\n") or text.endswith("\n\n"):
        out.append("not ended by #%eof and one newline")
    lines = text.splitlines()
    m = re.match(r"^#%profile \| http://uc3\.cdlib\.org/registry/ingest/manifest/(.*)$", lines[1])
    profile = m.group(1) if m else ""
    kinds = ("mrt-ingest-manifest", "mrt-batch-manifest", "mrt-single-file-batch-manifest",
             "mrt-container-batch-manifest")  # fmt: skip
    if profile not in kinds:
        out.append(f"profile {profile!r}")
    nfo = "http://www.semanticdesktop.org/ontologies/2007/03/22/nfo#"
    for p in ("#%prefix | mrt: | http://merritt.cdlib.org/terms#", f"#%prefix | nfo: | {nfo}"):
        if p not in lines:
            out.append(f"missing {p}")
    fields = next((x for x in lines if x.startswith("#%fields")), "").split(" | ")[1:]
    want = OBJECT_FIELDS if profile == "mrt-ingest-manifest" else BATCH_FIELDS
    if fields != want:
        out.append(f"fields {fields}")
    names = set()
    for line in lines:
        if line.startswith("#%") or not line.strip():
            continue
        row = re.split(r"\s*\|\s*", line)
        if len(row) > len(want):
            out.append(f"too many cells: {line}")
        row += [""] * (len(want) - len(row))
        url, alg, digest, size, _, name = row[:6]
        if not re.match(r"^https?://[-a-zA-Z0-9@:%._+~#=]{2,256}\.[a-z]{2,6}\b"
                        r"[-a-zA-Z0-9@:%_+.~#?&/=]*$", url):  # fmt: skip
            out.append(f"bad url {url}")
        if alg and not re.match(r"^(md5|sha-256)$", alg, re.I):
            out.append(f"algorithm {alg}")
        if alg and not re.match(rf"^[a-z0-9]{{{32 if alg == 'md5' else 64}}}$", digest):
            out.append(f"digest {digest}")
        if size and not size.isdigit():
            out.append(f"size {size}")
        if name in names:
            out.append(f"{name} twice")
        names.add(name)
        if profile == "mrt-container-batch-manifest" and not re.search(
            r"\.(tar|zip|tar\.gz|bz2)$", name, re.I
        ):
            out.append(f"{name} isn't a container")
        if profile == "mrt-batch-manifest" and not name.lower().endswith(".checkm"):
            out.append(f"{name} isn't a manifest")
        if (
            profile != "mrt-ingest-manifest"
            and row[6]
            and not re.match(r"^ark:/\d+/[a-z][a-z0-9]+$", row[6])
        ):
            out.append(f"primary identifier {row[6]}")
    return out


def test_the_checker_catches_what_merritt_would():
    good = package.checkm(package.BATCH_PROFILE, package.BATCH_FIELDS, [
        "https://files.example.org/a.zip | md5 | " + "0" * 32 + " | 10 |  | a.zip",
    ])  # fmt: skip
    assert checkm_problems(good) == []
    bad = good.replace("a.zip\n", "a.tif | not-an-ark\n").replace("md5", "sha1", 1)
    assert set(checkm_problems(bad)) >= {"algorithm sha1", "a.tif isn't a container",
                                         "primary identifier not-an-ark"}  # fmt: skip


def test_packages_as_object_manifests(delivery, tmp_path, sheet, needs_ffmpeg):
    out = tmp_path / "packages"
    result = package.run(delivery, sheet, MAP, out, base_url="https://files.example.org/meap/",
                         form="manifests", **quiet)  # fmt: skip
    assert result["made"] == 5
    batch = (out / "batch-manifest.checkm").read_text()
    assert checkm_problems(batch) == []
    assert batch.splitlines()[1].endswith("/mrt-batch-manifest")
    row = next(x for x in batch.splitlines() if "meap1234_reel_001.checkm" in x).split(" | ")
    obj = (out / "meap1234_reel_001.checkm").read_text()
    assert row[1] == "sha-256" and row[2] == hashlib.sha256(obj.encode()).hexdigest()
    assert checkm_problems(obj) == []
    files = {r.split(" | ")[5]: r.split(" | ") for r in obj.splitlines() if r.startswith("http")}
    assert sorted(files) == ["meap1234_reel_001.mov", "meap1234_reel_001.mp4", "mets.xml",
                             "mods.xml", "mrt-erc.txt"]  # fmt: skip
    mov = files["meap1234_reel_001.mov"]
    staged = out / "meap1234_reel_001/meap1234_reel_001.mov"
    original = delivery / "video/meap1234_reel_001.mov"
    assert mov[0] == "https://files.example.org/meap/meap1234_reel_001/meap1234_reel_001.mov"
    assert mov[1] == "sha-256" and mov[2] == hashlib.sha256(original.read_bytes()).hexdigest()
    assert mov[3] == str(original.stat().st_size) and mov[6] == "video/quicktime"
    assert staged.samefile(original)  # a hard link, not a second copy
    for name, cells in files.items():  # every file listed is there, with its checksum
        data = (out / "meap1234_reel_001" / name).read_bytes()
        assert cells[2] == hashlib.sha256(data).hexdigest(), name


def test_manifest_values_follow_merritts_rules():
    assert (
        package._cell("Title | with a pipe\nand a newline") == "Title %7C with a pipe and a newline"
    )
    assert package._names("Diop, Awa | Ndiaye, Moussa") == "Diop, Awa; Ndiaye, Moussa"
    # Cells up to the file name are always written; empty ones after it only before a value.
    cells = ["u", "", "", "", "", "a.zip", "", "local", "", "", ""]
    assert package.manifest_line(cells) == "u |  |  |  |  | a.zip |  | local"
    assert package.manifest_line(["u", "", "", "", "", "a.zip", ""]) == "u |  |  |  |  | a.zip"
    assert package.erc("", "A title", "", ["ark:/13030/m5abc", "meap1234_x"]).splitlines() == [
        "erc:", "who: (:unas)", "what: A title", "when: (:unas)", "where: ark:/13030/m5abc",
        "where: meap1234_x",
    ]  # fmt: skip


def test_a_long_batch_manifest_is_split(tmp_path):
    lines = [f"https://files.example.org/o{i:03}.zip |  |  |  |  | o{i:03}.zip" for i in range(50)]
    names = package.write_batches(tmp_path, package.BATCH_PROFILE, lines, limit=1500)
    assert len(names) > 1 and names[0] == "batch-manifest-1.checkm"
    seen = []
    for name in names:
        text = (tmp_path / name).read_text()
        assert len(text.encode()) <= 1500 and checkm_problems(text) == []
        seen += [x for x in text.splitlines() if x.startswith("http")]
    assert seen == lines  # every object, once, in order
    assert package.write_batches(tmp_path, package.BATCH_PROFILE, lines[:2]) == [
        "batch-manifest.checkm"
    ]
    assert sorted(p.name for p in tmp_path.glob("*.checkm")) == ["batch-manifest.checkm"]


def test_packaging_limits(delivery, tmp_path, sheet, monkeypatch, needs_ffmpeg):
    # An identifier used twice, and a file with a name package writes itself
    import csv

    rows = list(csv.reader(sheet.open(encoding="utf-8")))
    rows.append(list(rows[3]))  # meap1234_ph_0001 again
    with sheet.open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(rows)
    (delivery / "video/mets.xml").write_text("<mets/>")
    monkeypatch.setattr(package, "OBJECT_ADVICE", 1_000)  # every object counts as "large"
    out = tmp_path / "packages"
    package.run(delivery, sheet, MAP, out, **quiet)
    report = csvio.read(out / "packages.csv")
    dup = [r for r in report if r["object_id"] == "meap1234_ph_0001"]
    assert dup[0]["package"] and dup[1]["problem"] == "meap1234_ph_0001 is also row 4's identifier"
    assert all(
        "Merritt recommends objects under 30 GB" in r["note"] for r in report if r["package"]
    )

    # An object manifest over Merritt's 5 MB limit isn't made
    monkeypatch.setattr(package, "MANIFEST_LIMIT", 1_000)
    out = tmp_path / "manifests"
    package.run(delivery, sheet, MAP, out, form="manifests", **quiet)
    report = {r["object_id"]: r for r in csvio.read(out / "packages.csv")}
    assert "over Merritt's 5 MB limit" in report["meap1234_bk_002"]["problem"]
    assert not (out / "meap1234_bk_002").exists()


def test_a_file_named_like_packages_own_files_is_refused(tmp_path):
    from conftest import _tif

    root = tmp_path / "d"
    _tif(root / "mods.xml.tif")  # fine: a different name
    _tif(root / "a_001.tif")
    (root / "mets.xml").write_text("<mets/>")
    sheet = tmp_path / "s.csv"
    sheet.write_text("File Name,Title\na_001.tif|mets.xml,A\nmods.xml.tif,B\n")
    simple = tmp_path / "map.yaml"
    simple.write_text("files: File Name\nobject_id: File Name\nmanifest: {title: Title}\n")
    out = tmp_path / "out"
    package.run(root, sheet, simple, out, **quiet)
    report = csvio.read(out / "packages.csv")
    assert "mets.xml is a name package writes itself" in report[0]["problem"]
    assert report[1]["package"] == "mods.xml.zip"


def test_a_strict_map_refuses_gaps(delivery, tmp_path, sheet, needs_ffmpeg):
    strict = tmp_path / "strict.yaml"
    strict.write_text(MAP.read_text().replace("strict: false", "strict: true"))
    out = tmp_path / "packages"
    package.run(delivery, sheet, strict, out, **quiet)
    report = {r["object_id"]: r for r in csvio.read(out / "packages.csv")}
    assert report["meap1234_bk_002"]["problem"].startswith("meap1234_bk_002: no leading 0")


def test_the_command_line(delivery, tmp_path, sheet, capsys):
    inv = tmp_path / "inv.csv"
    assert main(["inventory", str(delivery), "-o", str(inv), "--no-hash"]) == 0
    assert inv.exists()
    code = main(["check", str(inv), "--spec", str(SPEC), "-o", str(tmp_path / "issues.csv")])
    assert code == 1  # errors found: a nonzero exit, for scripts that run it
    assert "with errors" in capsys.readouterr().out
    assert main(["match", str(inv), "--metadata", str(sheet), "--map", str(MAP),
                 "-o", str(tmp_path / "orphans.csv")]) == 0  # fmt: skip
    assert "wrong file count" in capsys.readouterr().out
    assert main(["match", str(inv), "--metadata", str(sheet)]) == 2  # neither --column nor --map


def test_without_siegfried_formats_come_from_signatures(delivery, tmp_path, monkeypatch,
                                                         needs_ffmpeg):  # fmt: skip
    from sipright import probe

    monkeypatch.setattr(probe, "siegfried", lambda root: {})
    rows = _inventory(delivery, tmp_path)
    assert rows["meap1234_ph_0001.tif"]["format_name"] == "TIFF"
    assert rows["audio/meap1234_tasc_001_a.wav"]["format_name"] == "WAVE"
    assert rows["video/meap1234_reel_003.mkv"]["format_name"] == "Matroska"
    assert rows["video/meap1234_reel_001.mp4"]["format_name"] == "MPEG-4"
    assert rows["video/meap1234_reel_001.mov"]["format_name"] == "QuickTime"
    assert rows["photo.jpg"]["mime"] == "image/jpeg"
    assert all(r["basis"] in ("signature", "extension only", "") for r in rows.values())


def test_missing_inputs_are_explained_not_tracebacks(tmp_path, capsys):
    assert main(["inventory", str(tmp_path / "nowhere")]) == 2
    assert main(["dupes", str(tmp_path / "missing.csv")]) == 2
    err = capsys.readouterr().err
    assert "can't find" in err and "nowhere" in err and "Traceback" not in err


# ---- #15: a duplicate is removed only while another verified copy survives -----------------

COPY = b"the same scan " * 500
COPY_SHA = hashlib.sha256(COPY).hexdigest()
APPLY_FIELDS = ["group", "sha256", "path", "action", "target"]
MODES = {"preview": {}, "quarantine": {"do": True}, "delete": {"do": True, "delete": True}}


def _dupes(tmp_path, names=("keep.tif", "dupe.tif"), data=COPY):
    root = tmp_path / "batch"
    root.mkdir(exist_ok=True)
    for n in names:
        (root / n).parent.mkdir(parents=True, exist_ok=True)
        (root / n).write_bytes(data)
    return root


def _apply(tmp_path, root, rows, mode="quarantine", name="decisions"):
    sheet = tmp_path / f"{name}.csv"
    csvio.write(sheet, [{"group": "", "sha256": "", "target": "", **r} for r in rows],
                APPLY_FIELDS)  # fmt: skip
    log = tmp_path / f"{name}-{mode}.log.csv"
    result = apply.run(root, sheet, log, **MODES[mode], **quiet)
    return result, {(r["path"], r["action"]): r for r in csvio.read(log)}


def _g(path, action, group="1", sha=COPY_SHA, **more):
    return {"group": group, "sha256": sha, "path": path, "action": action, **more}


def _gone(root, rel, mode):
    """Removed as the mode removes: still there in a preview, in _removed/ or gone."""
    if mode == "preview":
        return False
    quarantined = (root / "_removed" / rel).exists()
    return not (root / rel).exists() and (quarantined if mode == "quarantine" else True)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("keeper", ["missing", "changed", "unreadable"])
def test_a_duplicate_isnt_removed_without_a_verified_keeper(tmp_path, mode, keeper,
                                                            monkeypatch):  # fmt: skip
    root = _dupes(tmp_path)
    if keeper == "missing":
        (root / "keep.tif").unlink()
    elif keeper == "changed":  # the same length, other bytes
        (root / "keep.tif").write_bytes(b"X" + COPY[1:])
    else:
        real = apply._sha256

        def sha(path):
            if Path(path).name == "keep.tif":
                raise PermissionError(13, "Permission denied")
            return real(path)

        monkeypatch.setattr(apply, "_sha256", sha)
    result, log = _apply(tmp_path, root, [_g("keep.tif", "keep"), _g("dupe.tif", "remove")],
                         mode)  # fmt: skip
    assert (root / "dupe.tif").read_bytes() == COPY  # the last good copy stays
    entry = log[("dupe.tif", "remove")]
    assert entry["result"] == "skipped" and "no verified surviving copy" in entry["detail"]
    assert "keep.tif" in entry["detail"]
    assert result["done"] == result["would do"] == 0


@pytest.mark.parametrize("mode", MODES)
def test_a_path_listed_twice_cant_keep_itself(tmp_path, mode):
    root = _dupes(tmp_path, names=("dupe.tif",))
    _, log = _apply(tmp_path, root, [_g("dupe.tif", "keep"), _g("dupe.tif", "remove")], mode)
    assert (root / "dupe.tif").read_bytes() == COPY
    assert log[("dupe.tif", "remove")]["result"] == "skipped"


@pytest.mark.parametrize("mode", MODES)
def test_every_copy_marked_remove_keeps_them_all(tmp_path, mode):
    root = _dupes(tmp_path)
    _, log = _apply(tmp_path, root, [_g("keep.tif", "remove"), _g("dupe.tif", "remove")], mode)
    assert (root / "keep.tif").exists() and (root / "dupe.tif").exists()
    assert {log[(p, "remove")]["result"] for p in ("keep.tif", "dupe.tif")} == {"skipped"}


@pytest.mark.parametrize("mode", MODES)
def test_a_three_copy_group_loses_two_and_says_which_survived(tmp_path, mode):
    root = _dupes(tmp_path, names=("keep.tif", "a.tif", "b.tif"))
    rows = [_g("a.tif", "remove"), _g("keep.tif", "keep"), _g("b.tif", "remove")]
    _, log = _apply(tmp_path, root, rows, mode)
    for rel in ("a.tif", "b.tif"):
        entry = log[(rel, "remove")]
        assert entry["result"] == ("would do" if mode == "preview" else "done")
        assert "keep.tif" in entry["detail"] and "SHA-256" in entry["detail"]
        assert _gone(root, rel, mode) == (mode != "preview")
    assert (root / "keep.tif").read_bytes() == COPY
    if mode == "quarantine":
        assert (root / "_removed" / "a.tif").read_bytes() == COPY


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("order", ["remove first", "move first"])
def test_a_keeper_moved_in_the_same_sheet_vouches_from_where_it_went(tmp_path, mode, order):
    root = _dupes(tmp_path)
    rows = [_g("dupe.tif", "remove"), _g("keep.tif", "move", target="kept/keep.tif")]
    if order == "move first":
        rows.reverse()
    _, log = _apply(tmp_path, root, rows, mode)
    entry = log[("dupe.tif", "remove")]
    assert entry["result"] == ("would do" if mode == "preview" else "done"), entry["detail"]
    assert "kept/keep.tif" in entry["detail"]
    if mode != "preview":
        assert (root / "kept/keep.tif").read_bytes() == COPY and _gone(root, "dupe.tif", mode)


@pytest.mark.parametrize("mode", MODES)
def test_a_failed_move_doesnt_make_its_occupied_destination_a_keeper(tmp_path, mode):
    """keep.tif isn't there, so its move fails; kept/keep.tif already exists with the same
    bytes, but it isn't the keeper the sheet planned, so it can't vouch."""
    root = _dupes(tmp_path, names=("dupe.tif", "kept/keep.tif"))
    rows = [_g("keep.tif", "move", target="kept/keep.tif"), _g("dupe.tif", "remove")]
    _, log = _apply(tmp_path, root, rows, mode)
    assert (root / "dupe.tif").read_bytes() == COPY
    assert log[("dupe.tif", "remove")]["result"] == "skipped"


@pytest.mark.parametrize("mode", MODES)
def test_aliases_of_the_file_being_removed_cant_vouch_for_it(tmp_path, mode):
    root = _dupes(tmp_path, names=("dupe.tif",))
    os.link(root / "dupe.tif", root / "hardlink.tif")  # the same file under another name
    (root / "symlink.tif").symlink_to(root / "dupe.tif")
    rows = [_g("hardlink.tif", "keep"), _g("symlink.tif", "keep"), _g("dupe.tif", "remove")]
    _, log = _apply(tmp_path, root, rows, mode)
    assert (root / "dupe.tif").read_bytes() == COPY
    entry = log[("dupe.tif", "remove")]
    assert entry["result"] == "skipped" and "no verified surviving copy" in entry["detail"]


@pytest.mark.parametrize("mode", MODES)
def test_a_keeper_outside_the_collection_cant_vouch(tmp_path, mode):
    root = _dupes(tmp_path, names=("dupe.tif",))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep.tif").write_bytes(COPY)
    (root / "linked").symlink_to(elsewhere)  # a folder inside that resolves outside
    _, log = _apply(tmp_path, root, [_g("linked/keep.tif", "keep"), _g("dupe.tif", "remove")],
                    mode)  # fmt: skip
    assert (root / "dupe.tif").exists() and log[("dupe.tif", "remove")]["result"] == "skipped"


@pytest.mark.parametrize("mode", MODES)
def test_a_keeper_removed_by_another_row_cant_vouch(tmp_path, mode):
    """keep.tif keeps group 1, but another row, ungrouped, removes it."""
    root = _dupes(tmp_path)
    rows = [_g("keep.tif", "keep"), _g("dupe.tif", "remove"),
            {"path": "keep.tif", "action": "remove"}]  # fmt: skip
    _, log = _apply(tmp_path, root, rows, mode)
    assert (root / "dupe.tif").read_bytes() == COPY  # group 1's removal had no keeper to trust
    entry = log[("dupe.tif", "remove")]
    assert entry["result"] == "skipped" and "no verified surviving copy" in entry["detail"]


@pytest.mark.parametrize("mode", MODES)
def test_a_move_into_a_path_being_removed_skips_both(tmp_path, mode):
    """A is removed (group 1 keeps C); B is moved to A. Moving first would find A occupied,
    and removing A then would leave it empty: neither happens, and both say why."""
    root = _dupes(tmp_path, names=("A.tif", "C.tif"))
    (root / "B.tif").write_bytes(b"another file")
    rows = [_g("A.tif", "remove"), _g("C.tif", "keep"),
            {"path": "B.tif", "action": "move", "target": "A.tif"}]  # fmt: skip
    _, log = _apply(tmp_path, root, rows, mode)
    assert (root / "A.tif").read_bytes() == COPY
    assert (root / "B.tif").read_bytes() == b"another file"
    for key in (("A.tif", "remove"), ("B.tif", "move")):
        assert log[key]["result"] == "skipped" and "A.tif" in log[key]["detail"]


@pytest.mark.parametrize("mode", ["quarantine", "delete"])
def test_a_keeper_changed_between_removals_stops_the_next_one(tmp_path, mode, monkeypatch):
    root = _dupes(tmp_path, names=("keep.tif", "a.tif", "b.tif"))
    real_move, real_unlink = apply.shutil.move, Path.unlink

    def changed_after(fn):
        def wrapped(*a, **k):
            out = fn(*a, **k)
            (root / "keep.tif").write_bytes(b"X" + COPY[1:])  # after the first removal
            return out

        return wrapped

    monkeypatch.setattr(apply.shutil, "move", changed_after(real_move))
    monkeypatch.setattr(Path, "unlink", changed_after(real_unlink))
    rows = [_g("keep.tif", "keep"), _g("a.tif", "remove"), _g("b.tif", "remove")]
    _, log = _apply(tmp_path, root, rows, mode)
    assert log[("a.tif", "remove")]["result"] == "done"
    assert log[("b.tif", "remove")]["result"] == "skipped"
    assert (root / "b.tif").read_bytes() == COPY


@pytest.mark.parametrize("evidence", ["missing", "invalid", "conflicting"])
def test_a_group_without_sound_evidence_isnt_weeded_but_others_are(tmp_path, evidence):
    root = _dupes(tmp_path, names=("keep.tif", "dupe.tif", "k2.tif", "d2.tif"))
    sha = {"missing": "", "invalid": "not-a-checksum", "conflicting": COPY_SHA}[evidence]
    other = "0" * 64 if evidence == "conflicting" else sha
    rows = [_g("keep.tif", "keep", sha=sha), _g("dupe.tif", "remove", sha=other),
            _g("k2.tif", "keep", group="2"), _g("d2.tif", "remove", group="2")]  # fmt: skip
    _, log = _apply(tmp_path, root, rows)
    assert (root / "dupe.tif").exists()
    assert log[("dupe.tif", "remove")]["result"] == "skipped"
    assert "SHA-256" in log[("dupe.tif", "remove")]["detail"]
    assert log[("d2.tif", "remove")]["result"] == "done"  # the other group goes ahead


@pytest.mark.parametrize("mode", MODES)
def test_a_blank_action_keeps_when_verified_and_an_unknown_one_doesnt(tmp_path, mode):
    root = _dupes(tmp_path, names=("keep.tif", "dupe.tif", "k2.tif", "d2.tif"))
    rows = [_g("keep.tif", ""), _g("dupe.tif", "remove"),
            _g("k2.tif", "archive", group="2"), _g("d2.tif", "remove", group="2")]  # fmt: skip
    _, log = _apply(tmp_path, root, rows, mode)
    assert log[("dupe.tif", "remove")]["result"] == ("would do" if mode == "preview" else "done")
    assert log[("d2.tif", "remove")]["result"] == "skipped" and (root / "d2.tif").exists()


def test_a_preview_says_what_the_run_then_does(tmp_path):
    root = _dupes(tmp_path, names=("keep.tif", "a.tif", "b.tif", "C.tif", "lone.tif"))
    (root / "B.tif").write_bytes(b"another file")
    (root / "keep.tif").write_bytes(b"X" + COPY[1:])  # group 2's keeper doesn't match
    rows = [_g("a.tif", "remove"), _g("C.tif", "move", target="moved/C.tif"),
            _g("keep.tif", "keep", group="2"), _g("b.tif", "remove", group="2"),
            {"path": "lone.tif", "action": "rename", "target": "renamed.tif"},
            {"path": "B.tif", "action": "move", "target": "a.tif"}]  # fmt: skip
    _, preview = _apply(tmp_path, root, rows, "preview")
    _, done = _apply(tmp_path, root, rows, "quarantine")
    as_done = {"would do": "done", "skipped": "skipped", "failed": "failed"}
    assert {k: as_done[v["result"]] for k, v in preview.items()} == {
        k: v["result"] for k, v in done.items()}  # fmt: skip


def test_a_different_file_put_where_a_removal_was_planned_isnt_removed(tmp_path, monkeypatch):
    """While the moves run, dupe.tif is replaced by another file with the same bytes. The
    removal planned was of the file that was there: this one is left alone."""
    root = _dupes(tmp_path, names=("keep.tif", "dupe.tif", "x.tif"))
    real = apply.shutil.move

    def move(src, dst):
        out = real(src, dst)
        if Path(src).name == "x.tif":
            new = root / "dupe.new"
            new.write_bytes(COPY)
            os.replace(new, root / "dupe.tif")
        return out

    monkeypatch.setattr(apply.shutil, "move", move)
    rows = [_g("keep.tif", "keep"), _g("dupe.tif", "remove"),
            {"path": "x.tif", "action": "move", "target": "moved/x.tif"}]  # fmt: skip
    _, log = _apply(tmp_path, root, rows)
    assert (root / "dupe.tif").exists()
    entry = log[("dupe.tif", "remove")]
    assert entry["result"] == "skipped" and "a different file" in entry["detail"]


def test_sheets_without_grouped_removals_keep_their_row_order(tmp_path):
    """Compatibility: with no grouped removals, rows run in order as before, so a removal
    listed first frees its path for a move listed after it."""
    root = _dupes(tmp_path, names=("A.tif",))
    (root / "B.tif").write_bytes(b"another file")
    rows = [{"path": "A.tif", "action": "remove"},
            {"path": "B.tif", "action": "move", "target": "A.tif"}]  # fmt: skip
    result, _ = _apply(tmp_path, root, rows)
    assert result["done"] == 2 and (root / "A.tif").read_bytes() == b"another file"
    assert (root / "_removed" / "A.tif").read_bytes() == COPY


# ---- review of #18: identity across moves, preview agreement, whitespace -------------------

ORDERS = list(__import__("itertools").permutations(range(3)))


def _valid_copies(root):
    """Files in the collection, outside quarantine, with the group's bytes."""
    return [p for p in root.rglob("*") if p.is_file() and not p.is_symlink()
            and "_removed" not in p.relative_to(root).parts and p.read_bytes() == COPY]  # fmt: skip


def _agree(preview, done):
    as_done = {"would do": "done", "skipped": "skipped", "failed": "failed"}
    return {k: as_done[v["result"]] for k, v in preview.items()} == {
        k: v["result"] for k, v in done.items()}  # fmt: skip


def _fresh(tmp_path, n):
    t = tmp_path / f"run{n}"
    t.mkdir()
    return t


@pytest.mark.parametrize("mode", ["quarantine", "delete"])
@pytest.mark.parametrize("order", ORDERS, ids=lambda o: "".join(map(str, o)))
def test_a_removal_through_a_linked_folder_cant_take_the_last_copy(tmp_path, mode, order):
    """Review of #18, 1: a and b are copies; alias links to kept/. Grouped: remove b, move a
    to kept/a. Ungrouped: remove alias/a, which is where a is going. In every row order, a
    valid copy must remain, and the preview must say what the run does."""
    root = _dupes(tmp_path, names=("a.tif", "b.tif"))
    (root / "kept").mkdir()
    (root / "alias").symlink_to(root / "kept")
    rows = [_g("b.tif", "remove"), {"path": "alias/a.tif", "action": "remove"},
            _g("a.tif", "move", target="kept/a.tif")]  # fmt: skip
    rows = [rows[i] for i in order]
    _, preview = _apply(tmp_path, root, rows, "preview")
    _, done = _apply(tmp_path, root, rows, mode)
    assert _valid_copies(root), f"no copy left: {done}"
    assert _agree(preview, done)


@pytest.mark.parametrize("mode", ["quarantine", "delete"])
def test_a_keeper_path_filled_by_a_move_cant_vouch(tmp_path, mode):
    """Review of #18, 2: a and b are copies; new.tif doesn't exist. Grouped: keep new.tif,
    remove b. Ungrouped: move a to new.tif. A keeper vouches for the file it named when the
    sheet was read; new.tif named none, so b stays, in the preview and the run alike."""
    root = _dupes(tmp_path, names=("a.tif", "b.tif"))
    rows = [_g("new.tif", "keep"), _g("b.tif", "remove"),
            {"path": "a.tif", "action": "move", "target": "new.tif"}]  # fmt: skip
    _, preview = _apply(tmp_path, root, rows, "preview")
    _, done = _apply(tmp_path, root, rows, mode)
    assert preview[("b.tif", "remove")]["result"] == "skipped"
    assert _agree(preview, done) and (root / "b.tif").read_bytes() == COPY


@pytest.mark.parametrize("mode", ["quarantine", "delete"])
def test_a_keeper_moved_by_another_row_is_followed(tmp_path, mode):
    """keep.tif keeps group 1; an ungrouped row moves it to moved/keep.tif. The keeper is
    the file, wherever it goes: dupe.tif's removal is vouched for from moved/keep.tif, in
    the preview and the run alike."""
    root = _dupes(tmp_path)
    rows = [_g("keep.tif", "keep"), _g("dupe.tif", "remove"),
            {"path": "keep.tif", "action": "move", "target": "moved/keep.tif"}]  # fmt: skip
    _, preview = _apply(tmp_path, root, rows, "preview")
    _, done = _apply(tmp_path, root, rows, mode)
    assert _agree(preview, done)
    assert done[("dupe.tif", "remove")]["result"] == "done"
    assert "moved/keep.tif" in done[("dupe.tif", "remove")]["detail"]
    assert (root / "moved/keep.tif").read_bytes() == COPY


@pytest.mark.parametrize("mode", ["quarantine", "delete"])
@pytest.mark.parametrize("where", ["quarantine", "outside"])
def test_a_keeper_moved_where_it_cant_vouch_doesnt_in_the_preview_either(tmp_path, mode, where):
    """Codex P2: a keeper moved into _removed/, or through a link out of the collection,
    can't vouch: the preview must say so too, not only the run."""
    root = _dupes(tmp_path)
    if where == "outside":
        (tmp_path / "elsewhere").mkdir()
        (root / "out").symlink_to(tmp_path / "elsewhere")
        target = "out/keep.tif"
    else:
        target = "_removed/kept/keep.tif"
    rows = [_g("keep.tif", "move", target=target), _g("dupe.tif", "remove")]
    _, preview = _apply(tmp_path, root, rows, "preview")
    _, done = _apply(tmp_path, root, rows, mode)
    assert preview[("dupe.tif", "remove")]["result"] == "skipped"
    assert _agree(preview, done) and (root / "dupe.tif").read_bytes() == COPY


@pytest.mark.parametrize("mode", ["quarantine", "delete"])
@pytest.mark.parametrize("order", ["forward", "reverse"])
def test_chained_moves_are_skipped_alike_in_the_preview_and_the_run(tmp_path, mode, order):
    """keep.tif moves to step.tif, and step.tif to final.tif: whether the second finds a
    file depends on the first. Both are skipped, in the preview and the run alike."""
    root = _dupes(tmp_path)
    rows = [_g("keep.tif", "move", target="step.tif"), _g("dupe.tif", "remove"),
            {"path": "step.tif", "action": "move", "target": "final.tif"}]  # fmt: skip
    if order == "reverse":
        rows.reverse()
    _, preview = _apply(tmp_path, root, rows, "preview")
    _, done = _apply(tmp_path, root, rows, mode)
    assert _agree(preview, done)
    assert done[("step.tif", "move")]["result"] == "skipped"
    assert _valid_copies(root)


@pytest.mark.parametrize("mode", MODES)
def test_a_spaced_name_is_its_own_file(tmp_path, mode):
    """Review of #18, 3: "a.tif " (a trailing space) is a different name from "a.tif"."""
    root = _dupes(tmp_path, names=("a.tif ", "dupe.tif"))
    _, log = _apply(tmp_path, root, [_g("a.tif ", "keep"), _g("dupe.tif", "remove")], mode)
    entry = log[("dupe.tif", "remove")]
    assert entry["result"] == ("would do" if mode == "preview" else "done"), entry["detail"]
    assert "a.tif " in entry["detail"]


@pytest.mark.parametrize("mode", MODES)
def test_a_missing_spaced_name_isnt_vouched_for_by_its_unspaced_neighbour(tmp_path, mode):
    root = _dupes(tmp_path, names=("a.tif", "dupe.tif"))
    _, log = _apply(tmp_path, root, [_g("a.tif ", "keep"), _g("dupe.tif", "remove")], mode)
    assert log[("dupe.tif", "remove")]["result"] == "skipped"
    assert (root / "dupe.tif").read_bytes() == COPY


# ---- second review of #18: the run never removes more than its preview authorized ---------


def _authorized(preview, done):
    """What the run removed is within what the unchanged preview said it would remove."""
    would = {k for k, v in preview.items() if k[1] == "remove" and v["result"] == "would do"}
    did = {k for k, v in done.items() if k[1] == "remove" and v["result"] == "done"}
    return did <= would


@pytest.mark.parametrize("mode", ["quarantine", "delete"])
@pytest.mark.parametrize("order", ["move first", "remove first"])
def test_a_keeper_restored_from_quarantine_is_judged_alike(tmp_path, mode, order):
    """Second review, 1: _removed/a.tif is moved back to a.tif and b.tif removed. Where a
    keeper is read from isn't where it's judged: it ends up in the collection, so it can
    vouch, in the preview and the run alike."""
    root = _dupes(tmp_path, names=("_removed/a.tif", "b.tif"))
    rows = [_g("_removed/a.tif", "move", target="a.tif"), _g("b.tif", "remove")]
    if order == "remove first":
        rows.reverse()
    _, preview = _apply(tmp_path, root, rows, "preview")
    _, done = _apply(tmp_path, root, rows, mode)
    assert _agree(preview, done) and _authorized(preview, done)
    assert preview[("b.tif", "remove")]["result"] == "would do"
    assert (root / "a.tif").read_bytes() == COPY


@pytest.mark.parametrize("mode", ["quarantine", "delete"])
@pytest.mark.parametrize("order", ["move first", "remove first"])
def test_a_move_whose_folder_is_a_file_doesnt_let_a_removal_through(tmp_path, mode, order):
    """Second review, 2: _removed/x is a file, so a.tif can't be moved to _removed/x/a.tif.
    The plan sees that: the move isn't done, and b.tif's removal is judged the same way in
    the preview and the run."""
    root = _dupes(tmp_path, names=("a.tif", "b.tif"))
    (root / "_removed").mkdir()
    (root / "_removed" / "x").write_bytes(b"a file, not a folder")
    rows = [_g("a.tif", "move", target="_removed/x/a.tif"), _g("b.tif", "remove")]
    if order == "remove first":
        rows.reverse()
    _, preview = _apply(tmp_path, root, rows, "preview")
    _, done = _apply(tmp_path, root, rows, mode)
    assert _agree(preview, done) and _authorized(preview, done)
    assert preview[("a.tif", "move")]["result"] == "skipped"
    assert "isn't a folder" in preview[("a.tif", "move")]["detail"]
    assert _valid_copies(root)


@pytest.mark.parametrize("mode", ["quarantine", "delete"])
@pytest.mark.parametrize("order", ["move first", "remove first"])
def test_a_move_that_fails_in_the_run_doesnt_enable_a_removal(tmp_path, mode, order,
                                                              monkeypatch):  # fmt: skip
    """The preview excluded b.tif's removal because its keeper was going to quarantine; in
    the run, that move fails for a reason no plan could see. The keeper is still where it
    was, but the removal waits for a fresh preview rather than going ahead."""
    root = _dupes(tmp_path, names=("a.tif", "b.tif"))
    rows = [_g("a.tif", "move", target="_removed/kept/a.tif"), _g("b.tif", "remove")]
    if order == "remove first":
        rows.reverse()
    _, preview = _apply(tmp_path, root, rows, "preview")
    real = apply.shutil.move

    def move(src, dst):
        if Path(src).name == "a.tif":
            raise OSError(5, "Input/output error")
        return real(src, dst)

    monkeypatch.setattr(apply.shutil, "move", move)
    _, done = _apply(tmp_path, root, rows, mode)
    assert _authorized(preview, done)
    entry = done[("b.tif", "remove")]
    assert entry["result"] == "skipped" and "quarantine" in entry["detail"]
    assert (root / "b.tif").read_bytes() == COPY


@pytest.mark.parametrize("mode", ["quarantine", "delete"])
def test_a_move_that_fails_in_the_run_cant_vouch_even_where_the_preview_said_yes(
    tmp_path, mode, monkeypatch
):
    """The preview authorized b.tif's removal against a.tif at moved/a.tif; the move fails in
    the run. Nothing removed goes beyond the preview, and the keeper's move not happening
    stops the removal it was to vouch for."""
    root = _dupes(tmp_path, names=("a.tif", "b.tif"))
    rows = [_g("a.tif", "move", target="moved/a.tif"), _g("b.tif", "remove")]
    _, preview = _apply(tmp_path, root, rows, "preview")
    assert preview[("b.tif", "remove")]["result"] == "would do"
    real = apply.shutil.move

    def move(src, dst):
        if Path(src).name == "a.tif":
            raise OSError(5, "Input/output error")
        return real(src, dst)

    monkeypatch.setattr(apply.shutil, "move", move)
    _, done = _apply(tmp_path, root, rows, mode)
    assert _authorized(preview, done)
    assert done[("b.tif", "remove")]["result"] == "skipped"
    assert _valid_copies(root)


# ---- third review of #18: one plan, decided before anything changes -----------------------


def _subset_case(tmp_path, rows, mode, order, files):
    """The same sheet, previewed and then run, with the same --delete setting."""
    root = _dupes(tmp_path, names=files)
    sheet = tmp_path / "decisions.csv"
    csvio.write(sheet, [{"group": "", "sha256": "", "target": "", **rows[i]} for i in order],
                APPLY_FIELDS)  # fmt: skip
    logs = {}
    for do in (False, True):
        log = tmp_path / f"{mode}-{do}.log.csv"
        apply.run(root, sheet, log, do=do, delete=mode == "delete", **quiet)
        logs[do] = {(r["path"], r["action"]): r for r in csvio.read(log)}
    return root, logs[False], logs[True]


@pytest.mark.parametrize("mode", ["quarantine", "delete"])
@pytest.mark.parametrize("order", ORDERS, ids=lambda o: "".join(map(str, o)))
def test_a_destination_made_a_folder_by_an_earlier_move_lets_nothing_through(tmp_path, mode,
                                                                             order):  # fmt: skip
    """Third review, 1: x.tif is moved to _removed/kept/sub (ungrouped), a.tif to
    _removed/kept (group 1), and b.tif removed (group 1). The first move makes _removed/kept
    a folder; whatever the second then does, b.tif may go only if the preview said so."""
    rows = [{"path": "x.tif", "action": "move", "target": "_removed/kept/sub"},
            _g("a.tif", "move", target="_removed/kept"), _g("b.tif", "remove")]  # fmt: skip
    root, preview, done = _subset_case(tmp_path, rows, mode, order, ("a.tif", "b.tif", "x.tif"))
    assert _authorized(preview, done), (preview, done)
    assert _agree(preview, done)
    assert _valid_copies(root)


@pytest.mark.parametrize("order", ["move first", "remove first"])
def test_a_quarantine_slot_vacated_by_a_move_lets_nothing_through(tmp_path, order):
    """Third review, 2: _removed/b.tif and b.tif are copies. _removed/b.tif is moved to
    a.tif, and b.tif removed into quarantine, where _removed/b.tif was. The preview finds
    that slot taken; the run must not use it once the move has emptied it."""
    rows = [_g("_removed/b.tif", "move", target="a.tif"), _g("b.tif", "remove")]
    if order == "remove first":
        rows.reverse()
    root = _dupes(tmp_path, names=("_removed/b.tif", "b.tif"))
    _, preview = _apply(tmp_path, root, rows, "preview")
    _, done = _apply(tmp_path, root, rows, "quarantine")
    assert _authorized(preview, done), (preview, done)
    assert _agree(preview, done)
    assert _valid_copies(root)


@pytest.mark.parametrize("mode", ["quarantine", "delete"])
@pytest.mark.parametrize("order", ORDERS, ids=lambda o: "".join(map(str, o)))
def test_a_move_freeing_another_moves_destination_lets_nothing_through(tmp_path, mode, order):
    """The same kind of dependency the other way: k.tif's move vacates kept.tif, which
    a.tif is to be moved to. However the rows fall, the run removes nothing the preview
    didn't show."""
    rows = [{"path": "kept.tif", "action": "move", "target": "elsewhere.tif"},
            _g("a.tif", "move", target="kept.tif"), _g("b.tif", "remove")]  # fmt: skip
    root, preview, done = _subset_case(tmp_path, rows, mode, order,
                                       ("a.tif", "b.tif", "kept.tif"))  # fmt: skip
    assert _authorized(preview, done), (preview, done)
    assert _valid_copies(root)


def _random_sheet(rnd, names):
    """A sheet shaped like the trouble found in review: a grouped removal of a copy, and
    moves among copies, quarantine, a linked folder and paths inside one another."""
    targets = ["kept", "kept/sub", "kept/a.tif", "alias/a.tif", "new.tif", "_removed/kept",
               "_removed/kept/sub", "_removed/b.tif", "a.tif", "c.tif", "d/x.tif/y"]  # fmt: skip
    sources = [*names, "_removed/b.tif", "alias/a.tif", "new.tif", "d/x.tif", "a.tif "]
    rows = [{"path": rnd.choice(names), "action": "remove", "group": "1", "sha256": COPY_SHA}]
    for _ in range(rnd.randint(1, 4)):
        action = rnd.choice(["move", "move", "move", "remove", "keep", "rename"])
        row = {"path": rnd.choice(sources), "action": action}
        if action == "move":
            row["target"] = rnd.choice(targets)
        elif action == "rename":
            row["target"] = rnd.choice(["z.tif", "b.tif", "a.tif "])
        if rnd.random() < 0.6:
            row.update(group="1", sha256=COPY_SHA)
        rows.append(row)
    rnd.shuffle(rows)
    return rows


@pytest.mark.parametrize("seed", range(400))
def test_no_sheet_removes_more_than_its_preview_or_loses_the_last_copy(tmp_path, seed):
    """Generated sheets over a batch with copies, a quarantined copy, an unrelated file and a
    linked folder, previewed then run with the same --delete: the run removes nothing the
    preview didn't show, and a group that loses a copy keeps one, out of quarantine."""
    import random

    rnd = random.Random(seed)
    delete = rnd.random() < 0.5
    root = _dupes(tmp_path, names=("a.tif", "b.tif", "c.tif", "_removed/b.tif"))
    (root / "d").mkdir()
    (root / "d" / "x.tif").write_bytes(b"not a copy")
    (root / "kept").mkdir()
    (root / "alias").symlink_to(root / "kept")
    rows = _random_sheet(rnd, ["a.tif", "b.tif", "c.tif"])
    sheet = tmp_path / "sheet.csv"
    csvio.write(sheet, [{"group": "", "sha256": "", "target": "", **r} for r in rows],
                APPLY_FIELDS)  # fmt: skip
    logs = {}
    for do in (False, True):
        log = tmp_path / f"{do}.csv"
        apply.run(root, sheet, log, do=do, delete=delete, **quiet)
        logs[do] = csvio.read(log)
    would = {(r["path"], r["action"]) for r in logs[False]
             if r["action"] == "remove" and r["result"] == "would do"}  # fmt: skip
    did = [r for r in logs[True] if r["action"] == "remove" and r["result"] == "done"]
    assert {(r["path"], r["action"]) for r in did} <= would, (rows, logs)
    if any("verified surviving copy" in r["detail"] for r in did):
        assert _valid_copies(root), (rows, logs[True])
