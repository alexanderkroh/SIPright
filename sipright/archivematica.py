"""Archivematica: an object as a standard transfer, ready to start without editing.

An Archivematica standard transfer is a folder. Everything in it but `metadata/` becomes the
AIP's `objects/`; `metadata/` holds what Archivematica reads on the way in:

- `metadata.csv`: descriptive metadata. The first column is `filename`, a path that starts
  with `objects/`; a row naming a folder describes the folder. Columns named `dc.*` become
  Dublin Core in the AIP's METS; a heading repeated is a value repeated.
- `checksum.sha256`: Archivematica checks every file against it at the start of the transfer
  ("Verify metadata directory checksums"), with `sha256sum -c --strict` run inside `objects/`,
  so the paths have no `objects/` in front, and there must be exactly one line per file.
- `premis.xml`: events that happened before Archivematica, which it adds to each file's
  PREMIS history ("Load PREMIS events from metadata/premis.xml"). It validates the file
  against PREMIS 3 and imports nothing if any part doesn't hold together: each file named by
  `originalName` as `objects/...`, each event linked to at least one of those files and at
  least one agent, each agent described, and no link pointing at something not in the file.
- `submissionDocumentation/`: kept in the AIP as it is. SIPright's own METS and MODS go here,
  so the full MODS survives alongside the Dublin Core.

So each object becomes `OUT/IDENTIFIER/IDENTIFIER/<files>` plus `OUT/IDENTIFIER/metadata/`,
and in the AIP its files sit in `objects/IDENTIFIER/`, described by the row for that folder.
"""

import csv
import io
from xml.etree import ElementTree as ET

from sipright import __version__
from sipright.fixes import PREMIS, premis_event

MODS = "http://www.loc.gov/mods/v3"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
CREATOR_ROLES = {"creator", "author", "cre", "aut"}  # the rest of a name's roles: contributor
AGENT = f"SIPright {__version__}"  # recorded an event no program or person was named for


def _m(tag: str) -> str:
    return f"{{{MODS}}}{tag}"


def _p(tag: str) -> str:
    return f"{{{PREMIS}}}{tag}"


def _texts(el, path: str) -> list[str]:
    return [e.text.strip() for e in el.findall(path) if e.text and e.text.strip()]


def dublin_core(identifier: str, mods_el: ET.Element) -> list[tuple[str, str]]:
    """Dublin Core from MODS, after the Library of Congress's MODS to Dublin Core mapping,
    as (column, value) pairs in order; a column can repeat. The object's identifier first."""
    m = _m
    out: list[tuple[str, str]] = [("dc.identifier", identifier)]
    for el in mods_el:
        tag = el.tag.split("}")[-1]
        if tag == "titleInfo":
            out += [("dc.title", t) for t in _texts(el, m("title"))]
        elif tag == "name":
            roles = {r.lower() for r in _texts(el, f"{m('role')}/{m('roleTerm')}")}
            column = "dc.creator" if not roles or roles & CREATOR_ROLES else "dc.contributor"
            out += [(column, t) for t in _texts(el, m("namePart"))]
        elif tag == "originInfo":
            dates = el.findall(m("dateCreated")) + el.findall(m("dateIssued"))
            key = [d for d in dates if d.get("keyDate") == "yes"] or dates
            out += [("dc.date", d.text.strip()) for d in key if d.text and d.text.strip()]
            out += [("dc.publisher", t) for t in _texts(el, m("publisher"))]
        elif tag == "language":
            out += [("dc.language", t) for t in _texts(el, m("languageTerm"))]
        elif tag in ("typeOfResource", "genre"):
            out += [("dc.type", t) for t in _texts(el, ".")]
        elif tag == "physicalDescription":
            out += [("dc.format", t) for t in _texts(el, "*")]
        elif tag in ("abstract", "note"):
            out += [("dc.description", t) for t in _texts(el, ".")]
        elif tag == "subject":
            for part in el:
                kind = part.tag.split("}")[-1]
                column = "dc.coverage" if kind in ("geographic", "temporal") else "dc.subject"
                out += [(column, t) for t in _texts(part, ".") + _texts(part, m("namePart"))]
        elif tag == "identifier":
            out += [("dc.identifier", t) for t in _texts(el, ".") if t != identifier]
        elif tag == "location":
            where = _texts(el, m("physicalLocation")) + _texts(el, m("shelfLocator"))
            if where:
                out.append(("dc.source", "; ".join(where)))
        elif tag == "relatedItem" and el.get("type") == "host":
            out += [("dc.relation", t) for t in _texts(el, f"{m('titleInfo')}/{m('title')}")]
        elif tag == "accessCondition":
            label = el.get("displayLabel")
            text = (el.text or "").strip()
            if text:
                out.append(("dc.rights", f"{label}: {text}" if label else text))
    return out


def metadata_csv(folder: str, pairs: list[tuple[str, str]]) -> bytes:
    """metadata.csv with one row: the object's folder, its Dublin Core in the columns, a
    column heading written once for each value it has."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["filename", *(c for c, _ in pairs)])
    w.writerow([f"objects/{folder}", *(v for _, v in pairs)])
    return buf.getvalue().encode("utf-8")


def checksums(folder: str, files: list[dict]) -> bytes:
    """checksum.sha256: one line per file, paths as seen from inside objects/."""
    return "".join(f"{f['sha256']}  {folder}/{f['name']}\n" for f in files).encode("utf-8")


def premis(folder: str, files: list[dict], events_by_file: dict[str, list[dict]]) -> bytes | None:
    """premis.xml for Archivematica to import: the files something was done to, the events,
    and the agents, each linked both ways. None if nothing was done to any file."""
    ET.register_namespace("premis", PREMIS)
    ET.register_namespace("xsi", XSI)
    root = ET.Element(_p("premis"), {"version": "3.0"})
    objects, events, agents = [], {}, {}
    for f in files:
        mine = [e for e in events_by_file.get(f["rel"], []) if e["type"] != "policy assignment"]
        if not mine:
            continue
        name = f"objects/{folder}/{f['name']}"
        obj = ET.Element(_p("object"), {f"{{{XSI}}}type": "premis:file"})
        ident = ET.SubElement(obj, _p("objectIdentifier"))
        ET.SubElement(ident, _p("objectIdentifierType")).text = "local"
        ET.SubElement(ident, _p("objectIdentifierValue")).text = name
        chars = ET.SubElement(obj, _p("objectCharacteristics"))
        fixity = ET.SubElement(chars, _p("fixity"))
        ET.SubElement(fixity, _p("messageDigestAlgorithm")).text = "SHA-256"
        ET.SubElement(fixity, _p("messageDigest")).text = f["sha256"]
        ET.SubElement(chars, _p("size")).text = str(f["size"])
        designation = ET.SubElement(ET.SubElement(chars, _p("format")), _p("formatDesignation"))
        ET.SubElement(designation, _p("formatName")).text = f["mime"]
        ET.SubElement(obj, _p("originalName")).text = name
        for e in mine:
            link = ET.SubElement(obj, _p("linkingEventIdentifier"))
            ET.SubElement(link, _p("linkingEventIdentifierType")).text = "UUID"
            ET.SubElement(link, _p("linkingEventIdentifierValue")).text = e["event"]
            events.setdefault(e["event"], (e, []))[1].append(name)
        objects.append(obj)
    if not objects:
        return None
    root.extend(objects)
    for event_id, (e, names) in events.items():
        ev = premis_event(e)
        # The history's links name files by their paths in the batch, before and after; here
        # an event may only link to files in this transfer, so those links are replaced.
        for old in ev.findall(_p("linkingObjectIdentifier")):
            ev.remove(old)
        if ev.find(_p("linkingAgentIdentifier")) is None:  # every event needs an agent
            link = ET.SubElement(ev, _p("linkingAgentIdentifier"))
            ET.SubElement(link, _p("linkingAgentIdentifierType")).text = "local"
            ET.SubElement(link, _p("linkingAgentIdentifierValue")).text = AGENT
            ET.SubElement(link, _p("linkingAgentRole")).text = "recorder"
        for link in ev.findall(_p("linkingAgentIdentifier")):
            value = link.findtext(_p("linkingAgentIdentifierValue"))
            role = link.findtext(_p("linkingAgentRole")) or ""
            kind = "software" if role in ("executing program", "recorder") else "person"
            agents.setdefault(value, (kind, []))[1].append(event_id)
        for name in names:
            link = ET.SubElement(ev, _p("linkingObjectIdentifier"))
            ET.SubElement(link, _p("linkingObjectIdentifierType")).text = "local"
            ET.SubElement(link, _p("linkingObjectIdentifierValue")).text = name
        root.append(ev)
    for value, (kind, event_ids) in agents.items():
        agent = ET.SubElement(root, _p("agent"))
        ident = ET.SubElement(agent, _p("agentIdentifier"))
        ET.SubElement(ident, _p("agentIdentifierType")).text = "local"
        ET.SubElement(ident, _p("agentIdentifierValue")).text = value
        ET.SubElement(agent, _p("agentName")).text = value
        ET.SubElement(agent, _p("agentType")).text = kind
        for event_id in dict.fromkeys(event_ids):
            link = ET.SubElement(agent, _p("linkingEventIdentifier"))
            ET.SubElement(link, _p("linkingEventIdentifierType")).text = "UUID"
            ET.SubElement(link, _p("linkingEventIdentifierValue")).text = event_id
    ET.indent(root)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            + ET.tostring(root, encoding="unicode") + "\n").encode("utf-8")  # fmt: skip
