"""Outstanding issues, their resolutions, decisions, producers, requests and the hold."""

import hashlib
import json
from pathlib import Path, PurePosixPath

import pytest
import yaml

from sipright import check, csvio, dupes, inventory, match, producers, resolve, submission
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
    (dup,) = [i for i in found if i.startswith("duplicate-")]  # named by its contents
    assert found[dup]["resolution"] == "decision"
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
    assert text.startswith("Dear UCLA MEAP,")  # the contact is an address alone: the name
    assert "Please scan these again at 400 to 600 dpi" in text
    assert "   Old Scans/meap1234_ph_0002.tif (received: " in text
    assert "Our references: " in text and "image-dpi" in text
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
    (dup,) = {
        r["issue"] for r in csvio.read(results / "outstanding.csv") if r["rule"] == "duplicate"
    }
    assert report["meap1234_ph_0001"]["problem"] == f"on hold: open issue {dup}"
    assert report["meap1234_tasc_001_a"]["package"]  # nothing open: packaged
    resolve.decide(results, dup, recommended=True)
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


# ---- #16: a decision covers the findings actually reviewed ---------------------------------

DPI_RULE = {"field": "dpi", "min": 400, "expected": "at least 400 ppi", "severity": "error",
            "resolution": "decision"}  # fmt: skip
MAP_YAML = "files: File Name\ncount: Count\nobject_id: File Name\n"


class Batch:
    """A small submission, checked by the real steps: files on disk with a hand-written
    inventory (their true checksums), a profile, and optionally a metadata sheet."""

    def __init__(self, tmp_path):
        self.root = tmp_path / "batch"
        self.root.mkdir(parents=True)
        self.r = tmp_path / "results"
        self.r.mkdir(parents=True)
        self.rows: dict[str, dict] = {}
        self.rules = [dict(DPI_RULE)]
        self.extra: dict = {}
        self.sheet: list[dict] | None = None
        self.columns = ["File Name", "Count"]
        self.map = MAP_YAML

    def file(self, path, content=None, dpi=300):
        data = (content if content is not None else f"scan of {path}").encode()
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        self.rows[path] = {"path": path, "size": str(len(data)), "kind": "image",
                           "extension": PurePosixPath(path).suffix[1:], "dpi": str(dpi),
                           "sha256": hashlib.sha256(data).hexdigest()}  # fmt: skip
        return self

    def check(self):
        inv = self.r / "inventory.csv"
        csvio.write(inv, list(self.rows.values()), inventory.FIELDS)
        spec = self.r / "spec.yaml"
        spec.write_text(yaml.safe_dump({**self.extra, "kinds": {"image": {
            "match": {"kind": "image"}, "require": self.rules}}}))  # fmt: skip
        check.run(inv, spec, self.r / "issues.csv", log=lambda *_: None)
        dupes.run(inv, self.r / "duplicates.csv", log=lambda *_: None)
        if self.sheet is not None:
            sheet, mp = self.r / "sheet.csv", self.r / "map.yaml"
            csvio.write(sheet, self.sheet, self.columns)
            mp.write_text(self.map)
            match.run(inv, sheet, map_path=mp, out=self.r / "orphans.csv", log=lambda *_: None)
        resolve.run(self.r, spec, log=lambda *_: None)
        return self

    def inventory_only(self):
        """The inventory taken again, and outstanding run, without checking again."""
        csvio.write(self.r / "inventory.csv", list(self.rows.values()), inventory.FIELDS)
        resolve.run(self.r, log=lambda *_: None)
        return self

    def rows_of(self, issue=None):
        rows = csvio.read(self.r / "outstanding.csv")
        return [x for x in rows if issue is None or x["issue"] == issue]

    def open(self, rule="dpi"):
        return {x["file"] for x in self.rows_of() if x["rule"] == rule
                and x["status"] in resolve.OPEN}  # fmt: skip

    def decide(self, issue, **kw):
        kw.setdefault("reason", "the only surviving copy")
        return resolve.decide(self.r, issue, by="curator", **kw)


def test_a_whole_issue_accepted_covers_only_the_files_reviewed(tmp_path):
    """The failure scenario: a whole issue accepted; another failing file arrives; then the
    original is replaced at the same path. Each needs fresh review."""
    b = Batch(tmp_path).file("p1.tif").check()
    assert b.open() == {"p1.tif"}
    b.decide("image-dpi", accept=True)
    assert b.check().open() == set()  # an unchanged recheck stays closed
    b.file("p2.tif").check()
    assert b.open() == {"p2.tif"}  # a new file wasn't reviewed
    b.file("p1.tif", content="a rescan, still low resolution").check()
    assert b.open() == {"p1.tif", "p2.tif"}  # nor was the replacement
    history = submission.decisions(b.r)
    assert len(history) == 1 and history[0]["reason"] == "the only surviving copy"


def test_selected_files_stay_selected(tmp_path):
    b = Batch(tmp_path).file("p1.tif").file("p2.tif").check()
    b.decide("image-dpi", accept=True, files=["p1.tif"])
    assert b.check().open() == {"p2.tif"}
    b.file("p3.tif").check()
    assert b.open() == {"p2.tif", "p3.tif"}


def test_a_policy_change_reopens_only_what_it_changes(tmp_path):
    b = Batch(tmp_path).file("p1.tif").check()
    b.decide("image-dpi", accept=True)
    # An unrelated edit, and the rule list reordered: still closed
    b.rules = [{"field": "bit_depth", "in": [8], "severity": "warning"}, dict(DPI_RULE)]
    b.extra = {"name": "edited"}
    assert b.check().open() == set()
    # The threshold raised, the words shown the same: the curator didn't accept this one
    b.rules = [dict(DPI_RULE, min=500)]
    assert b.check().open() == {"p1.tif"}


def test_renumbered_requirements_keep_their_own_decisions(tmp_path):
    """Two requirements for the same rule are image-dpi and image-dpi-2 in the order they
    first appear. Reordered, the suffixes swap; a decision follows its requirement."""
    low = dict(DPI_RULE)
    high = {"field": "dpi", "max": 600, "expected": "at most 600 ppi", "severity": "error",
            "resolution": "decision"}  # fmt: skip
    b = Batch(tmp_path).file("a.tif", dpi=300).file("z.tif", dpi=900)
    b.rules = [low, high]
    b.check()
    by_file = {x["file"]: x["issue"] for x in b.rows_of()}
    b.decide(by_file["z.tif"], accept=True)  # the too-high one
    assert b.check().open() == {"a.tif"}
    b.rules = [high, low]
    b.rows = {"z.tif": b.rows["z.tif"], "a.tif": b.rows["a.tif"]}
    b.check()
    assert b.open() == {"a.tif"}  # z.tif's acceptance followed it, a.tif's issue didn't


def test_duplicate_groups_renumbered_keep_their_own_decisions(tmp_path):
    b = Batch(tmp_path)
    b.rules = []
    b.file("big1.tif", "B" * 100).file("big2.tif", "B" * 100)
    b.file("small1.tif", "s").file("small2.tif", "s").check()
    dup = {x["file"]: x["issue"] for x in b.rows_of() if x["rule"] == "duplicate"}
    b.decide(dup["small1.tif"], recommended=True)  # the small group, decided
    assert b.check().open("duplicate") == {"big1.tif", "big2.tif"}
    # The small group grows: now the larger, it's numbered first. Its decided copies stay
    # decided, the new copy needs review, and the other group inherits nothing.
    b.file("small3.tif", "s" * 1).file("big1.tif", "B" * 100)
    b.rows["small1.tif"]["size"] = b.rows["small2.tif"]["size"] = "1000"
    b.rows["small3.tif"]["size"] = "1000"
    b.check()
    assert b.open("duplicate") == {"big1.tif", "big2.tif", "small3.tif"}


def test_a_legacy_decision_reopens_its_findings_and_keeps_its_history(tmp_path):
    b = Batch(tmp_path).file("p1.tif").file("p2.tif").check()
    legacy = [{"when": "2026-11-01T10:00:00+00:00", "issue": "image-dpi", "action": "accept",
               "resolution": "decision", "files": "", "reason": "fine for now",
               "by": "an earlier curator", "detail": ""},
              {"when": "2026-11-02T10:00:00+00:00", "issue": "image-dpi", "action": "accept",
               "resolution": "decision", "files": "p1.tif", "reason": "just this one",
               "by": "an earlier curator", "detail": ""}]  # fmt: skip
    csvio.write(b.r / submission.DECISIONS, legacy, list(legacy[0]))
    b.check()
    assert b.open() == {"p1.tif", "p2.tif"}  # neither whole-issue nor path-only closes
    note = {x["file"]: x["note"] for x in b.rows_of("image-dpi")}
    assert "an earlier curator" in note["p1.tif"] and "2026-11-02" in note["p1.tif"]
    assert "just this one" in note["p1.tif"]
    # Reconfirmed: a new decision, bound to what's there now, supersedes the warning
    b.decide("image-dpi", accept=True, files=["p1.tif"], reason="reconfirmed")
    b.check()
    assert b.open() == {"p2.tif"}
    assert not {x["file"]: x["note"] for x in b.rows_of("image-dpi")}["p1.tif"]
    assert len(submission.decisions(b.r)) == 3  # nothing in the history is lost


def test_a_file_without_a_checksum_cant_be_closed_but_can_be_requested(tmp_path):
    b = Batch(tmp_path).file("p1.tif").file("p2.tif")
    b.rows["p2.tif"]["sha256"] = ""
    b.check()
    before = (b.r / submission.DECISIONS).exists()
    with pytest.raises(ValueError, match=r"p2\.tif"):
        b.decide("image-dpi", accept=True)  # the whole selection, not part of it
    assert (b.r / submission.DECISIONS).exists() == before  # nothing written
    b.decide("image-dpi", accept=True, files=["p1.tif"])
    assert b.check().open() == {"p2.tif"}
    # Triage and a request to the producer don't close anything: still allowed
    b.decide("image-dpi", as_="producer", files=["p2.tif"], reason="ask for a rescan")
    assert resolve.mark_sent(b.r, by="curator", log=lambda *_: None) == 1
    assert {x["file"]: x["status"] for x in b.check().rows_of()}["p2.tif"] == "requested"


def test_a_renamed_file_is_a_clue_not_a_decision(tmp_path):
    b = Batch(tmp_path).file("p1.tif").check()
    b.decide("image-dpi", accept=True)
    content = (b.root / "p1.tif").read_text()
    (b.root / "p1.tif").unlink()
    del b.rows["p1.tif"]
    b.file("renamed.tif", content).check()
    assert b.open() == {"renamed.tif"}
    note = {x["file"]: x["note"] for x in b.rows_of("image-dpi")}["renamed.tif"]
    assert "p1.tif" in note  # the reviewer is told where the same content was decided


def test_object_findings_are_bound_to_their_object_and_its_files(tmp_path):
    b = Batch(tmp_path)
    b.rules = []
    b.file("o1_001.tif", "page one").file("o1_002.tif", "page two")
    b.sheet = [{"File Name": "o1", "Count": "3"}, {"File Name": "gone", "Count": "1"}]
    b.check()
    b.decide("file-count-o1", accept=True, reason="the third page was never made")
    b.decide("no-file-gone", accept=True, reason="withdrawn")
    assert b.check().open("file count") == set() and b.open("no file") == set()
    # The sheet's rows reordered: the same objects, still decided
    b.sheet.reverse()
    assert b.check().open("file count") == set() and b.open("no file") == set()
    # A page replaced: still two, but not the two pages the curator saw
    b.file("o1_002.tif", "page two, rescanned").check()
    assert b.open("file count") == {"o1"}


def test_a_multi_name_cell_is_held_by_each_of_its_names(tmp_path):
    b = Batch(tmp_path)
    b.rules = []
    b.file("x.tif", "x").file("y.tif", "y")
    b.sheet = [{"File Name": "x.tif|y.tif", "Count": "3"}]
    b.check()
    held = resolve.hold(resolve.gather(b.r, resolve.spec_for(b.r)))
    assert "x.tif" in held["names"] and "y.tif" in held["names"]


def test_a_reopened_finding_holds_only_its_object(tmp_path):
    from sipright import package

    b = Batch(tmp_path).file("p1.tif").file("p2.tif").check()
    b.decide("image-dpi", accept=True)
    b.file("p2.tif", content="replaced").check()
    sheet, mp = b.r / "objects.csv", b.r / "objects.yaml"
    csvio.write(sheet, [{"File Name": "p1.tif"}, {"File Name": "p2.tif"}], ["File Name"])
    mp.write_text("files: File Name\nobject_id: File Name\n")
    hold = resolve.hold(resolve.gather(b.r, resolve.spec_for(b.r)))
    status = {o["object_id"]: o["status"] for o in package.objects(b.root, sheet, mp, hold)}
    assert status == {"p1": "ready", "p2": "on hold"}


def test_paths_and_large_selections_round_trip(tmp_path):
    b = Batch(tmp_path)
    odd = ["semi;colon.tif", "per%cent.tif", "equals=sign.tif", "ünïcödé café.tif"]
    many = [f"folder_{'x' * 60}/scan_{n:05d}.tif" for n in range(2500)]
    for p in odd + many:
        b.file(p)
    b.check()
    b.decide("image-dpi", accept=True)
    assert len((b.r / submission.DECISIONS).read_text()) > 131072  # over csv's default limit
    assert b.check().open() == set()


def test_malformed_evidence_never_closes_or_erases(tmp_path):
    b = Batch(tmp_path).file("p1.tif").check()
    b.decide("image-dpi", accept=True)
    rows = csvio.read(b.r / submission.DECISIONS)
    rows[0]["members"] = rows[0]["members"][: len(rows[0]["members"]) // 2]  # cut short
    csvio.write(b.r / submission.DECISIONS, rows, list(rows[0]))
    assert b.check().open() == {"p1.tif"}
    assert csvio.read(b.r / submission.DECISIONS)[0]["reason"] == "the only surviving copy"


def test_the_cli_and_the_app_bind_decisions_alike(tmp_path):
    from sipright import app as appmod

    for how in ("cli", "app"):
        b = Batch(tmp_path / how).file("p1.tif").check()
        if how == "cli":
            assert main(["decide", "image-dpi", "--dir", str(b.r), "--accept",
                         "--reason", "only copy"]) == 0  # fmt: skip
        else:
            appmod.decide({"out": str(b.r), "action": "accept", "issue": "image-dpi",
                           "reason": "only copy"})  # fmt: skip
        assert b.check().open() == set()
        b.file("p2.tif").check()
        assert b.open() == {"p2.tif"}, how


def test_a_changed_recommendation_needs_a_new_decision(tmp_path):
    b = Batch(tmp_path)
    b.rules = []
    b.file("small1.tif", "s").file("small2.tif", "s").check()
    (issue,) = {x["issue"] for x in b.rows_of()}
    b.decide(issue, recommended=True)
    assert b.check().open("duplicate") == set()
    b.file("s.tif", "s").check()  # a better copy to keep: small1 is now to be quarantined
    rec = {x["file"]: x["recommended"] for x in b.rows_of()}
    assert rec["small1.tif"] == rec["small2.tif"] == "quarantine this copy"
    assert b.open("duplicate") == {"s.tif", "small1.tif"}  # small2's stays decided


def test_duplicate_groups_are_named_by_a_prefix_no_other_group_shares():
    a, b = "ab12cd34" + "0" * 56, "ab12cd34" + "1" * 56
    names = resolve._prefixes({a, b, "f" * 64})
    assert names == {a: a[:9], b: b[:9], "f" * 64: "f" * 9}  # they differ at the 9th
    assert resolve._prefixes({a, "f" * 64}) == {a: a[:8], "f" * 64: "f" * 8}


def test_findings_checked_before_requirements_were_recorded_cant_be_closed(tmp_path):
    b = Batch(tmp_path).file("p1.tif").check()
    rows = csvio.read(b.r / "issues.csv")
    csvio.write(b.r / "issues.csv", rows, [f for f in check.FIELDS if f != "requirement"])
    with pytest.raises(ValueError, match="earlier SIPright"):
        b.decide("image-dpi", accept=True)
    assert not (b.r / submission.DECISIONS).exists()
    b.decide("image-dpi", as_="producer", reason="ask for a rescan")  # triage still works


# ---- #16, review of PR #20 ------------------------------------------------------------------


def _package(b, tmp_path, names):
    """package.run on the batch, with the hold outstanding gives: {object: problem}."""
    from sipright import package

    sheet, mp = b.r / "objects.csv", b.r / "objects.yaml"
    csvio.write(sheet, [{"File Name": n} for n in names], ["File Name"])
    mp.write_text("files: File Name\nobject_id: File Name\n")
    hold = resolve.hold(resolve.gather(b.r, resolve.spec_for(b.r)))
    out = tmp_path / "packages"
    result = package.run(b.root, sheet, mp, out, inventory=b.r / "inventory.csv",
                         log=lambda *_: None, form="manifests", hold=hold)  # fmt: skip
    report = {r["object_id"]: r["problem"] for r in csvio.read(out / "packages.csv")}
    return result, report


def test_a_stale_duplicates_report_releases_nothing(tmp_path):
    """Finding 1: both copies accepted, then both replaced with the same new bytes; the
    inventory is taken again, but duplicates.csv is the old one."""
    b = Batch(tmp_path)
    b.rules = []
    b.file("a.tif", "old").file("b.tif", "old").check()
    (issue,) = {x["issue"] for x in b.rows_of()}
    b.decide(issue, accept=True)
    assert b.check().open("duplicate") == set()
    b.file("a.tif", "new").file("b.tif", "new").inventory_only()
    assert b.open("duplicate") == {"a.tif", "b.tif"}
    assert all("check again" in x["note"] for x in b.rows_of())
    with pytest.raises(ValueError, match="older than the inventory"):
        b.decide(issue, accept=True)
    _, report = _package(b, tmp_path, ["a.tif", "b.tif"])
    assert all(p.startswith("on hold") for p in report.values()), report
    b.check()  # checked again: one group, new contents, to decide
    assert b.open("duplicate") == {"a.tif", "b.tif"} and not b.rows_of()[0]["note"]


def test_a_stale_check_or_match_report_releases_nothing(tmp_path):
    b = Batch(tmp_path).file("o1_001.tif", "page one").file("o1_002.tif", "page two")
    b.sheet = [{"File Name": "o1", "Count": "3"}]
    b.check()
    b.decide("image-dpi", accept=True)
    b.decide("file-count-o1", accept=True, reason="the third page was never made")
    assert b.check().open() == set() and b.open("file count") == set()
    b.file("o1_002.tif", "page two, rescanned").inventory_only()
    assert b.open() == {"o1_002.tif"}  # issues.csv was of the old page
    assert b.open("file count") == {"o1"}  # and orphans.csv
    assert "check again" in b.rows_of("file-count-o1")[0]["note"]


def test_an_object_finding_stays_with_its_object(tmp_path):
    """Finding 2: a count accepted for ONE doesn't follow its file to TWO."""
    b = Batch(tmp_path)
    b.rules = []
    b.file("a.tif").file("c.tif")
    b.columns = ["ID", "File Name", "Count"]
    b.map = "object_id: ID\nfiles: File Name\ncount: Count\n"
    b.sheet = [{"ID": "ONE", "File Name": "a.tif", "Count": "2"},
               {"ID": "THREE", "File Name": "c.tif", "Count": "1"}]  # fmt: skip
    b.check()
    b.decide("file-count-a-tif", accept=True, reason="the second side is blank")
    assert b.check().open("file count") == set()
    b.sheet.reverse()  # the rows reordered: still ONE's
    assert b.check().open("file count") == set()
    b.sheet = [{"ID": "TWO", "File Name": "a.tif", "Count": "2"},
               {"ID": "THREE", "File Name": "c.tif", "Count": "1"}]  # fmt: skip
    assert b.check().open("file count") == {"a.tif"}


def test_the_object_identity_is_the_one_packaging_uses(tmp_path):
    from sipright.match import identity

    row = {"ID": "", "File Name": "a.tif", "Local": "L1"}
    assert identity(row, "File Name", "File Name", None) == "a"
    assert identity(row, "File Name", "ID", "Local") == "L1"
    assert identity({**row, "ID": "X"}, "File Name", "ID", "Local") == "X"


def test_object_evidence_without_an_identity_binds_nothing(tmp_path):
    """Finding 3: evidence of {"members": []} said nothing about which object; accepting ONE
    accepted TWO."""
    b = Batch(tmp_path)
    b.rules = []
    b.file("x.tif").check()
    rows = [{"status": "file count", "name": n, "row": str(i), "detail": "the sheet says 2",
             "evidence": '{"members":[]}'} for i, n in enumerate(["ONE", "TWO"], 2)]  # fmt: skip
    csvio.write(b.r / "orphans.csv", rows, match.FIELDS)
    resolve.run(b.r, log=lambda *_: None)
    with pytest.raises(ValueError, match="can't be read"):
        b.decide("file-count-one", accept=True)
    assert not (b.r / submission.DECISIONS).exists()
    resolve.run(b.r, log=lambda *_: None)
    assert b.open("file count") == {"ONE", "TWO"}
    count = {"status": "file count", "name": "ONE"}
    for bad in ({"object": {}, "finding": "count 2", "members": []},  # no object
                {"object": {"names": "ONE"}, "finding": "", "members": []},  # no finding
                {"object": {"names": "ONE"}, "finding": "x", "members": [["a.tif", 7]]},
                {"object": {"names": 1}, "finding": "x", "members": []}):  # fmt: skip
        assert resolve._object_evidence(count, json.dumps(bad)) is None, bad
    good = {"object": {"name": "ONE"}, "finding": "not found on disk", "members": []}
    absent = {"status": "no file", "name": "ONE"}
    assert resolve._object_evidence(absent, json.dumps(good))  # an absent file: no members


def test_a_malformed_member_is_kept_as_history_and_crashes_nothing(tmp_path):
    b = Batch(tmp_path).file("p1.tif").check()
    b.decide("image-dpi", accept=True)
    rows = csvio.read(b.r / submission.DECISIONS)
    members = json.loads(rows[0]["members"])
    members[0]["sha256"] = 123  # a number where the checksum goes
    rows[0]["members"] = json.dumps(members)
    csvio.write(b.r / submission.DECISIONS, rows, list(rows[0]))
    b.check()  # no TypeError
    assert b.open() == {"p1.tif"}
    assert "can't be read" in b.rows_of("image-dpi")[0]["note"]
    assert csvio.read(b.r / submission.DECISIONS)[0]["members"] == rows[0]["members"]


def test_rerouted_files_and_new_files_are_separate_issues(tmp_path):
    """Finding 4: a reroute covers its files; a file found later keeps its own resolution,
    and each group can be decided on its own, from the CLI and the app."""
    from sipright import app as appmod

    producer_rule = dict(DPI_RULE, resolution="producer")
    for how in ("cli", "app"):
        b = Batch(tmp_path / how).file("p1.tif")
        b.rules = [producer_rule]
        b.check()
        assert main(["decide", "image-dpi", "--dir", str(b.r), "--as", "decision",
                     "--reason", "a known limitation of the source"]) == 0  # fmt: skip
        b.file("p2.tif").check()
        found = resolve.issues(resolve.gather(b.r, resolve.spec_for(b.r)))
        assert {i: (x["resolution"], x["files"]) for i, x in found.items()} == {
            "image-dpi": ("producer", ["p2.tif"]),
            "image-dpi-as-decision": ("decision", ["p1.tif"])}  # fmt: skip
        for x in found.values():  # one resolution per issue, whichever row comes first
            rows = [r for r in b.rows_of() if r["issue"] == x["issue"]]
            assert {r["resolution"] for r in rows} == {x["resolution"]}
        if how == "cli":
            assert main(["decide", "image-dpi-as-decision", "--dir", str(b.r),
                         "--recommended", "--file", "p1.tif"]) == 0  # fmt: skip
        else:
            appmod.decide({"out": str(b.r), "action": "recommended",
                           "issue": "image-dpi-as-decision", "files": ["p1.tif"]})  # fmt: skip
        status = {x["file"]: (x["issue"], x["status"]) for x in b.check().rows_of()}
        assert status == {"p1.tif": ("image-dpi-as-decision", "decided"),
                          "p2.tif": ("image-dpi", "open")}, how  # fmt: skip


def test_legacy_duplicate_decisions_are_shown_not_applied(tmp_path):
    """Finding 5: duplicate-1 names no issue now; the decision is shown for review, and the
    duplicates say why, without guessing which group it was."""
    from sipright import app as appmod

    b = Batch(tmp_path)
    b.rules = []
    b.file("a.tif", "A").file("b.tif", "A").file("c.tif", "C").file("d.tif", "C").check()
    legacy = [{"when": "2026-10-01T09:00:00+00:00", "issue": "duplicate-1", "action": "accept",
               "resolution": "decision", "files": "", "reason": "kept both on purpose",
               "by": "an earlier curator", "detail": ""}]  # fmt: skip
    csvio.write(b.r / submission.DECISIONS, legacy, list(legacy[0]))
    said: list[str] = []
    resolve.run(b.r, log=said.append)
    assert b.open("duplicate") == {"a.tif", "b.tif", "c.tif", "d.tif"}
    assert any("duplicate-1" in s and "kept both on purpose" in s for s in said)
    assert all("decided before SIPright named groups" in x["note"] for x in b.rows_of())
    notices = appmod.guided(b.r)["notices"]
    assert notices and "an earlier curator" in notices[0]
    assert len(submission.decisions(b.r)) == 1


# ---- #16, second review of PR #20 -------------------------------------------------------------


def test_evidence_must_describe_its_own_row(tmp_path):
    """Evidence copied from a.tif's row to b.tif's doesn't release b.tif."""
    b = Batch(tmp_path)
    b.rules = []
    b.file("a.tif", "A").file("b.tif", "B")
    b.sheet = [{"File Name": "other.tif", "Count": "1"}]
    b.check()
    assert b.open("no metadata") == {"a.tif", "b.tif"}
    b.decide("no-metadata", accept=True, files=["a.tif"], reason="a cover sheet")
    assert b.check().open("no metadata") == {"b.tif"}
    rows = csvio.read(b.r / "orphans.csv")
    ev = {r["path"]: r["evidence"] for r in rows if r["status"] == "no metadata"}
    for r in rows:
        if r.get("path") == "b.tif":
            r["evidence"] = ev["a.tif"]
    csvio.write(b.r / "orphans.csv", rows, match.FIELDS)
    resolve.run(b.r, log=lambda *_: None)
    assert b.open("no metadata") == {"b.tif"}
    hold = resolve.hold(resolve.gather(b.r, resolve.spec_for(b.r)))
    assert "b.tif" in hold["paths"]
    with pytest.raises(ValueError, match=r"b\.tif"):
        b.decide("no-metadata", accept=True, files=["b.tif"])


def test_object_evidence_must_name_its_own_object_and_rule(tmp_path):
    def ev(**kw):
        return json.dumps({"object": {"id": "ONE", "names": "a.tif"}, "finding": "count 2",
                           "members": [], **kw})  # fmt: skip

    row = {"status": "file count", "name": "a.tif", "path": ""}
    assert resolve._object_evidence(row, ev())
    assert resolve._object_evidence({**row, "name": "b.tif"}, ev()) is None  # another cell
    assert resolve._object_evidence(row, ev(rule="no file")) is None  # a rule of its own
    named = {"status": "no file", "name": "x.tif", "path": ""}
    good = json.dumps({"object": {"id": "", "names": "x.tif", "name": "x.tif"},
                       "finding": "not found on disk", "members": []})  # fmt: skip
    assert resolve._object_evidence(named, good)
    assert resolve._object_evidence({**named, "name": "y.tif"}, good) is None
    one = {"status": "same name twice", "name": "p.tif", "path": "a/p.tif"}
    twice = json.dumps({"object": {"id": "", "names": "p.tif", "name": "p.tif"},
                        "finding": "2 files share this name",
                        "members": [["a/p.tif", "f" * 64]]})  # fmt: skip
    assert resolve._object_evidence(one, twice)
    assert resolve._object_evidence({**one, "path": "b/p.tif"}, twice) is None


def test_a_closing_decision_must_be_bound_when_it_is_read(tmp_path):
    """A routing decision about an unbindable finding, edited into an acceptance, accepts
    nothing; the file stays held and the row stays in the history."""
    b = Batch(tmp_path).file("a.tif").check()
    rows = csvio.read(b.r / "issues.csv")
    csvio.write(b.r / "issues.csv", rows, [f for f in check.FIELDS if f != "requirement"])
    resolve.run(b.r, log=lambda *_: None)
    b.decide("image-dpi", as_="producer", reason="ask for a rescan")
    log = csvio.read(b.r / submission.DECISIONS)
    assert json.loads(log[0]["members"]) == [{"unbound": "dpi", "path": "a.tif"}]
    log[0]["action"] = "accept"
    csvio.write(b.r / submission.DECISIONS, log, list(log[0]))
    resolve.run(b.r, log=lambda *_: None)
    (row,) = b.rows_of("image-dpi")
    assert row["status"] == "open" and "can't be read" in row["note"]
    assert "a.tif" in resolve.hold(resolve.gather(b.r, resolve.spec_for(b.r)))["paths"]
    assert csvio.read(b.r / submission.DECISIONS)[0]["action"] == "accept"


def test_a_closing_decision_without_a_checksum_closes_nothing(tmp_path):
    b = Batch(tmp_path).file("a.tif").file("b.tif")
    b.rows["b.tif"]["sha256"] = ""
    b.check()
    b.decide("image-dpi", as_="producer", files=["b.tif"], reason="ask for a rescan")
    log = csvio.read(b.r / submission.DECISIONS)
    log[0]["action"] = "accept"  # a closure of an unreadable file, never allowed by decide
    csvio.write(b.r / submission.DECISIONS, log, list(log[0]))
    b.check()
    assert b.open() == {"a.tif", "b.tif"}
    assert "can't be read" in {x["file"]: x["note"] for x in b.rows_of()}["b.tif"]
    # Routing still applies as recorded
    b.decide("image-dpi", as_="producer", files=["b.tif"], reason="ask again")
    assert {x["file"]: x["resolution"] for x in b.check().rows_of()}["b.tif"] == "producer"


# ---- #16, third review of PR #20 --------------------------------------------------------------


@pytest.mark.parametrize("spelling", ["A.TIF", "folder/a.tif", "a.tif"])
def test_same_name_twice_binds_whatever_the_sheet_spelling(tmp_path, spelling):
    """The matcher finds names whatever their case and folder; the evidence check must agree
    with it, and still refuse evidence copied from another path."""
    b = Batch(tmp_path)
    b.rules = []
    b.file("one/a.tif", "first").file("two/a.tif", "second")
    b.sheet = [{"File Name": spelling, "Count": "2"}]
    b.check()
    (issue,) = {x["issue"] for x in b.rows_of() if x["rule"] == "same name twice"}
    assert b.open("same name twice") == {"one/a.tif", "two/a.tif"}
    b.decide(issue, accept=True, reason="two sides, both wanted")
    assert b.check().open("same name twice") == set()  # replayed after a fresh check
    assert b.check().open("same name twice") == set()  # and again
    members = json.loads(submission.decisions(b.r)[0]["members"])
    assert {m["object"]["name"] for m in members} == {spelling}  # the sheet's own spelling
    b.file("two/a.tif", "second, rescanned").check()
    assert b.open("same name twice") == {"two/a.tif"}
    rows = csvio.read(b.r / "orphans.csv")
    ev = {r["path"]: r["evidence"] for r in rows if r["status"] == "same name twice"}
    for r in rows:
        if r.get("path") == "two/a.tif":
            r["evidence"] = ev["one/a.tif"]  # another file's evidence
    csvio.write(b.r / "orphans.csv", rows, match.FIELDS)
    resolve.run(b.r, log=lambda *_: None)
    assert b.open("same name twice") == {"two/a.tif"}
    with pytest.raises(ValueError, match=r"two/a\.tif"):
        b.decide(issue, accept=True, files=["two/a.tif"])
