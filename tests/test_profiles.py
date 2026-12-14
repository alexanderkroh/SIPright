"""profiles: a spec and map bundled, duplicated to change, and pinned to a batch so it's held to
the rules it started with."""

import json
import shutil
from pathlib import Path

import pytest

from backlog_kit import baseline, csvio, inventory, profiles
from backlog_kit.cli import main

quiet = {"log": lambda *_: None}


def _deeper(prof):
    """Allow a folder level more: the depth rule the sample batch breaks no longer applies."""
    spec = prof.spec.read_text(encoding="utf-8").replace("max_depth: 1", "max_depth: 2")
    prof.spec.write_text(spec, encoding="utf-8")


def _bump(prof, version):
    about = prof.path / "profile.yaml"
    about.write_text(about.read_text().replace("version: 1", f"version: {version}"))


def test_the_built_in_profile(own_profiles):
    (meap,) = profiles.available()
    assert meap.builtin and meap.id == "meap" and meap.version == "1" and meap.map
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
    assert [p.name for p in profiles.available()][1:] == ["UCLA variant", "UCLA variant"]
    # A folder that isn't a readable profile is left out of the list, not fatal
    (own_profiles / "broken").mkdir()
    (own_profiles / "broken/profile.yaml").write_text("name: [unclosed\n")
    (own_profiles / "broken/spec.yaml").write_text("filenames: {}\n")
    assert len(profiles.available()) == 3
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

    from backlog_kit import package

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
