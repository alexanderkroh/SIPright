"""The app: its server answers only this computer and its own page, and runs the steps."""

import json
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote

import pytest

from sipright import app as appmod
from sipright.app import App


@pytest.fixture
def app():
    a = App(0)
    threading.Thread(target=a.serve, daemon=True).start()
    yield a
    a.close()


def call(a, path, body=None, token="", host=None):
    headers = {"X-Token": a.token if token == "" else token or ""}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if host:
        headers["Host"] = host
    req = urllib.request.Request(
        f"http://127.0.0.1:{a.port}{path}",
        data=None if body is None else json.dumps(body).encode(),
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return r.status, json.loads(raw) if path.startswith("/api") else raw.decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def wait(a, job):
    for _ in range(600):
        if job["status"] != "running":
            return job
        time.sleep(0.1)
        job = call(a, f"/api/jobs/{job['id']}")[1]
    raise AssertionError("the job didn't finish")


def test_only_this_computer_and_its_own_page_get_in(app):
    assert call(app, "/")[0] == 403  # the page needs the address the app printed
    status, page = call(app, f"/?t={app.token}")
    assert status == 200 and app.token in page and "New Submission" in page
    assert call(app, "/api/defaults", token=None)[0] == 403
    assert call(app, "/api/defaults", token="guess")[0] == 403
    # A page elsewhere pointing a hostname at this computer gets nothing either
    assert call(app, "/api/defaults", host=f"evil.example:{app.port}")[0] == 403
    assert call(app, "/api/run/check", body={})[0] in (202, 400)  # JSON with the token: fine
    req = urllib.request.Request(
        f"http://127.0.0.1:{app.port}/api/run/check", data=b"folder=x",
        headers={"X-Token": app.token, "Content-Type": "application/x-www-form-urlencoded"},
    )  # fmt: skip
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 415  # a plain form post isn't accepted
    assert app.server.server_address[0] == "127.0.0.1"


def test_defaults_and_browsing(app, tmp_path):
    status, d = call(app, "/api/defaults")
    assert status == 200 and d["spec"].endswith("spec.yaml") and d["map"]
    assert d["profile"].endswith("meap") and any(p["builtin"] for p in d["profiles"])
    (tmp_path / "batch").mkdir()
    (tmp_path / "sheet.xlsx").write_bytes(b"")
    (tmp_path / "notes.txt").write_text("")
    (tmp_path / ".hidden").mkdir()
    _, listing = call(app, f"/api/browse?want=sheet&path={tmp_path}")
    assert listing["dirs"] == ["batch"] and listing["files"] == ["sheet.xlsx"]
    _, listing = call(app, f"/api/browse?path={tmp_path / 'not' / 'made' / 'yet'}")
    assert listing["path"] == str(tmp_path.resolve())  # starts from what exists
    assert listing["parent"] == str(tmp_path.resolve().parent)


def test_check_then_package_through_the_page(app, delivery, tmp_path, needs_ffmpeg):
    from conftest import make_sheet

    sheet = make_sheet(tmp_path / "metadata.xlsx")
    d = call(app, "/api/defaults")[1]
    out = tmp_path / "results"
    status, job = call(app, "/api/run/check", {
        "folder": str(delivery), "out": str(out), "spec": d["spec"], "sheet": str(sheet),
        "map_path": d["map"], "unexpected": "ignored",
    })  # fmt: skip
    assert status == 202
    job = wait(app, job)
    assert job["status"] == "done", job["error"]
    r = job["result"]
    assert r["files"] == 23 and r["severities"]["error"] > 0
    assert {"image", "audio", "video"} <= set(r["kinds"])
    assert r["orphan_counts"]["file count"] == 1 and r["duplicate_groups"] == 1
    assert any(i["rule"] == "images_in_file" for i in r["issues"])
    assert r["details"]["meap1234_ph_0005.tif"]["images_in_file"] == "2"
    for name in ("inventory.csv", "issues.csv", "duplicates.csv", "orphans.csv"):
        assert (out / name).is_file(), name  # the same CSVs the command line writes

    # A second check reuses the first inventory's checksums
    job = wait(app, call(app, "/api/run/check", {"folder": str(delivery), "out": str(out),
                                                  "spec": d["spec"]})[1])  # fmt: skip
    assert job["status"] == "done" and any("hashes reused" in x for x in job["log"])
    assert not job["result"]["matched"]
    job = wait(app, call(app, "/api/run/check", {"folder": str(delivery), "out": str(out),
                                                  "spec": d["spec"], "sheet": str(sheet),
                                                  "map_path": d["map"]})[1])  # fmt: skip

    job = wait(app, call(app, "/api/run/package", {
        "folder": str(delivery), "out": str(out), "sheet": str(sheet), "map_path": d["map"],
        "form": "manifests", "base_url": "https://files.example.org/b/",
    })[1])  # fmt: skip
    assert job["status"] == "done", job["error"]
    p = job["result"]
    # Objects with open issues are held: a duplicate's original, and two books' folders (the
    # book with a missing page, and the photo with no file, can't be packaged anyway)
    assert p["made"] == 2 and p["held"] == 3 and p["problems"] == 5
    objects = {x["object_id"]: x for x in p["guided"]["objects"]}
    assert {k for k, x in objects.items() if x["status"] == "ready"} == {
        "meap1234_tasc_001_a", "meap1234_reel_001"}  # fmt: skip
    (dup,) = objects["meap1234_ph_0001"]["issues"]
    assert dup.startswith("duplicate-")  # named by its contents
    # An override, with its reason, packages them anyway, and is recorded
    job = wait(app, call(app, "/api/run/package", {
        "folder": str(delivery), "out": str(out), "sheet": str(sheet), "map_path": d["map"],
        "form": "manifests", "base_url": "https://files.example.org/b/",
        "override": "wanted for the exhibition",
    })[1])  # fmt: skip
    p = job["result"]
    assert p["made"] == 5 and p["problems"] == 2
    assert any(x["action"] == "override" for x in p["guided"]["decisions"])
    assert (out / "manifests" / "meap1234_ph_0001.checkm").is_file()


def test_a_profile_is_pinned_and_switched_through_the_page(app, delivery, tmp_path):
    from sipright import profiles

    mine = profiles.duplicate(profiles.find("meap"), "Ours")
    out = tmp_path / "results"
    base = {"folder": str(delivery), "out": str(out), "spec": "", "sheet": "", "map_path": ""}
    r = wait(app, call(app, "/api/run/check", {**base, "profile": str(mine.path)})[1])["result"]
    deep = sum(i["rule"] == "folder depth" for i in r["issues"])
    assert deep and r["profile"]["name"] == "Ours" and r["profile"]["state"] == "same"
    assert r["baseline"]["meta"]["profile"]["checksum"] == mine.checksum
    assert r["rules"]["spec"] == str(out / "profile" / "spec.yaml")

    # The profile is relaxed, or another chosen: the batch keeps its rules, and says so
    spec = mine.spec.read_text().replace("max_depth: 1", "max_depth: 2")
    mine.spec.write_text(spec)
    meap = str(profiles.find("meap").path)
    r = wait(app, call(app, "/api/run/check", {**base, "profile": meap})[1])["result"]
    assert sum(i["rule"] == "folder depth" for i in r["issues"]) == deep
    assert r["profile"]["state"] == "changed" and r["chosen"]["id"] == "meap"

    # Switching takes a reason, and is recorded
    job = wait(app, call(app, "/api/run/profile", {**base, "profile": str(mine.path),
                                                   "reason": ""})[1])  # fmt: skip
    assert job["status"] == "failed" and "Say why" in job["error"]
    job = wait(app, call(app, "/api/run/profile", {**base, "profile": str(mine.path),
                                                   "reason": "depth relaxed"})[1])  # fmt: skip
    r = job["result"]
    assert job["status"] == "done" and r["profile"]["state"] == "same"
    assert not any(i["rule"] == "folder depth" for i in r["issues"])
    assert r["history"][-1]["type"] == "policy assignment"
    assert "depth relaxed" in r["history"][-1]["detail"]
    listed = [p["name"] for p in call(app, "/api/profiles")[1]["profiles"]]
    assert listed[-1] == "Ours" and profiles.find("meap").name in listed


def test_problems_are_explained(app, tmp_path):
    job = wait(app, call(app, "/api/run/check", {"folder": str(tmp_path / "nowhere"),
                                                  "out": str(tmp_path / "o"),
                                                  "spec": "spec.yaml"})[1])  # fmt: skip
    assert job["status"] == "failed" and job["error"].startswith("There's no folder at")
    assert call(app, "/api/jobs/nope")[0] == 404
    assert call(app, "/api/run/delete-everything", {})[0] == 404
    status, listing = call(app, f"/api/browse?path={tmp_path}/nowhere/at/all")
    assert status == 200 and listing["path"] == str(tmp_path.resolve())  # walks back


def test_one_run_at_a_time(app, tmp_path, monkeypatch):
    gate = threading.Event()

    def slow(job, **kw):
        gate.wait(5)
        return {}

    monkeypatch.setitem(appmod.TASKS, "check", slow)
    first = call(app, "/api/run/check", {})
    assert first[0] == 202
    assert call(app, "/api/run/check", {})[0] == 409
    gate.set()
    assert wait(app, first[1])["status"] == "done"


def test_the_built_in_profiles_are_found_installed_or_not(tmp_path, monkeypatch):
    from sipright import profiles

    assert (profiles.builtin_dir() / "meap" / "spec.yaml").is_file()
    monkeypatch.setattr(profiles, "HERE", tmp_path / "pkg")
    assert profiles.builtin_dir() is None
    (tmp_path / "pkg/examples/profiles/meap").mkdir(parents=True)
    assert profiles.builtin_dir() == tmp_path / "pkg/examples/profiles"


def test_fixes_through_the_page(app, delivery, tmp_path, needs_ffmpeg):
    from conftest import make_sheet

    sheet = make_sheet(tmp_path / "metadata.csv")
    d = call(app, "/api/defaults")[1]
    out = tmp_path / "results"
    base = {"folder": str(delivery), "out": str(out), "spec": d["spec"], "sheet": str(sheet),
            "map_path": d["map"]}  # fmt: skip
    # Fixes are worked out from a check's inventory
    job = wait(app, call(app, "/api/run/fixes", base)[1])
    assert job["status"] == "failed" and "Check the batch first" in job["error"]
    first = wait(app, call(app, "/api/run/check", base)[1])["result"]
    # The first check sets the baseline, and records it
    assert [e["type"] for e in first["history"]] == ["message digest calculation"]
    assert first["baseline"]["meta"]["note"] == "set automatically at the first check"
    assert first["baseline"]["total"] == 0
    job = wait(app, call(app, "/api/run/fixes", base)[1])
    assert job["status"] == "done", job["error"]
    ready = [f for f in job["result"]["fixes"] if f["status"] == "ready"]
    assert len(ready) == 7 and job["result"]["tools"]["ffmpeg"]
    assert wait(app, call(app, "/api/run/apply", {**base, "ids": []})[1])["status"] == "failed"
    job = wait(app, call(app, "/api/run/apply", {**base, "ids": [f["id"] for f in ready]})[1])
    assert job["status"] == "done", job["error"]
    assert job["result"]["applied"]["done"] == 7
    again = job["result"]["check"]  # checked again after fixing
    assert again["severities"]["error"] < first["severities"]["error"]
    assert again["duplicate_groups"] == 0 and len(again["history"]) == 9
    # Every change since the baseline is accounted for: the app made and checked them all
    assert again["baseline"]["total"] > 0
    assert again["baseline"]["counts"]["unrecorded"] == 0
    assert again["baseline"]["counts"]["verified"] == again["baseline"]["total"]
    assert (delivery / "_removed/.DS_Store").is_file()


def test_baseline_record_and_replace_through_the_page(app, delivery, tmp_path):
    import os

    from conftest import _tif, make_sheet

    sheet = make_sheet(tmp_path / "metadata.csv")
    d = call(app, "/api/defaults")[1]
    out = tmp_path / "results"
    base = {"folder": str(delivery), "out": str(out), "spec": d["spec"], "sheet": str(sheet),
            "map_path": d["map"]}  # fmt: skip
    wait(app, call(app, "/api/run/check", base)[1])
    os.rename(delivery / "meap1234_ph_0001.tif", delivery / "meap1234_ph_0001a.tif")
    r = wait(app, call(app, "/api/run/check", base)[1])["result"]
    (change,) = r["baseline"]["changes"]
    assert change["kind"] == "renamed" and change["status"] == "unrecorded"
    job = wait(app, call(app, "/api/run/record", {**base, "changes": [
        {"id": change["id"], "type": "filename change", "description": "Fixed a typo",
         "program": "Finder"}]})[1])  # fmt: skip
    assert job["status"] == "done", job["error"]
    assert job["result"]["baseline"]["counts"]["reported"] == 1
    # Replace a scan with a rescan from elsewhere
    rescan = tmp_path / "rescans/meap1234_ph_0002.tif"
    _tif(rescan, dpi=600)
    job = wait(app, call(app, "/api/run/replace", {**base, "path": "Old Scans/meap1234_ph_0002.tif",
               "new_file": str(rescan), "description": "Rescanned at 600 dpi",
               "program": "Epson 12000XL"})[1])  # fmt: skip
    assert job["status"] == "done", job["error"]
    changes = job["result"]["check"]["baseline"]["changes"]
    assert {c["status"] for c in changes} == {"reported"} and len(changes) == 2
    assert not any(i["path"] == "Old Scans/meap1234_ph_0002.tif" and i["rule"] == "dpi"
                   for i in job["result"]["check"]["issues"])  # the rescan passes  # fmt: skip
    # A full verification is recorded; a new baseline needs a reason
    full = wait(app, call(app, "/api/run/check", {**base, "full": True})[1])["result"]
    assert full["full"] and full["history"][-1]["type"] == "fixity check"
    assert (
        wait(app, call(app, "/api/run/baseline", {**base, "reason": ""})[1])["status"] == "failed"
    )
    job = wait(app, call(app, "/api/run/baseline", {**base, "reason": "rescans accepted"})[1])
    assert job["status"] == "done" and job["result"]["baseline"]["total"] == 0
    assert job["result"]["baseline"]["meta"]["reason"] == "rescans accepted"


def test_showing_your_profiles_folder(app, monkeypatch, own_profiles):
    shown = []
    monkeypatch.setattr(appmod, "reveal", shown.append)
    status, d = call(app, "/api/profiles/reveal", {})
    assert status == 200 and d["path"] == str(own_profiles) and own_profiles.is_dir()
    assert shown == [str(own_profiles)]  # made if it wasn't there, then opened
    assert call(app, "/api/defaults")[1]["profiles_dir"] == str(own_profiles)


def test_a_submission_through_the_guided_view(app, delivery, tmp_path, monkeypatch, needs_ffmpeg):
    from conftest import make_sheet

    monkeypatch.setattr(appmod, "home_dir", lambda: tmp_path / "sipright")
    sheet = make_sheet(tmp_path / "metadata.xlsx")
    assert call(app, "/api/producers")[1]["producers"] == []
    status, p = call(app, "/api/producers", {"id": "coast", "name": "Coast Archive",
                                             "contact": "Mireille D. <m@example.org>"})  # fmt: skip
    assert status == 200 and p["id"] == "coast"
    assert call(app, "/api/producers", {"id": "coast", "name": "Again"})[0] == 400  # never reused
    out = tmp_path / "sipright" / "Batch 07"
    body = {"folder": str(delivery), "out": str(out), "profile": "meap", "sheet": str(sheet),
            "producer": "coast", "reviewer": "Alex", "origin": "drive 7"}  # fmt: skip
    job = wait(app, call(app, "/api/run/check", {**body, "producer": "nobody"})[1])
    assert job["status"] == "failed" and "isn't in the producers list" in job["error"]
    job = wait(app, call(app, "/api/run/check", body)[1])
    assert job["status"] == "done", job["error"]
    v = job["result"]["guided"]
    assert v["producer"]["name"] == "Coast Archive" and v["reviewer"] == "Alex"
    assert v["record"]["origin"] == "drive 7" and v["standard"].startswith("MEAP")
    res = {i["issue"]: i for i in v["issues"]}
    (dup,) = [i for i in res if i.startswith("duplicate-")]
    assert res["image-dpi"]["resolution"] == "producer" and res[dup]["open"]
    assert v["fix_ids"]  # the safe fixes, ready to apply
    assert {o["object_id"]: o["status"] for o in v["objects"]}["meap1234_tasc_001_a"] == "ready"

    subs = call(app, "/api/submissions")[1]["submissions"]
    assert [(s["name"], s["producer"], s["status"]) for s in subs] == [
        ("Batch 07", "Coast Archive", "issues open")]  # fmt: skip
    assert call(app, f"/api/guided?out={quote(str(out))}")[1]["out"] == str(out)

    status, v = call(app, "/api/decide", {"out": str(out), "issue": dup,
                                          "action": "recommended"})  # fmt: skip
    assert status == 200
    assert not {i["issue"]: i for i in v["issues"]}[dup]["open"]
    assert v["decisions"][-1]["by"] == "Alex"
    status, err = call(app, "/api/decide", {"out": str(out), "issue": "image-dpi",
                                            "action": "accept"})  # fmt: skip
    assert status == 400 and "needs --reason" in err

    v = call(app, "/api/request", {"out": str(out), "action": "draft"})[1]
    assert v["request"].startswith("Dear Mireille D.,") and "\nAlex\n" in v["request"]
    edited = v["request"].replace("With thanks,", "Many thanks,")
    v = call(app, "/api/request", {"out": str(out), "action": "sent", "text": edited})[1]
    assert "Many thanks," in (out / "request.md").read_text()
    assert v["record"]["status"] == "waiting on producer"
    assert any(i["requested"] for i in v["issues"])
    v = call(app, "/api/request", {"out": str(out), "action": "remind", "remind_on": "2027-01-15"})[
        1
    ]
    assert v["record"]["remind_on"] == "2027-01-15"
    assert (
        call(app, "/api/request", {"out": str(out), "action": "remind", "remind_on": "soon"})[0]
        == 400
    )

    job = wait(app, call(app, "/api/run/apply", {"folder": str(delivery), "out": str(out),
                                                 "spec": "", "ids": v["fix_ids"],
                                                 "sheet": str(sheet)})[1])  # fmt: skip
    assert job["status"] == "done", job["error"]
    after = job["result"]["check"]["guided"]
    assert not any(i["resolution"] == "fix" and i["open"] for i in after["issues"])
    assert all(e["approved_by"] == "Alex" for e in after["history"] if e["type"] != "fixity check")


def test_packaged_objects_are_recorded_and_results_kept_apart(
    app, delivery, tmp_path, monkeypatch, needs_ffmpeg
):
    from conftest import make_sheet

    monkeypatch.setattr(appmod, "home_dir", lambda: tmp_path / "sipright")
    sheet = make_sheet(tmp_path / "metadata.xlsx")
    out = tmp_path / "sipright" / "Batch 07"
    body = {"folder": str(delivery), "out": str(out), "profile": "meap", "sheet": str(sheet)}
    assert wait(app, call(app, "/api/run/check", body)[1])["status"] == "done"
    job = wait(app, call(app, "/api/run/package", {**body, "map_path": ""})[1])
    assert job["status"] == "done", job["error"]
    v = job["result"]["guided"]
    packaged = {o["object_id"]: o["packaged"] for o in v["objects"] if o["packaged"]}
    assert set(packaged) == {"meap1234_tasc_001_a", "meap1234_reel_001"}
    assert packaged["meap1234_reel_001"]["package"] == "meap1234_reel_001.zip"
    assert call(app, "/api/submissions")[1]["submissions"][0]["packaged"] == 2
    # Another submission can't be checked into this one's results folder
    other = tmp_path / "Batch 08"
    other.mkdir()
    job = wait(app, call(app, "/api/run/check", {**body, "folder": str(other)})[1])
    assert job["status"] == "failed" and "already holds the results for" in job["error"]


def test_a_failed_repackaging_isnt_left_marked_packaged(app, delivery, tmp_path, monkeypatch,
                                                        needs_ffmpeg):  # fmt: skip
    """Review of #17, finding 4: both objects are packaged; one file is then replaced (the
    same size, its date put back) and packaging run again against the old inventory. The
    failed object's current status says so, and its earlier packaging is kept as history."""
    import os

    from conftest import make_sheet

    from sipright import submission

    monkeypatch.setattr(appmod, "home_dir", lambda: tmp_path / "sipright")
    sheet = make_sheet(tmp_path / "metadata.xlsx")
    out = tmp_path / "sipright" / "Batch 07"
    body = {"folder": str(delivery), "out": str(out), "profile": "meap", "sheet": str(sheet),
            "map_path": ""}  # fmt: skip
    assert wait(app, call(app, "/api/run/check", body)[1])["status"] == "done"
    job = wait(app, call(app, "/api/run/package", body)[1])
    first = submission.read(out)["packaged"]["meap1234_tasc_001_a"]
    wav = delivery / "audio" / "meap1234_tasc_001_a.wav"
    st, data = wav.stat(), bytearray(wav.read_bytes())
    data[-1] ^= 0xFF
    wav.write_bytes(bytes(data))
    os.utime(wav, ns=(st.st_atime_ns, st.st_mtime_ns))

    job = wait(app, call(app, "/api/run/package", body)[1])  # no check: the old inventory
    assert job["status"] == "done", job["error"]
    rec = submission.read(out)
    assert set(rec["packaged"]) == {"meap1234_reel_001"}
    failed = rec["package_failed"]["meap1234_tasc_001_a"]
    assert "meap1234_tasc_001_a.wav" in failed["problem"]
    assert failed["earlier"] == first  # the earlier packaging, kept as history
    view = {o["object_id"]: o for o in job["result"]["guided"]["objects"]}
    assert view["meap1234_tasc_001_a"]["packaged"] is None
    assert view["meap1234_tasc_001_a"]["package_failed"]["problem"] == failed["problem"]
    assert view["meap1234_reel_001"]["packaged"]
    assert call(app, "/api/submissions")[1]["submissions"][0]["packaged"] == 1

    assert "reading every file again" in failed["problem"]  # a quick check wouldn't do
    # Checked again, every file read: the file as it is now is on record, and packaging it
    # clears the failure
    assert wait(app, call(app, "/api/run/check", {**body, "full": True})[1])["status"] == "done"
    assert wait(app, call(app, "/api/run/package", body)[1])["status"] == "done"
    rec = submission.read(out)
    assert set(rec["packaged"]) == {"meap1234_reel_001", "meap1234_tasc_001_a"}
    assert not rec.get("package_failed")
