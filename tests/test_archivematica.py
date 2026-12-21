"""package --as archivematica: each object a standard transfer that Archivematica takes as it is.

The checks follow what Archivematica's own steps do with a transfer: verify_checksum.py runs
`sha256sum -c --strict` inside objects/ and wants one line per file; metadata.csv's first
column is `filename`, paths starting `objects/`; load_premis_events_from_xml.py validates
premis.xml against PREMIS 3 (tests/data/premis.xsd is the schema Archivematica ships) and
imports nothing unless every object's originalName is a file in the transfer, every event
links to a file and an agent, and every link points at something in the file.
"""

import csv
import shutil
import subprocess
from pathlib import Path

import pytest

from sipright import archivematica, csvio, fixes, package
from sipright.cli import main

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(__file__).parent / "data"
MAP = ROOT / "profiles/meap/map.yaml"
quiet = {"log": lambda *_: None}
P = {"p": "http://www.loc.gov/premis/v3"}


def _rows(path: Path) -> list[list[str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.reader(fh))


def test_each_object_is_a_standard_transfer(delivery, tmp_path, sheet, needs_ffmpeg):
    out = tmp_path / "transfers"
    result = package.run(delivery, sheet, MAP, out, form="archivematica", **quiet)
    assert result == {"made": 5, "problems": 2, "manifests": [], "failed": []}
    assert not (out / "batch-manifest.checkm").exists()  # Merritt's, not Archivematica's
    report = {r["object_id"]: r for r in csvio.read(out / "packages.csv")}
    assert report["meap1234_ph_0001"]["package"] == "meap1234_ph_0001/"
    assert report["meap1234_bk_001"]["problem"] == "the sheet says 4 files, found 3"

    t = out / "meap1234_ph_0001"
    assert sorted(p.relative_to(t).as_posix() for p in t.rglob("*") if p.is_file()) == [
        "meap1234_ph_0001/meap1234_ph_0001.tif",
        "metadata/checksum.sha256",
        "metadata/metadata.csv",
        "metadata/submissionDocumentation/mets.xml",
        "metadata/submissionDocumentation/mods.xml",
    ]  # nothing was done to it, so no premis.xml

    header, row = _rows(t / "metadata/metadata.csv")
    assert header[0] == "filename" and row[0] == "objects/meap1234_ph_0001"
    dc = list(zip(header[1:], row[1:], strict=True))
    assert dc[0] == ("dc.identifier", "meap1234_ph_0001")
    assert ("dc.title", "Marché du samedi") in dc and ("dc.title", "Saturday market") in dc
    assert ("dc.creator", "Studio Lumière") in dc  # Name.author
    assert ("dc.date", "1964-07-04") in dc  # the key date, not the human-readable one
    assert ("dc.date", "samedi 4 juillet 1964") not in dc
    assert [v for c, v in dc if c == "dc.subject"] == ["Markets", "Street life"]  # repeated
    assert ("dc.identifier", "PH-1") in dc  # the local identifier
    assert ("dc.rights", "Copyright status: copyrighted") in dc
    assert all(c.startswith("dc.") for c, _ in dc)


def test_archivematicas_checksum_step_passes(delivery, tmp_path, sheet, needs_ffmpeg):
    if not shutil.which("sha256sum"):
        pytest.skip("needs sha256sum")
    out = tmp_path / "transfers"
    package.run(delivery, sheet, MAP, out, form="archivematica", **quiet)
    for t in (p for p in out.iterdir() if p.is_dir()):
        listed = (t / "metadata/checksum.sha256").read_text().splitlines()
        objects = [
            p for p in t.rglob("*") if p.is_file() and "metadata" not in p.relative_to(t).parts
        ]
        assert len(listed) == len(objects)  # Archivematica wants exactly one line per file
        # Everything but metadata/ becomes objects/, so the transfer's root stands in for it
        subprocess.run(["sha256sum", "-c", "--strict", "--quiet", t / "metadata/checksum.sha256"],
                       cwd=t, check=True)  # fmt: skip


def test_the_history_goes_in_as_premis_archivematica_imports(delivery, tmp_path, sheet,
                                                             needs_ffmpeg):  # fmt: skip
    etree = pytest.importorskip("lxml.etree")
    from test_fixes import _propose

    found = _propose(delivery, tmp_path, sheet)
    fixes.apply(delivery, tmp_path / "fixes.csv", tmp_path / "history.csv", do=True,
                ids=[f["id"] for f in found if f["status"] == "ready"], **quiet)  # fmt: skip
    from sipright import inventory

    inventory.run(delivery, tmp_path / "inventory.csv", **quiet)
    out = tmp_path / "transfers"
    package.run(delivery, sheet, MAP, out, inventory=tmp_path / "inventory.csv",
                form="archivematica", **quiet)  # fmt: skip

    schema = etree.XMLSchema(etree.parse(str(DATA / "premis.xsd")))
    t = out / "meap1234_bk_002"
    doc = etree.parse(str(t / "metadata/premis.xml"))
    assert schema.validate(doc), schema.error_log

    # What load_premis_events_from_xml.py checks before it imports anything
    in_transfer = {
        "objects/" + p.relative_to(t).as_posix()
        for p in t.rglob("*") if p.is_file() and "metadata" not in p.relative_to(t).parts
    }  # fmt: skip
    objects = {o.findtext("p:objectIdentifier/p:objectIdentifierValue", namespaces=P):
               o for o in doc.findall("p:object", P)}  # fmt: skip
    assert len(objects) == 2  # the two renamed pages
    for o in objects.values():
        assert o.findtext("p:originalName", namespaces=P) in in_transfer
    agents = {
        a.findtext("p:agentIdentifier/p:agentIdentifierValue", namespaces=P):
        a.findtext("p:agentType", namespaces=P)
        for a in doc.findall("p:agent", P)
    }  # fmt: skip
    events = doc.findall("p:event", P)
    assert [e.findtext("p:eventType", namespaces=P) for e in events] == ["filename change"] * 2
    for e in events:
        linked_files = e.findall("p:linkingObjectIdentifier/p:linkingObjectIdentifierValue", P)
        assert linked_files and all(v.text in objects for v in linked_files)
        linked_agents = e.findall("p:linkingAgentIdentifier/p:linkingAgentIdentifierValue", P)
        assert linked_agents and all(v.text in agents for v in linked_agents)
        detail = e.findtext("p:eventDetailInformation/p:eventDetail", namespaces=P)
        assert "->" in detail  # the old name is kept, in words, since it isn't a file here
    assert "software" in agents.values() and "person" in agents.values()

    # An object nothing was done to has no premis.xml
    assert not (out / "meap1234_ph_0001/metadata/premis.xml").exists()


def test_an_event_with_no_agent_is_given_sipright_as_its_recorder():
    files = [{"rel": "a.tif", "name": "a.tif", "sha256": "0" * 64, "size": 1,
              "mime": "image/tiff"}]  # fmt: skip
    event = {"event": "3f1c1c1e-6f3c-4a43-9a3b-1f0e2b7c9d01", "when": "2026-12-16T12:00:00+00:00",
             "type": "capture", "path": "a.tif", "new_path": "", "sha256": "", "new_sha256": "",
             "program": "", "approved_by": "", "outcome": "success", "detail": "rescanned",
             "basis": "observed"}  # fmt: skip
    xml = archivematica.premis("obj", files, {"a.tif": [event]})
    etree = pytest.importorskip("lxml.etree")
    doc = etree.fromstring(xml)
    schema = etree.XMLSchema(etree.parse(str(DATA / "premis.xsd")))
    assert schema.validate(doc), schema.error_log
    (agent,) = doc.findall("p:agent", P)
    assert agent.findtext("p:agentName", namespaces=P) == archivematica.AGENT
    assert agent.findtext("p:agentType", namespaces=P) == "software"


def test_the_command(delivery, tmp_path, sheet, needs_ffmpeg):
    out = tmp_path / "transfers"
    assert main(["package", str(delivery), "--metadata", str(sheet), "--map", str(MAP),
                 "--as", "archivematica", "-o", str(out)]) == 0  # fmt: skip
    assert (out / "meap1234_ph_0001/metadata/metadata.csv").exists()
