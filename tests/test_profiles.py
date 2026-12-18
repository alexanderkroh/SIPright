"""profiles: a spec and map bundled, duplicated to change, and pinned to a batch so it's held to
the rules it started with."""

import json
import shutil
from pathlib import Path

import pytest

from sipright import baseline, csvio, inventory, profiles
from sipright.cli import main

quiet = {"log": lambda *_: None}


def _deeper(prof):
    """Allow a folder level more: the depth rule the sample batch breaks no longer applies."""
    spec = prof.spec.read_text(encoding="utf-8").replace("max_depth: 1", "max_depth: 2")
    prof.spec.write_text(spec, encoding="utf-8")


def _bump(prof, version):
    about = prof.path / "profile.yaml"
    about.write_text(about.read_text().replace("version: 1", f"version: {version}"))


def test_the_built_in_profile(own_profiles):
    found = {p.id: p for p in profiles.available()}
    assert set(found) == {"meap", "fadgi"}
    assert all(p.builtin for p in found.values())
    meap = found["meap"]
    assert meap.builtin and meap.id == "meap" and meap.version == "2" and meap.map
    assert "MEAP" in meap.name and meap.checksum == profiles.checksum(meap.path)
    assert profiles.find("meap").path == meap.path == profiles.find(meap.name.upper()).path
    with pytest.raises(ValueError, match="no profile called"):
        profiles.find("nothing like it")


def test_duplicating_to_change(own_profiles):
    meap = profiles.find("meap")
    mine = profiles.duplicate(meap, "UCLA variant")
    assert mine.path.parent == own_profiles and mine.id == "ucla-variant" and not mine.builtin
    assert mine.version == "1" and mine.based_on == meap.label()
    assert mine.spec.read_bytes() == meap.spec.read_bytes()
    assert profiles.duplicate(meap, "UCLA variant").id == "ucla-variant-2"  # never overwritten
    yours = [p.name for p in profiles.available() if not p.builtin]
    assert yours == ["UCLA variant", "UCLA variant"]
    # A folder that isn't a readable profile is left out of the list, not fatal
    (own_profiles / "broken").mkdir()
    (own_profiles / "broken/profile.yaml").write_text("name: [unclosed\n")
    (own_profiles / "broken/spec.yaml").write_text("filenames: {}\n")
    problems = []
    assert len([p for p in profiles.available(problems) if not p.builtin]) == 2
    assert problems and problems[0][0].endswith("broken")
    with pytest.raises(ValueError, match="can't be read"):
        profiles.load(own_profiles / "broken")


def test_pinning_holds_a_batch_to_its_rules(delivery, tmp_path):
    out = tmp_path / "results"
    mine = profiles.duplicate(profiles.find("meap"), "Ours")
    meta = profiles.pin(mine, out, **quiet)
    assert meta["name"] == "Ours" and meta["checksum"] == mine.checksum
    assert (out / "profile/spec.yaml").read_bytes() == mine.spec.read_bytes()
    (event,) = csvio.read(out / "history.csv")
    assert event["type"] == "policy assignment" and event["new_sha256"] == mine.checksum
    assert profiles.pin(mine, out, **quiet) == meta  # the same again: nothing new
    assert len(csvio.read(out / "history.csv")) == 1
    # The baseline says which rules the batch was frozen under
    inventory.run(delivery, out / "inventory.csv", **quiet)
    b = baseline.establish(out / "inventory.csv", out, **quiet)
    assert b["profile"] == {"name": "Ours", "version": "1", "checksum": mine.checksum}
    assert "profile Ours v1" in csvio.read(out / "history.csv")[-1]["detail"]

    # The profile changes: noticed, but the batch keeps the copy it was pinned to
    assert profiles.status(out)["state"] == "same"
    _deeper(mine)
    _bump(mine, 2)
    st = profiles.status(out)
    assert st["state"] == "changed" and st["latest"]["version"] == "2" and st["version"] == "1"
    spec, _ = profiles.rules(out, "elsewhere.yaml")
    assert "max_depth: 1" in Path(spec).read_text()
    assert profiles.rules(tmp_path / "unpinned", "elsewhere.yaml") == ("elsewhere.yaml", "")

    # Moving to the new version needs a reason, and keeps the old copy
    with pytest.raises(ValueError, match="Say why"):
        profiles.pin(profiles.find(mine.path), out, **quiet)
    profiles.pin(profiles.find(mine.path), out, reason="depth relaxed by the program", **quiet)
    assert profiles.status(out)["state"] == "same" and profiles.status(out)["version"] == "2"
    (old,) = (out / "baselines").glob("profile-*")
    assert json.loads((old / "pinned.json").read_text())["version"] == "1"
    last = csvio.read(out / "history.csv")[-1]
    assert last["detail"] == "Changed from Ours v1 to Ours v2; depth relaxed by the program"

    # Editing the pinned copy by hand is noticed too
    (out / "profile/spec.yaml").write_text("filenames: {}\n")
    assert profiles.status(out)["state"] == "altered"
    # And a source that's gone leaves the pinned copy in use
    (out / "profile/spec.yaml").write_bytes(mine.spec.read_bytes())
    shutil.rmtree(mine.path)
    assert profiles.status(out)["state"] == "missing"


def test_the_command_line(delivery, tmp_path, capsys):
    out = tmp_path / "results"
    assert main(["profile", "duplicate", "meap", "--as", "Ours"]) == 0
    assert main(["profile", "list"]) == 0
    assert "Ours v1" in capsys.readouterr().out
    assert main(["profile", "show", str(out)]) == 1
    assert main(["profile", "pin", "Ours", str(out)]) == 0
    main(["inventory", str(delivery), "-o", str(out / "inventory.csv")])
    # --profile in place of --spec; the depth problem is there under these rules
    main(["check", str(out / "inventory.csv"), "--profile", "Ours", "-o", str(out / "i.csv")])
    assert any(r["rule"] == "folder depth" for r in csvio.read(out / "i.csv"))
    # The profile is relaxed: the batch's pinned copy still applies, with a note
    _deeper(profiles.find("Ours"))
    capsys.readouterr()
    main(["check", str(out / "inventory.csv"), "--profile", "Ours", "-o", str(out / "i.csv")])
    assert any(r["rule"] == "folder depth" for r in csvio.read(out / "i.csv"))
    assert "pinned to Ours v1" in capsys.readouterr().err
    assert main(["profile", "show", str(out)]) == 0
    assert "changed since" in capsys.readouterr().out
    assert main(["profile", "pin", "Ours", str(out)]) == 2  # no reason given
    assert main(["profile", "pin", "Ours", str(out), "--reason", "relaxed"]) == 0
    main(["check", str(out / "inventory.csv"), "-o", str(out / "i.csv")])
    assert not any(r["rule"] == "folder depth" for r in csvio.read(out / "i.csv"))


def test_packages_say_which_rules_the_batch_was_held_to(delivery, tmp_path, sheet):
    import zipfile

    from test_steps import _mets_schema

    from sipright import package

    etree, schema = _mets_schema()
    out = tmp_path / "results"
    meap = profiles.find("meap")
    profiles.pin(meap, out, **quiet)
    inventory.run(delivery, out / "inventory.csv", **quiet)
    package.run(delivery, sheet, meap.map, out / "packages", inventory=out / "inventory.csv",
                **quiet)  # fmt: skip
    doc = etree.fromstring(zipfile.ZipFile(out / "packages/meap1234_ph_0001.zip").read("mets.xml"))
    assert schema.validate(doc), schema.error_log
    ns = {"m": "http://www.loc.gov/METS/", "p": "http://www.loc.gov/premis/v3"}
    (event,) = doc.findall(".//p:event", ns)
    assert event.findtext("p:eventType", namespaces=ns) == "policy assignment"
    detail = event.findtext(".//p:eventDetail", namespaces=ns)
    assert detail.startswith("Policy profile pinned") and meap.checksum in detail
    assert event.find("p:linkingObjectIdentifier", ns) is None
    obj = doc.find(".//m:structMap/m:div", ns)
    assert obj.get("ADMID") == "EVENT1"  # linked from the object, not from each file
    assert all(f.get("ADMID") is None for f in doc.findall(".//m:file", ns))


def _rules_broken(profile_id, **file):
    """The rules one file breaks under a built-in profile's spec (its material given)."""
    from sipright import check

    row = {"size": "20000000", "kind": "image", "images_in_file": "1", **file}
    spec = check.load(profiles.find(profile_id).spec)
    return sorted({i["rule"] for i in check.issues([row], spec)})


GOOD_PHOTO = {
    "path": "coll042_0001.tif", "compression": "raw", "dpi": "400", "bit_depth": "16",
    "color_mode": "RGB", "icc_profile": "Adobe RGB (1998)", "material": "photographs",
}  # fmt: skip
PAGE = {
    **GOOD_PHOTO, "dpi": "300", "color_mode": "L", "bit_depth": "8",
    "icc_profile": "Gray Gamma 2.2", "compression": "tiff_lzw", "material": "books",
}  # fmt: skip


def test_fadgi_rules_follow_the_material():
    # A 16-bit Adobe RGB print at 400 ppi: FADGI three stars, but not MEAP's 8-bit sRGB
    assert _rules_broken("fadgi", **GOOD_PHOTO) == []
    assert _rules_broken("meap", **GOOD_PHOTO) == ["bit_depth", "icc_profile"]
    # An 8-bit sRGB print: sRGB fails for photographs, 8-bit only earns a warning
    srgb = {**GOOD_PHOTO, "bit_depth": "8", "icc_profile": "sRGB IEC61966-2.1"}
    assert _rules_broken("fadgi", **srgb) == ["bit_depth", "icc_profile"]
    # The same file judged as a document page is fine
    assert _rules_broken("fadgi", **{**srgb, "material": "documents"}) == []
    # A 300 ppi greyscale page: fine for a book, not for a loose document (colour only),
    # a print (400 ppi, colour, wide gamut) or a negative (1500 ppi, 16-bit)
    assert _rules_broken("fadgi", **PAGE) == []
    assert _rules_broken("fadgi", **{**PAGE, "material": "documents"}) == [
        "color_mode",
        "icc_profile",
    ]
    assert _rules_broken("fadgi", **{**PAGE, "material": "photographs"}) == [
        "bit_depth", "color_mode", "dpi", "icc_profile"]  # fmt: skip
    neg = {**PAGE, "material": "negatives", "bit_depth": "16", "color_mode": "I;16"}
    assert _rules_broken("fadgi", **neg) == ["dpi"]
    # 2000 ppi passes for a large negative, with a warning for a small one
    from sipright import check

    spec = check.load(profiles.find("fadgi").spec)
    found = list(
        check.issues(
            [{**neg, "kind": "image", "dpi": "2000", "size": "1", "images_in_file": "1"}], spec
        )
    )
    assert [(i["rule"], i["severity"], i["material"]) for i in found] == [
        ("dpi", "warning", "negatives")]  # fmt: skip
    # Newspapers are 8-bit only
    assert _rules_broken("fadgi", **{**PAGE, "material": "newspapers", "bit_depth": "16"}) == [
        "bit_depth"]  # fmt: skip
    # Rules that don't depend on the material apply to all
    assert _rules_broken("fadgi", **{**PAGE, "dpi": ""}) == ["dpi"]
    assert _rules_broken("fadgi", **{**PAGE, "compression": "jpeg"}) == ["compression"]
    for bad in ("Coll042_0001.tif", "coll042 0001.tif", "coll042_0001.tiff",
                "collection_042_box_12_folder_7_0001.tif"):  # fmt: skip
        assert "file name" in _rules_broken("fadgi", **{**PAGE, "path": bad}), bad
    assert _rules_broken("fadgi", **{**PAGE, "path": "coll-042/coll042_0001.tif"}) == []


def test_fadgi_sound_and_video_are_the_same_whatever_the_material():
    wav = {"kind": "audio", "path": "tape_001.wav", "audio_codec": "pcm_s24le",
           "sample_rate": "96000", "bit_depth": "24", "bwf": "yes"}  # fmt: skip
    assert _rules_broken("fadgi", **wav) == []
    assert _rules_broken("fadgi", **{**wav, "sample_rate": "48000", "bwf": "no"}) == [
        "bwf", "sample_rate"]  # fmt: skip
    mkv = {
        "kind": "video",
        "path": "reel_001.mkv",
        "video_codec": "ffv1",
        "pixel_format": "yuv422p10le",
        "audio_codec": "pcm_s24le",
        "sample_rate": "48000",
    }
    assert _rules_broken("fadgi", **mkv) == []
    assert _rules_broken("fadgi", **{**mkv, "path": "reel_001.mov"}) == ["video_codec"]
    assert "access copy" in _rules_broken("meap", **mkv)  # MEAP wants an .mp4; FADGI doesn't


def test_materials_come_from_the_sheet_then_the_name_then_the_default(tmp_path):
    from sipright import check, csvio, materials

    fadgi = profiles.find("fadgi")
    spec = check.load(fadgi.spec)
    rows = [{"path": p, "kind": "image"} for p in (
        "box1/coll_0001.tif", "box1/coll_0002_001.tif", "box1/coll_0002_002.tif",
        "photographs/coll_0003.tif", "box1/coll_ph_0004.tif", "box1/coll_0005.tif",
        "box1/coll_0006.tif")] + [{"path": "box1/tape_001.wav", "kind": "audio"}]  # fmt: skip
    sheet = tmp_path / "sheet.csv"
    csvio.write(sheet, [
        {"File Name": "coll_0001.tif", "Genre": "", "Type": "text"},
        {"File Name": "coll_0002", "Genre": "Books", "Type": "text"},  # genre is read first
        {"File Name": "coll_0003.tif", "Genre": "", "Type": ""},
        {"File Name": "coll_0006.tif", "Genre": "ephemera", "Type": "mixed material"},
    ], ["File Name", "Genre", "Type"])  # fmt: skip
    cfg = __import__("yaml").safe_load(fadgi.map.read_text())
    got, warnings = materials.assign(rows, spec, sheet, cfg)
    assert {p: (v["material"], v["source"]) for p, v in got.items()} == {
        "box1/coll_0001.tif": ("documents", "sheet"),
        "box1/coll_0002_001.tif": ("books", "sheet"),
        "box1/coll_0002_002.tif": ("books", "sheet"),
        "photographs/coll_0003.tif": ("photographs", "name"),
        "box1/coll_ph_0004.tif": ("photographs", "name"),
        "box1/coll_0005.tif": ("documents", "assumed"),
        "box1/coll_0006.tif": ("documents", "assumed"),
    }  # sound isn't given a material: its rules don't depend on one
    assert got["box1/coll_0002_001.tif"]["detail"] == "row 3, Genre: Books"
    assert got["box1/coll_0001.tif"]["label"] == "documents (unbound, general collections)"
    (w,) = warnings
    assert w["path"] == "box1/coll_0006.tif" and w["severity"] == "warning"
    assert w["found"] == "Genre: ephemera; Type: mixed material"
    assert "checked as documents" in w["why"] and "(assumed)" in w["why"]
    assert [(s["material"], s["source"], s["files"]) for s in materials.summary(got)] == [
        ("books", "sheet", 2), ("documents", "sheet", 1), ("documents", "assumed", 2),
        ("photographs", "name", 2)]  # fmt: skip
    # Without a sheet, the names and the default still work
    got, _ = materials.assign(rows, spec)
    assert got["box1/coll_0002_001.tif"]["source"] == "assumed"
    assert got["box1/coll_ph_0004.tif"]["source"] == "name"
    # A spec without materials gives none: its rules apply to every file
    assert materials.assign(rows, check.load(profiles.find("meap").spec)) == ({}, [])


def test_checking_writes_each_files_material(delivery, tmp_path):
    from sipright import check, csvio

    out = tmp_path / "results"
    inventory.run(delivery, out / "inventory.csv", **quiet)
    fadgi = profiles.find("fadgi")
    check.run(out / "inventory.csv", fadgi.spec, out / "issues.csv", **quiet)
    mats = csvio.read(out / "materials.csv")
    images = [r for r in csvio.read(out / "inventory.csv") if r["kind"] == "image"]
    assert {r["path"] for r in mats} == {r["path"] for r in images}
    assert {r["source"] for r in mats} <= {"name", "assumed"}
    issues = csvio.read(out / "issues.csv")
    assert all(i["material"] for i in issues if i["kind"] in ("image", "documents", "photographs"))


def test_profiles_made_before_the_rename_are_still_found(tmp_path, monkeypatch):
    from sipright import app

    monkeypatch.delenv("SIPRIGHT_PROFILES")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert profiles.user_dir() == tmp_path / "sipright/profiles"
    assert app.home_dir() == tmp_path / "sipright"
    (tmp_path / "backlog-kit/profiles").mkdir(parents=True)
    assert profiles.user_dir() == tmp_path / "backlog-kit/profiles"
    assert app.home_dir() == tmp_path / "backlog-kit"
    monkeypatch.setenv("BACKLOG_KIT_PROFILES", str(tmp_path / "elsewhere"))
    assert profiles.user_dir() == tmp_path / "elsewhere"  # the old setting still counts
    monkeypatch.delenv("BACKLOG_KIT_PROFILES")
    (tmp_path / "sipright").mkdir()
    assert profiles.user_dir() == tmp_path / "sipright/profiles"  # once the new one exists
    assert app.home_dir() == tmp_path / "sipright"
