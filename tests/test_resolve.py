"""Outstanding issues, their resolutions, decisions, producers, requests and the hold."""

from pathlib import Path

import pytest

from sipright import csvio, producers, resolve, submission
from sipright.cli import main

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "profiles/meap/spec.yaml"
MAP = ROOT / "profiles/meap/map.yaml"


@pytest.fixture
def results(delivery, sheet, tmp_path, needs_ffmpeg, capsys) -> Path:
    """Check's results for the sample delivery, and outstanding.csv from them."""
    r = tmp_path / "results"
    r.mkdir()
    inv = r / "inventory.csv"
    assert main(["inventory", str(delivery), "-o", str(inv)]) == 0
    assert main(["producer", "add", "ucla-meap", "--name", "UCLA MEAP",
                 "--contact", "meap@example.org"]) == 0  # fmt: skip
    main(["check", str(inv), "--spec", str(SPEC), "--metadata", str(sheet), "--map", str(MAP),
          "-o", str(r / "issues.csv"), "--producer", "ucla-meap"])  # fmt: skip
    main(["dupes", str(inv), "-o", str(r / "duplicates.csv")])
    main(["match", str(inv), "--metadata", str(sheet), "--map", str(MAP),
          "-o", str(r / "orphans.csv")])  # fmt: skip
    main(["fix", str(delivery), "--inventory", str(inv), "--spec", str(SPEC), "--metadata",
          str(sheet), "--map", str(MAP), "-o", str(r / "fixes.csv")])  # fmt: skip
    assert main(["outstanding", str(r), "--spec", str(SPEC)]) == 1  # issues are open
    capsys.readouterr()
    return r


def _issues(r: Path) -> dict[str, dict]:
    return resolve.issues(csvio.read(r / "outstanding.csv"))


def _rows(r: Path, issue: str) -> list[dict]:
    return [x for x in csvio.read(r / "outstanding.csv") if x["issue"] == issue]


def test_issues_group_files_by_rule_with_one_resolution_each(results):
    rows = csvio.read(results / "outstanding.csv")
    assert list(rows[0]) == resolve.FIELDS
    found = _issues(results)
    for issue in found.values():  # one resolution per issue
        assert len({x["resolution"] for x in rows if x["issue"] == issue["issue"]}) == 1
    # A property of the file as made: only the producer can send a better one, in the
    # words the profile gives.
    dpi = _rows(results, "image-dpi")
    assert [x["file"] for x in dpi] == ["Old Scans/meap1234_ph_0002.tif"]
    assert dpi[0]["resolution"] == "producer"
    assert dpi[0]["recommended"].startswith("Please scan these again at 400 to 600 dpi")
    # A safe fix that's ready.
    assert found["video-video-codec"]["resolution"] == "fix"
    # The profile marks pyramid TIFFs a curatorial decision.
    assert found["image-images-in-file"]["resolution"] == "decision"
    # Duplicates, files without metadata and wrong counts are the curator's to decide.
    assert found["duplicate-1"]["resolution"] == "decision"
    assert found["no-metadata"]["resolution"] == "decision"
    assert found["file-count-meap1234-bk-001"]["resolution"] == "decision"
    # Two badly named files, only one of which can be renamed safely: not a safe fix as a
    # whole, but the one that can says so.
    names = _rows(results, "image-file-name")
    assert {x["resolution"] for x in names} == {"decision"} and len(names) == 2
    tidy = next(x for x in names if x["file"] == "MEAP1234_ph_0004.TIF")
    assert "safe fix is ready (rename to meap1234_ph_0004.tif)" in tidy["recommended"]
    assert all(x["status"] == "open" for x in rows)
    assert submission.read(results)["status"] == "issues open"


def test_a_fix_needing_a_tool_you_dont_have_is_a_decision(results):
    fixes_csv = results / "fixes.csv"
    rows = csvio.read(fixes_csv)
    for f in rows:
        if f["fix"] == "rewrap":
            f["status"] = "needs a tool"
    csvio.write(fixes_csv, rows, list(rows[0]))
    have = resolve.issues(resolve.gather(results, tools={"ffmpeg": "/usr/bin/ffmpeg"}))
    assert have["video-video-codec"]["resolution"] == "fix"
    lacking = resolve.gather(results, tools={"ffmpeg": None})
    codec = next(x for x in lacking if x["issue"] == "video-video-codec")
    assert codec["resolution"] == "decision" and codec["recommended"].startswith("install ffmpeg")


def test_split_then_fix_then_approve(results):
    issue = "image-file-name"
    assert main(["decide", issue, "--dir", str(results), "--split", "MEAP1234_ph_0004.TIF",
                 "--reason", "this one can be renamed"]) == 0  # fmt: skip
    found = _issues(results)
    assert found[issue]["files"] == ["Copy of meap1234_ph_0001.tif"]
    assert found[f"{issue}.2"]["resolution"] == "fix"  # every file of it has a safe fix
    with pytest.raises(ValueError, match="has no safe fix"):
        resolve.decide(results, issue, as_="fix", reason="try")
    assert main(["decide", f"{issue}.2", "--dir", str(results), "--recommended"]) == 0
    assert _rows(results, f"{issue}.2")[0]["status"] == "approved"  # open until it's made
    approved = [f for f in csvio.read(results / "fixes.csv") if f["approve"] == "yes"]
    assert [f["path"] for f in approved] == ["MEAP1234_ph_0004.TIF"]
    log = submission.decisions(results)
    assert [d["action"] for d in log] == ["split", "recommended"]
    assert log[0]["detail"] == f"{issue}.2" and log[0]["reason"] == "this one can be renamed"


def test_changing_a_resolution_and_accepting_need_reasons(results):
    with pytest.raises(ValueError, match="needs --reason"):
        resolve.decide(results, "image-icc-profile", as_="decision")
    with pytest.raises(ValueError, match="needs --reason"):
        resolve.decide(results, "image-dpi", accept=True)
    with pytest.raises(ValueError, match="request to the producer"):
        resolve.decide(results, "image-dpi", recommended=True)
    with pytest.raises(ValueError, match="no issue"):
        resolve.decide(results, "nothing", accept=True, reason="x")
    with pytest.raises(ValueError, match="one thing at a time"):
        resolve.decide(results, "image-dpi", accept=True, recommended=True, reason="x")
    resolve.decide(results, "image-icc-profile", as_="decision", by="pat",
                   reason="we embed sRGB here")  # fmt: skip
    resolve.decide(results, "image-dpi", accept=True, by="pat", reason="the only copy left")
    resolve.run(results, SPEC, log=lambda *_: None)
    icc = _rows(results, "image-icc-profile")
    assert {x["resolution"] for x in icc} == {"decision"}
    assert icc[0]["decided_by"] == "pat" and icc[0]["reason"] == "we embed sRGB here"
    dpi = _rows(results, "image-dpi")[0]
    assert dpi["status"] == "accepted" and dpi["reason"] == "the only copy left"
    assert not _issues(results)["image-dpi"]["open"]


def test_deciding_one_file_of_an_issue(results):
    two = _issues(results)["image-icc-profile"]["files"]
    assert len(two) == 2
    resolve.decide(results, "image-icc-profile", accept=True, files=[two[0]], reason="fine")
    resolve.run(results, SPEC, log=lambda *_: None)
    assert _issues(results)["image-icc-profile"]["open"] == [two[1]]  # files close on their own
    with pytest.raises(ValueError, match="part of"):
        resolve.decide(results, "image-icc-profile", accept=True, files=["x.tif"], reason="y")


def test_the_request_to_the_producer(results, capsys):
    assert main(["request", str(results), "--remind-on", "2027-01-15"]) == 0
    text = (results / "request.md").read_text()
    assert text.startswith("# Requests to the content producer: UCLA MEAP")
    assert "To: meap@example.org" in text
    assert "Please scan these again at 400 to 600 dpi" in text
    assert "- Old Scans/meap1234_ph_0002.tif (found: " in text
    assert "Reference: image-dpi" in text
    assert submission.read(results)["remind_on"] == "2027-01-15"
    assert not submission.decisions(results)  # drafted, not sent
    assert main(["request", str(results), "--sent"]) == 0
    sent = {d["issue"] for d in submission.decisions(results) if d["action"] == "request sent"}
    assert "image-dpi" in sent
    assert _rows(results, "image-dpi")[0]["status"] == "requested"
    rec = submission.read(results)
    assert rec["status"] == "waiting on producer" and rec["requested_on"]
    assert main(["request", str(results), "--remind-on", "soon"]) == 2
    assert "isn't a date" in capsys.readouterr().err


def test_objects_with_open_issues_are_held_and_the_rest_packaged(results, delivery, sheet,
                                                                tmp_path, capsys):  # fmt: skip
    out = tmp_path / "packages"
    inv = results / "inventory.csv"
    main(["package", str(delivery), "--metadata", str(sheet), "--map", str(MAP),
          "--inventory", str(inv), "-o", str(out)])  # fmt: skip
    report = {r["object_id"]: r for r in csvio.read(out / "packages.csv")}
    assert report["meap1234_bk_002"]["problem"].startswith("on hold: open issue")
    assert report["meap1234_bk_003"]["problem"].startswith("on hold: open issue")
    # meap1234_ph_0001.tif has a copy: the object waits for the duplicate to be decided.
    assert report["meap1234_ph_0001"]["problem"] == "on hold: open issue duplicate-1"
    assert report["meap1234_tasc_001_a"]["package"]  # nothing open: packaged
    resolve.decide(results, "duplicate-1", recommended=True)
    main(["package", str(delivery), "--metadata", str(sheet), "--map", str(MAP),
          "--inventory", str(inv), "-o", str(out)])  # fmt: skip
    report = {r["object_id"]: r for r in csvio.read(out / "packages.csv")}
    assert report["meap1234_ph_0001"]["package"]
    # An expert can package what's on hold, with a reason, which is recorded.
    main(["package", str(delivery), "--metadata", str(sheet), "--map", str(MAP),
          "--inventory", str(inv), "-o", str(out), "--override", "for the exhibition"])  # fmt: skip
    report = {r["object_id"]: r for r in csvio.read(out / "packages.csv")}
    assert report["meap1234_bk_002"]["package"]
    overrides = [d for d in submission.decisions(results) if d["action"] == "override"]
    assert {d["detail"] for d in overrides} >= {"packaged meap1234_bk_002"}
    assert all(d["reason"] == "for the exhibition" for d in overrides)


def test_without_outstanding_csv_nothing_is_held(delivery, sheet, tmp_path, needs_ffmpeg):
    out = tmp_path / "packages"
    r = tmp_path / "results"
    r.mkdir()
    main(["inventory", str(delivery), "-o", str(r / "inventory.csv")])
    main(["package", str(delivery), "--metadata", str(sheet), "--map", str(MAP),
          "--inventory", str(r / "inventory.csv"), "-o", str(out)])  # fmt: skip
    report = {x["object_id"]: x for x in csvio.read(out / "packages.csv")}
    assert report["meap1234_bk_002"]["package"]


def test_the_producers_list(tmp_path, capsys):
    producers.add("ucla-meap", "UCLA MEAP", ["Modern Endangered Archives"], "m@example.org")
    with pytest.raises(ValueError, match="never reused"):
        producers.add("ucla-meap", "Someone else")
    with pytest.raises(ValueError, match="already a name of ucla-meap"):
        producers.add("other", "modern endangered archives")
    with pytest.raises(ValueError, match="lowercase"):
        producers.add("Bad ID", "Bad")
    e = producers.edit("ucla-meap", name="Modern Endangered Archives Program")
    assert "UCLA MEAP" in e["other_names"]  # the old name still finds it
    assert producers.find_by_name("ucla meap") == "ucla-meap"
    producers.retire("ucla-meap", reason="program ended")
    with pytest.raises(ValueError, match="retired"):
        producers.get("ucla-meap")
    with pytest.raises(ValueError, match="never reused"):
        producers.add("ucla-meap", "A new program")
    assert main(["producer", "list"]) == 0
    assert "(retired)" in capsys.readouterr().out
    assert producers.path() == tmp_path / "producers.yaml"


def test_check_refuses_an_unknown_producer(tmp_path, capsys):
    inv = tmp_path / "inventory.csv"
    inv.write_text("path,kind\n")
    assert main(["check", str(inv), "--spec", str(SPEC), "--producer", "nobody",
                 "-o", str(tmp_path / "issues.csv")]) == 2  # fmt: skip
    assert "isn't in the producers list" in capsys.readouterr().err
    assert main(["submission", str(tmp_path), "--reviewer", "pat", "--origin", "drive 7"]) == 0
    assert submission.read(tmp_path) == {"reviewer": "pat", "origin": "drive 7"}
