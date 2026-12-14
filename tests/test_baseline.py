"""baseline: the state a batch started from, every change since, and the history accounting
for each; and replacing a file by hand."""

import csv
import json
import os
import shutil
from pathlib import Path

import pytest

from backlog_kit import baseline, csvio, fixes, inventory
from backlog_kit.cli import main

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "profiles/meap/spec.yaml"
MAP = ROOT / "profiles/meap/map.yaml"
quiet = {"log": lambda *_: None}


def _start(delivery, tmp_path):
    inventory.run(delivery, tmp_path / "inventory.csv", **quiet)
    return baseline.establish(tmp_path / "inventory.csv", tmp_path, note="as received", **quiet)


def _now(delivery, tmp_path, full=True):
    inv = tmp_path / "inventory.csv"
    previous = None
    if not full:
        previous = tmp_path / "inventory.previous.csv"
        shutil.copy(inv, previous)
    inventory.run(delivery, inv, previous=previous, **quiet)
    return baseline.reconcile(tmp_path, inv, tmp_path / "history.csv")


def test_setting_a_baseline(delivery, tmp_path):
    meta = _start(delivery, tmp_path)
    assert meta["files"] == 23 and meta["note"] == "as received" and meta["set_by"]
    assert meta["sha256"] == fixes.sha256(tmp_path / "baseline.csv")
    assert json.loads((tmp_path / "baseline.json").read_text())["set_at"] == meta["set_at"]
    (event,) = csvio.read(tmp_path / "history.csv")
    assert event["type"] == "message digest calculation" and event["new_sha256"] == meta["sha256"]
    # A new baseline needs a reason, and keeps the old one
    with pytest.raises(ValueError, match="Say why"):
        baseline.establish(tmp_path / "inventory.csv", tmp_path, **quiet)
    baseline.establish(tmp_path / "inventory.csv", tmp_path, reason="corrected batch", **quiet)
    assert len(list((tmp_path / "baselines").glob("baseline-*.csv"))) == 1
    assert len(list((tmp_path / "baselines").glob("baseline-*.json"))) == 1
    assert "corrected batch" in csvio.read(tmp_path / "history.csv")[-1]["detail"]


def test_every_kind_of_change_is_found(delivery, tmp_path):
    from conftest import _tif

    _start(delivery, tmp_path)
    assert _now(delivery, tmp_path)["total"] == 0
    _tif(delivery / "Old Scans/meap1234_ph_0002.tif", dpi=600)  # replaced: a rescan
    os.rename(delivery / "meap1234_ph_0001.tif", delivery / "meap1234_ph_0001a.tif")
    (delivery / "photo.jpg").unlink()
    _tif(delivery / "meap1234_ph_0020.tif")
    result = _now(delivery, tmp_path)
    by = {c["kind"]: c for c in result["changes"]}
    assert set(by) == {"changed", "renamed", "removed", "added"} and result["total"] == 4
    assert by["changed"]["path"] == "Old Scans/meap1234_ph_0002.tif"
    assert "dpi 300 → 600" in by["changed"]["observed"]
    assert (by["renamed"]["path"], by["renamed"]["new_path"]) == (
        "meap1234_ph_0001.tif", "meap1234_ph_0001a.tif")  # fmt: skip
    assert by["removed"]["path"] == "photo.jpg"
    assert by["added"]["new_path"] == "meap1234_ph_0020.tif"
    assert result["counts"]["unrecorded"] == 4  # nothing in the history explains them
    assert by["changed"]["suggested"] == "modification" and by["added"]["suggested"] == "creation"


def test_the_apps_own_fixes_are_accounted_for(delivery, tmp_path, sheet, needs_ffmpeg):
    _start(delivery, tmp_path)
    found = fixes.propose(tmp_path / "inventory.csv", SPEC, tmp_path / "fixes.csv", sheet=sheet,
                          map_path=MAP, **quiet)  # fmt: skip
    fixes.apply(delivery, tmp_path / "fixes.csv", tmp_path / "history.csv", do=True,
                ids=[f["id"] for f in found if f["status"] == "ready"], **quiet)  # fmt: skip
    result = _now(delivery, tmp_path)
    kinds = {(c["kind"], c["path"] or c["new_path"]) for c in result["changes"]}
    # The rewrap shows as the .mov gone and the .mkv new; both explained by the migration
    assert ("removed", "video/meap1234_reel_002.mov") in kinds
    assert ("added", "video/meap1234_reel_002.mkv") in kinds
    assert result["counts"] == {"verified": result["total"], "reported": 0, "observed": 0,
                                "unrecorded": 0}  # fmt: skip


def test_changes_made_by_hand_are_recorded(delivery, tmp_path):
    _start(delivery, tmp_path)
    with (delivery / "meap1234_bk_001_002.tif").open("ab") as fh:
        fh.write(b"retouched")
    os.rename(delivery / "meap1234_ph_0001.tif", delivery / "meap1234_ph_0001a.tif")
    result = _now(delivery, tmp_path)
    edited = next(c for c in result["changes"] if c["kind"] == "changed")
    renamed = next(c for c in result["changes"] if c["kind"] == "renamed")
    n = baseline.record([
        {**edited, "type": "modification", "description": "Retouched a scratch",
         "program": "Adobe Photoshop 2025"},
        renamed,  # no description: still recorded, as observed
    ], tmp_path / "history.csv", who="alex")  # fmt: skip
    assert n == 2
    events = csvio.read(tmp_path / "history.csv")[-2:]
    assert events[0]["basis"] == "reported" and events[0]["type"] == "modification"
    assert events[0]["program"] == "Adobe Photoshop 2025" and events[0]["approved_by"] == "alex"
    assert events[0]["detail"].startswith("Reported: Retouched a scratch. Observed: ")
    assert events[1]["basis"] == "observed" and events[1]["outcome"] == "observed"
    assert events[1]["detail"].startswith("Observed, not described")
    again = _now(delivery, tmp_path)
    assert again["counts"] == {"verified": 0, "reported": 1, "observed": 1, "unrecorded": 0}


def test_full_verification_catches_what_a_quick_check_trusts(delivery, tmp_path):
    _start(delivery, tmp_path)
    victim = delivery / "meap1234_ph_0005.tif"
    stat = victim.stat()
    data = bytearray(victim.read_bytes())
    data[-1] ^= 0xFF  # one byte flipped: same size, and the date put back
    victim.write_bytes(bytes(data))
    os.utime(victim, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    quick = _now(delivery, tmp_path, full=False)
    assert quick["total"] == 0  # a quick check reuses the old checksum: it can't see this
    full = _now(delivery, tmp_path, full=True)
    (change,) = full["changes"]
    assert change["kind"] == "changed" and change["path"] == "meap1234_ph_0005.tif"
    baseline.verified(tmp_path, full, tmp_path / "history.csv")
    event = csvio.read(tmp_path / "history.csv")[-1]
    assert event["type"] == "fixity check" and event["outcome"] == "changes not recorded"
    assert "1 not recorded" in event["detail"]
    meta = json.loads((tmp_path / "baseline.json").read_text())
    assert meta["verified_at"] >= meta["set_at"]


def test_replacing_a_file(delivery, tmp_path, sheet):
    from conftest import _tif

    _start(delivery, tmp_path)
    rescan = tmp_path / "rescans/meap1234_ph_0002.tif"
    _tif(rescan, dpi=600)
    history = tmp_path / "history.csv"
    with pytest.raises(ValueError, match="Say what was done"):
        fixes.replace(delivery, "Old Scans/meap1234_ph_0002.tif", rescan, history, **quiet)
    with pytest.raises(ValueError, match="in the batch already"):
        fixes.replace(delivery, "Old Scans/meap1234_ph_0002.tif", rescan, history,
                      target="meap1234_ph_0001.tif", description="x", **quiet)  # fmt: skip
    old = fixes.sha256(delivery / "Old Scans/meap1234_ph_0002.tif")
    fixes.replace(delivery, "Old Scans/meap1234_ph_0002.tif", rescan, history,
                  description="Rescanned at 600 dpi", program="Epson 12000XL", **quiet)  # fmt: skip
    assert fixes.sha256(delivery / "Old Scans/meap1234_ph_0002.tif") == fixes.sha256(rescan)
    assert fixes.sha256(delivery / "_removed/Old Scans/meap1234_ph_0002.tif") == old  # kept
    assert rescan.exists()  # copied, not moved: the source is left as it was
    quarantine, capture = csvio.read(history)[-2:]
    assert quarantine["type"] == "quarantine" and quarantine["basis"] == "verified"
    assert capture["type"] == "capture" and capture["basis"] == "reported"
    assert capture["program"] == "Epson 12000XL" and capture["sha256"] == old
    result = _now(delivery, tmp_path)
    (change,) = result["changes"]
    assert change["kind"] == "changed" and change["status"] == "reported"

    # A replacement under another name corrects the sheet's copy
    photo = tmp_path / "rescans/meap1234_ph_0099.tif"
    _tif(photo)
    rows = list(csv.reader(sheet.open(encoding="utf-8")))
    rows.append(["photo.jpg", "1", "PH-J", "A photo"])
    with sheet.open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(rows)
    done = fixes.replace(delivery, "photo.jpg", photo, history, description="Rescanned as TIFF",
                         sheet=sheet, map_path=MAP, out_dir=tmp_path, **quiet)  # fmt: skip
    assert done["target"] == "meap1234_ph_0099.tif" and (delivery / "meap1234_ph_0099.tif").exists()
    assert "meap1234_ph_0099.tif" in Path(done["sheet"]).read_text()
    assert "photo.jpg" in sheet.read_text()  # the original sheet isn't touched


def test_an_older_history_gets_the_new_column(tmp_path):
    old = tmp_path / "history.csv"
    old_fields = [f for f in fixes.HISTORY_FIELDS if f != "basis"]
    csvio.write(old, [{"event": "1", "type": "quarantine", "outcome": "success"}], old_fields)
    fixes._append(old, [fixes._event("filename change", "a", "b", "", "", "x", "y", "success", "")])
    rows = csvio.read(old)
    assert list(rows[0]) == fixes.HISTORY_FIELDS and len(rows) == 2
    assert rows[0]["basis"] == "" and rows[1]["basis"] == "verified"


def test_premis_says_who_did_what():
    def roles(basis):
        e = {"event": "1", "when": "t", "type": "capture", "path": "a", "new_path": "a",
             "program": "Epson", "approved_by": "alex", "outcome": "success"}  # fmt: skip
        e["basis"] = basis
        ev = fixes.premis_event(e)
        ns = {"p": fixes.PREMIS}
        return [r.text for r in ev.findall("p:linkingAgentIdentifier/p:linkingAgentRole", ns)]

    assert roles("verified") == ["executing program", "authorizer"]
    assert roles("reported") == ["executing program", "implementer"]  # the person did it
    assert roles("observed") == ["executing program"]  # no one has said


def test_the_command_line(delivery, tmp_path, capsys):
    inv = tmp_path / "inventory.csv"
    inventory.run(delivery, inv, **quiet)
    assert main(["baseline", "set", str(inv), "--note", "as received"]) == 0
    (delivery / "photo.jpg").unlink()
    inventory.run(delivery, inv, **quiet)
    assert main(["baseline", "compare", str(inv)]) == 1  # a change not recorded
    assert "1 not recorded" in capsys.readouterr().out
    rows = csvio.read(tmp_path / "changes.csv")
    rows[0].update(type="deletion", description="Removed: it was a test shot", program="")
    csvio.write(tmp_path / "changes.csv", rows, baseline.CHANGE_FIELDS)
    assert main(["baseline", "record", str(tmp_path / "changes.csv")]) == 0
    assert main(["baseline", "compare", str(inv)]) == 0
    assert csvio.read(tmp_path / "history.csv")[-1]["basis"] == "reported"


def test_packages_carry_the_reconciliation(delivery, tmp_path, sheet):
    from backlog_kit import package

    _start(delivery, tmp_path)
    (delivery / "photo.jpg").unlink()
    inventory.run(delivery, tmp_path / "inventory.csv", **quiet)
    lines = []
    package.run(delivery, sheet, MAP, tmp_path / "packages", inventory=tmp_path / "inventory.csv",
                log=lines.append)  # fmt: skip
    (row,) = csvio.read(tmp_path / "packages/reconciliation.csv")
    assert row["kind"] == "removed" and row["status"] == "unrecorded"
    assert any("1 not recorded: describe them first" in x for x in lines)


def _kinds(result):
    return [(c["kind"], c["path"], c["new_path"]) for c in result["changes"]]


def test_a_file_renamed_over_another_is_caught(delivery, tmp_path):
    # Finder's "Replace": meap1234_ph_0001.tif renamed to a name that was taken
    _start(delivery, tmp_path)
    os.replace(delivery / "meap1234_ph_0001.tif", delivery / "meap1234_ph_0005.tif")
    result = _now(delivery, tmp_path)
    assert _kinds(result) == [
        ("overwritten", "meap1234_ph_0005.tif", "meap1234_ph_0005.tif"),  # listed first
        ("renamed", "meap1234_ph_0001.tif", "meap1234_ph_0005.tif"),
    ]
    lost, moved = result["changes"]
    assert "meap1234_ph_0001.tif was renamed onto it; its own contents are gone" in lost["observed"]
    assert "that file's original contents are gone" in moved["observed"][0]
    assert result["counts"]["unrecorded"] == 2


def test_swapped_names_are_two_renames(delivery, tmp_path):
    _start(delivery, tmp_path)
    a, b = delivery / "meap1234_ph_0001.tif", delivery / "meap1234_ph_0005.tif"
    a.rename(tmp_path / "swap")
    b.rename(a)
    (tmp_path / "swap").rename(b)
    result = _now(delivery, tmp_path)
    assert _kinds(result) == [
        ("renamed", "meap1234_ph_0001.tif", "meap1234_ph_0005.tif"),
        ("renamed", "meap1234_ph_0005.tif", "meap1234_ph_0001.tif"),
    ]
    assert all("which has moved too" in c["observed"][0] for c in result["changes"])


def test_a_file_copied_over_another_is_caught(delivery, tmp_path):
    _start(delivery, tmp_path)
    shutil.copy(delivery / "meap1234_ph_0001.tif", delivery / "meap1234_ph_0005.tif")
    result = _now(delivery, tmp_path)
    (lost,) = result["changes"]
    assert (lost["kind"], lost["path"]) == ("overwritten", "meap1234_ph_0005.tif")
    assert lost["observed"] == ["now a copy of meap1234_ph_0001.tif; its own contents are gone"]


def test_an_edit_is_still_an_edit(delivery, tmp_path):
    _start(delivery, tmp_path)
    with (delivery / "meap1234_ph_0005.tif").open("ab") as fh:
        fh.write(b"edited")
    assert _kinds(_now(delivery, tmp_path)) == [
        ("changed", "meap1234_ph_0005.tif", "meap1234_ph_0005.tif")
    ]


def test_an_overwrite_can_be_recorded(delivery, tmp_path):
    _start(delivery, tmp_path)
    os.replace(delivery / "meap1234_ph_0001.tif", delivery / "meap1234_ph_0005.tif")
    result = _now(delivery, tmp_path)
    lost = next(c for c in result["changes"] if c["kind"] == "overwritten")
    baseline.record([{**lost, "type": "deletion", "description": "A mistake; restored from "
                      "backup next"}], tmp_path / "history.csv")  # fmt: skip
    again = _now(delivery, tmp_path)
    assert next(c for c in again["changes"] if c["kind"] == "overwritten")["status"] == "reported"
