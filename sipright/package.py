"""package: objects ready to hand to the Merritt repository (California Digital Library), in
the shapes Merritt's documentation and ingest code describe.

For each row of a metadata spreadsheet (one row per object), the object gets its files, a METS
file binding them (the object's identifier as OBJID, each file with its MIME type, size and
MD5, a structural map in order), its descriptive metadata as MODS (inside the METS, and as
mods.xml), and mrt-erc.txt: Merritt's own who/what/when/where, which Merritt reads to make the
object findable and to match it to an object it already holds (so a corrected package becomes
a new version, not a second object). Then, as asked:

- zips (the default): one zip per object, its files at the zip's root (Merritt unpacks a zip
  exactly as named, so a folder inside would become part of every stored path), with a SHA-256
  checksum file; and a batch manifest of the zips.
- manifests (--as manifests): a folder per object and an object manifest listing every file
  with its SHA-256, so Merritt checks each file's checksum as it ingests it; and a batch
  manifest of the object manifests. The files must then be served one by one, not zipped.
- archivematica (--as archivematica): a folder per object that is an Archivematica standard
  transfer: the files, Dublin Core in metadata/metadata.csv, a checksum file Archivematica
  verifies on the way in, the history as PREMIS events it imports, and SIPright's METS and
  MODS as submission documentation (see archivematica.py).

Columns are mapped by a small YAML file (profiles/meap/map.yaml), so a different template
needs a different map, not different code. A row can name its files exactly, or by object
name for a multi-page object (see objects.py). Rows with a problem (no identifier, a file that
isn't there, fewer files than the sheet says, an identifier used twice) are listed in
packages.csv and not packaged.
"""

import hashlib
import mimetypes
import os
import re
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import quote
from xml.etree import ElementTree as ET

import yaml

from sipright import __version__, csvio
from sipright.fixes import PREMIS, events_for, premis_event, read_history
from sipright.inventory import walk
from sipright.objects import DEFAULT_SEQUENCE, Index, sequence_problems, split_names

METS = "http://www.loc.gov/METS/"
MODS = "http://www.loc.gov/mods/v3"
XLINK = "http://www.w3.org/1999/xlink"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
for prefix, uri in (("mets", METS), ("mods", MODS), ("premis", PREMIS), ("xlink", XLINK),
                    ("xsi", XSI)):  # fmt: skip
    ET.register_namespace(prefix, uri)
PROFILES = "http://uc3.cdlib.org/registry/ingest/manifest/"
BATCH_PROFILE = PROFILES + "mrt-container-batch-manifest"  # a batch of zips
MANIFESTS_PROFILE = PROFILES + "mrt-batch-manifest"  # a batch of object manifests
OBJECT_PROFILE = PROFILES + "mrt-ingest-manifest"  # one object's files
BATCH_FIELDS = (
    "nfo:fileUrl | nfo:hashAlgorithm | nfo:hashValue | nfo:fileSize | nfo:fileLastModified | "
    "nfo:fileName | mrt:primaryIdentifier | mrt:localIdentifier | mrt:creator | mrt:title | "
    "mrt:date"
)
OBJECT_FIELDS = (
    "nfo:fileUrl | nfo:hashAlgorithm | nfo:hashValue | nfo:fileSize | nfo:fileLastModified | "
    "nfo:fileName | mrt:mimeType"
)
MANIFEST_LIMIT = 5_000_000  # bytes: Merritt's limit for one .checkm file
OBJECT_ADVICE = 30_000_000_000  # bytes: Merritt recommends objects under 30 GB for upload
RESERVED = {"mets.xml", "mods.xml", "mrt-erc.txt", "checksums.sha256"}  # names package writes
REPORT_FIELDS = [
    "object_id", "local_id", "title", "package", "files", "size", "checksum", "problem", "note",
]  # fmt: skip


def _q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


def safe_name(identifier: str) -> str:
    """A file name from an identifier: ark:/13030/m5abc -> ark-13030-m5abc."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", identifier).strip("-.")
    return name[:120] or "object"


def _rule_columns(rule: dict, sheet: csvio.Sheet) -> list[tuple[str, str | None]]:
    """(header as written, role) for each column a MODS rule reads. ``columns: "Name.*"``
    reads every matching column, and with ``role_from_header`` takes the role from the header
    (Name.author -> author); placeholders a template ships with (Name.role1) are skipped."""
    if rule.get("columns"):
        out = []
        for h in sheet.matching(rule["columns"]):
            role = rule.get("role")
            if rule.get("role_from_header"):
                role = h.split(".", 1)[-1].strip().lower()
                if re.fullmatch(r"role\s*\d*|rolex", role):
                    continue
            out.append((h, role))
        return out
    h = sheet.column(rule["column"])
    return [(h, rule.get("role"))] if h else []


def mods(row: dict, rules: list[dict], sheet: csvio.Sheet | None = None) -> ET.Element:
    """MODS from a row. Each rule names a column (or ``columns``), a path of MODS elements,
    and optionally: ``split`` (one element per value), ``attributes`` (on the last element),
    ``parent_attributes`` (on the first), ``role``, ``merge``
    (put the element in an existing parent of the same path rather than a new one),
    ``lower`` and ``values`` (a lookup, after lowering) to fit a controlled list."""
    sheet = sheet or csvio.Sheet(list(row), [row], [2], 1)
    root = ET.Element(_q(MODS, "mods"), {"version": "3.8"})
    for rule in rules:
        for header, role in _rule_columns(rule, sheet):
            value = (row.get(header) or "").strip()
            if not value or value == "-":
                continue
            values = (
                [v.strip() for v in value.split(rule["split"])] if rule.get("split") else [value]
            )
            for v in values:
                if not v:
                    continue
                if rule.get("lower"):
                    v = v.lower()
                v = (rule.get("values") or {}).get(v.lower(), v)
                parts = rule["element"].split("/")
                parent = root
                for depth, tag in enumerate(parts[:-1]):
                    existing = parent.find(_q(MODS, tag)) if rule.get("merge") else None
                    attrs = (rule.get("parent_attributes") or {}) if depth == 0 else {}
                    parent = (
                        existing
                        if existing is not None
                        else ET.SubElement(parent, _q(MODS, tag), attrs)
                    )
                leaf = ET.SubElement(parent, _q(MODS, parts[-1]), rule.get("attributes") or {})
                leaf.text = v
                if role:
                    r = ET.SubElement(parent, _q(MODS, "role"))
                    term = ET.SubElement(r, _q(MODS, "roleTerm"), {"type": "text"})
                    term.text = role
    return root


def mets(object_id: str, label: str, mods_el: ET.Element, files: list[dict],
         history: list[dict] | None = None) -> bytes:  # fmt: skip
    root = ET.Element(
        _q(METS, "mets"),
        {
            "OBJID": object_id,
            "LABEL": label or object_id,
            _q(XSI, "schemaLocation"): f"{METS} https://www.loc.gov/standards/mets/mets.xsd "
            f"{MODS} https://www.loc.gov/standards/mods/v3/mods-3-8.xsd",
        },
    )
    hdr = ET.SubElement(
        root,
        _q(METS, "metsHdr"),
        {"CREATEDATE": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")},
    )
    agent = ET.SubElement(
        hdr, _q(METS, "agent"), {"ROLE": "CREATOR", "TYPE": "OTHER", "OTHERTYPE": "SOFTWARE"}
    )
    ET.SubElement(agent, _q(METS, "name")).text = f"SIPright {__version__}"
    dmd = ET.SubElement(root, _q(METS, "dmdSec"), {"ID": "DMD1"})
    wrap = ET.SubElement(dmd, _q(METS, "mdWrap"), {"MDTYPE": "MODS"})
    ET.SubElement(wrap, _q(METS, "xmlData")).append(mods_el)
    # What was done to the files (renames, rewraps, quarantine), as PREMIS events
    admids: dict[int, list[str]] = {}
    ids: dict[str, str] = {}
    amd = None
    for n, f in enumerate(files, 1):
        for e in events_for(f.get("rel", f["name"]), history or []):
            if e["event"] not in ids:
                if amd is None:
                    amd = ET.SubElement(root, _q(METS, "amdSec"), {"ID": "AMD1"})
                ids[e["event"]] = f"EVENT{len(ids) + 1}"
                dp = ET.SubElement(amd, _q(METS, "digiprovMD"), {"ID": ids[e["event"]]})
                w = ET.SubElement(dp, _q(METS, "mdWrap"), {"MDTYPE": "PREMIS:EVENT"})
                ET.SubElement(w, _q(METS, "xmlData")).append(premis_event(e))
            admids.setdefault(n, []).append(ids[e["event"]])
    # The rules the batch was held to (its policy profile, and any change of it) apply to the
    # whole object, so they're linked from the object rather than from each file
    policy = []
    for e in history or []:
        if e.get("type") == "policy assignment":
            if amd is None:
                amd = ET.SubElement(root, _q(METS, "amdSec"), {"ID": "AMD1"})
            ids[e["event"]] = f"EVENT{len(ids) + 1}"
            dp = ET.SubElement(amd, _q(METS, "digiprovMD"), {"ID": ids[e["event"]]})
            w = ET.SubElement(dp, _q(METS, "mdWrap"), {"MDTYPE": "PREMIS:EVENT"})
            ET.SubElement(w, _q(METS, "xmlData")).append(premis_event(e))
            policy.append(ids[e["event"]])
    sec = ET.SubElement(root, _q(METS, "fileSec"))
    grp = ET.SubElement(sec, _q(METS, "fileGrp"), {"USE": "original"})
    for n, f in enumerate(files, 1):
        el = ET.SubElement(
            grp,
            _q(METS, "file"),
            {
                "ID": f"FILE{n}",
                "MIMETYPE": f["mime"],
                "SIZE": str(f["size"]),
                "CHECKSUM": f["md5"],
                "CHECKSUMTYPE": "MD5",
                **({"CREATED": f["modified"].replace("+00:00", "Z")} if f.get("modified") else {}),
                **({"ADMID": " ".join(admids[n])} if n in admids else {}),
            },
        )
        ET.SubElement(el, _q(METS, "FLocat"), {"LOCTYPE": "URL", _q(XLINK, "href"): f["name"]})
    smap = ET.SubElement(root, _q(METS, "structMap"), {"TYPE": "physical"})
    top = ET.SubElement(
        smap,
        _q(METS, "div"),
        {"TYPE": "Object", "LABEL": label or object_id, "DMDID": "DMD1",
         **({"ADMID": " ".join(policy)} if policy else {})},
    )  # fmt: skip
    for n, f in enumerate(files, 1):
        div = ET.SubElement(
            top, _q(METS, "div"), {"TYPE": "File", "ORDER": str(n), "LABEL": f["name"]}
        )
        ET.SubElement(div, _q(METS, "fptr"), {"FILEID": f"FILE{n}"})
    ET.indent(root)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")


def _xml(el: ET.Element) -> bytes:
    el = ET.fromstring(ET.tostring(el))  # a copy, so indenting it doesn't touch the METS
    ET.indent(el)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(el, encoding="utf-8")


def _hash(path: Path, algorithm: str) -> str:
    h = hashlib.new(algorithm)
    with path.open("rb") as fh:
        while block := fh.read(8 * 1024 * 1024):
            h.update(block)
    return h.hexdigest()


def _cell(v: str) -> str:
    """A manifest value: one line, with any "|" written %7C, as Merritt asks."""
    return re.sub(r"\s+", " ", (v or "").replace("|", "%7C")).strip()


def _names(v: str) -> str:
    """A cell of several names (separated by |, as templates do) as one value: Merritt's
    fields can't repeat, so they're joined with "; "."""
    return "; ".join(n for n in split_names(v))


def manifest_line(cells: list[str]) -> str:
    """Cells joined Merritt's way: every cell up to nfo:fileName (the sixth) written, even when
    empty; after it, empty cells only where a later cell has a value."""
    cells = list(cells)
    while len(cells) > 6 and not cells[-1]:
        cells.pop()
    return " | ".join(cells)


def checkm(profile: str, fields: str, lines: list[str]) -> str:
    return (
        "#%checkm_0.7\n"
        f"#%profile | {profile}\n"
        "#%prefix | mrt: | http://merritt.cdlib.org/terms#\n"
        "#%prefix | nfo: | http://www.semanticdesktop.org/ontologies/2007/03/22/nfo#\n"
        f"#%fields | {fields}\n" + "".join(f"{x}\n" for x in lines) + "#%eof\n"
    )


def write_batches(out: Path, profile: str, lines: list[str], limit: int = MANIFEST_LIMIT):
    """The batch manifest, split into batch-manifest-1.checkm, -2 ... if one would be over
    Merritt's size limit. Returns the files written."""
    head = len(checkm(profile, BATCH_FIELDS, []).encode())
    parts, part, size = [], [], head
    for line in lines:
        n = len(line.encode()) + 1
        if part and size + n > limit:
            parts.append(part)
            part, size = [], head
        part.append(line)
        size += n
    parts.append(part)
    for old in out.glob("batch-manifest*.checkm"):
        old.unlink()
    names = (
        ["batch-manifest.checkm"]
        if len(parts) == 1
        else [f"batch-manifest-{i}.checkm" for i in range(1, len(parts) + 1)]
    )
    for name, part in zip(names, parts, strict=True):
        (out / name).write_text(checkm(profile, BATCH_FIELDS, part), encoding="utf-8")
    return names


def erc(who: str, what: str, when: str, identifiers: list[str]) -> str:
    """mrt-erc.txt: Merritt's kernel metadata. A "where" holding an ARK is read as the primary
    identifier and any other as the local one; "(:unas)", unassigned, is passed over."""

    def value(v: str) -> str:
        return re.sub(r"\s+", " ", v or "").strip() or "(:unas)"

    lines = ["erc:", f"who: {value(who)}", f"what: {value(what)}", f"when: {value(when)}"]
    lines += [f"where: {value(i)}" for i in identifiers if i] or ["where: (:unas)"]
    return "\n".join(lines) + "\n"


def _place(src: Path, dst: Path) -> bool:
    """dst as a hard link to src (no second copy), or a copy if that can't be done (another
    drive). Returns whether it had to copy."""
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    try:
        os.link(src, dst)
        return False
    except OSError:
        shutil.copy2(src, dst)
        return True


def _first(row: dict, sheet: csvio.Sheet, names) -> str:
    """The first non-empty cell among column names (one, or a list), where a name may be a
    pattern like "Name.*"."""
    if not names:
        return ""
    headers = []
    for name in [names] if isinstance(names, str) else names:
        headers += sheet.matching(name) if "*" in name else [sheet.column(name)]
    return next((row[h].strip() for h in headers if h and (row.get(h) or "").strip()), "")


def objects(root, metadata, map_path, hold=None) -> list[dict]:
    """The digital objects the sheet describes: each one's identifier, title, files (paths in
    the folder), and status: ready, on hold (with the open issues holding it), or a problem
    that keeps it from being packaged at all."""
    root = Path(root).resolve()
    with open(map_path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    sheet = csvio.read_sheet(
        metadata, expect=cfg["files"], header_row=cfg.get("header_row"), sheet=cfg.get("sheet")
    )
    files_col = sheet.require(cfg["files"])
    oid_col, local_col = sheet.column(cfg.get("object_id")), sheet.column(cfg.get("local_id"))
    seq_cfg = cfg.get("sequence") or {}
    index = Index(
        ((p.name, p) for p in walk(root)),
        sequence=seq_cfg.get("pattern", DEFAULT_SEQUENCE),
        companions=cfg.get("companions"),
    )
    found = []
    for line, row in zip(sheet.lines, sheet.rows, strict=True):
        names = split_names(row.get(files_col))
        oid = (row.get(oid_col) or "").strip() if oid_col else ""
        if oid_col == files_col:
            oid = PurePosixPath(names[0]).stem if len(names) == 1 and "." in names[0] else oid
        local = (row.get(local_col) or "").strip() if local_col else ""
        paths, problem = [], ""
        for name in names:
            hit = index.resolve(name)
            if not hit.files:
                problem = problem or f"{name} isn't in the folder"
            paths += [p.relative_to(root).as_posix() for p in hit.files + hit.companions]
        if not names:
            problem = "no files named"
        ids = sorted(
            {i for n in names for i in (hold or {}).get("names", {}).get(n, [])}
            | {i for p in paths for i in (hold or {}).get("paths", {}).get(p, [])}
        )
        status = "on hold" if ids else "problem" if problem else "ready"
        found.append({"object_id": oid or local or f"row {line}", "row": line,
                      "title": _first(row, sheet, (cfg.get("manifest") or {}).get("title")),
                      "files": paths, "status": status, "issues": ids,
                      "problem": problem})  # fmt: skip
    return found


def run(root, metadata, map_path, out, inventory=None, base_url=None, log=print,
        form="zips", history=None, hold=None, override="") -> dict:  # fmt: skip
    """hold: what's on hold (resolve.hold): an object any of whose files, or the object
    itself, has an open issue isn't packaged; the others are. override: a reason to package
    the objects on hold anyway; they're listed in the result."""
    if form not in ("zips", "manifests", "archivematica"):
        raise ValueError(f"packages are zips, manifests or archivematica, not {form!r}")
    merritt = form != "archivematica"
    root, out = Path(root).resolve(), Path(out)
    if history is None and inventory:  # fix keeps its history beside the inventory
        history = Path(inventory).parent / "history.csv"
    events = read_history(history)
    with open(map_path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    sheet = csvio.read_sheet(
        metadata, expect=cfg["files"], header_row=cfg.get("header_row"), sheet=cfg.get("sheet")
    )
    files_col = sheet.require(cfg["files"])
    oid_col = sheet.column(cfg.get("object_id"))
    local_col = sheet.column(cfg.get("local_id"))
    count_col = sheet.column(cfg.get("count"))
    seq_cfg = cfg.get("sequence") or {}
    known = {r["path"]: r for r in csvio.read(inventory)} if inventory else {}
    index = Index(
        ((p.name, p) for p in walk(root)),
        sequence=seq_cfg.get("pattern", DEFAULT_SEQUENCE),
        companions=cfg.get("companions"),
    )
    if not base_url and merritt:
        base_url = "https://example.org/packages/"
        log(
            "No --base-url: the manifests use https://example.org/packages/; put the "
            "packages where the repository can fetch them and run again with their address."
        )
    base_url = (base_url or "").rstrip("/") + "/"
    out.mkdir(parents=True, exist_ok=True)
    report, manifest = [], []
    m = cfg.get("manifest") or {}
    seen_ids: dict[str, int] = {}  # identifier -> row, so none is used twice
    seen_names: dict[str, int] = {}  # package name -> row
    copied = held = 0
    overridden: list[dict] = []
    for line, row in zip(sheet.lines, sheet.rows, strict=True):
        names = split_names(row.get(files_col))
        oid = (row.get(oid_col) or "").strip() if oid_col else ""
        if oid_col == files_col:  # identified by its file name: the object's name, then
            oid = PurePosixPath(names[0]).stem if len(names) == 1 and "." in names[0] else oid
        local = (row.get(local_col) or "").strip() if local_col else ""
        title = _first(row, sheet, m.get("title"))
        rec = {"object_id": oid or local, "local_id": local, "title": title}
        problem = ""
        if not (oid or local):
            problem = f"row {line}: no identifier"
        elif not names:
            problem = f"row {line}: no files named"
        paths: list[Path] = []
        for name in names if not problem else []:
            hit = index.resolve(name)
            if not hit.files:
                problem = f"{name} isn't in the folder"
                break
            if not hit.complex and len(hit.files) > 1:
                problem = f"{name} is in the folder {len(hit.files)} times; which one?"
                break
            if hit.complex:
                bad = sequence_problems(hit.sequences, bool(seq_cfg.get("leading_zero")))
                if bad and seq_cfg.get("strict"):
                    problem = f"{name}: {'; '.join(bad)}"
                    break
            paths += hit.files + hit.companions
        if not problem and count_col:
            counted = len(paths) - sum(
                len(index.resolve(n).companions) for n in names
            )  # companions (an access copy) aren't counted as the object's files
            try:
                want = int(float(row.get(count_col) or ""))
            except ValueError:
                want = None
            if want is None:
                problem = f"row {line}: {count_col.strip()} isn't a number"
            elif want != counted:
                problem = f"the sheet says {want} file{'s' if want != 1 else ''}, found {counted}"
        if not problem and hold:
            ids = sorted(
                {i for n in names for i in hold["names"].get(n, [])}
                | {i for p in paths for i in hold["paths"].get(p.relative_to(root).as_posix(), [])}
            )
            if ids and override:
                overridden.append({"object": oid or local, "issues": ids})
                log(f"hold  {oid or local}: overridden ({override})")
            elif ids:
                problem = f"on hold: open issue{'s' if len(ids) != 1 else ''} {', '.join(ids)}"
                held += 1
        files = []
        for p in paths if not problem else []:
            rel = p.relative_to(root).as_posix()
            inv = known.get(rel, {})
            st = p.stat()
            files.append(
                {
                    "path": p,
                    "rel": p.relative_to(root).as_posix(),
                    "name": p.name,
                    "size": st.st_size,
                    "md5": inv.get("md5") or _hash(p, "md5"),
                    "sha256": inv.get("sha256") or _hash(p, "sha256"),
                    "mime": inv.get("mime")
                    or mimetypes.guess_type(p.name)[0]
                    or "application/octet-stream",
                    "modified": inv.get("modified")
                    or datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(
                        timespec="seconds"
                    ),
                }
            )
        if len({f["name"].lower() for f in files}) != len(files):
            problem = "two files share a name"
        clash = next((f["name"] for f in files if f["name"].lower() in RESERVED), None)
        if clash and not problem and merritt:
            problem = f"{clash} is a name package writes itself; rename the file"
        identifier = oid or local
        if identifier and not problem:
            if identifier in seen_ids:
                problem = f"{identifier} is also row {seen_ids[identifier]}'s identifier"
            elif safe_name(identifier).lower() in seen_names:
                problem = (
                    f"{identifier} would be packaged under the same name as row "
                    f"{seen_names[safe_name(identifier).lower()]}"
                )
            else:
                seen_ids[identifier] = line
                seen_names[safe_name(identifier).lower()] = line
        if problem:
            report.append({**rec, "problem": problem})
            log(f"skip  {rec['object_id'] or f'row {line}'}: {problem}")
            continue
        folder = safe_name(identifier)
        ark = identifier if identifier.lower().startswith("ark:") else ""
        local_id = local if ark else identifier
        creator = _names(_first(row, sheet, m.get("creator")))
        date = _first(row, sheet, m.get("date"))
        mods_el = mods(row, cfg.get("mods", []), sheet)
        extras = {
            "mets.xml": mets(identifier, title, mods_el, files, events),
            "mods.xml": _xml(mods_el),
            "mrt-erc.txt": erc(creator, title, date, [ark, local_id]).encode(),
        }
        content = sum(f["size"] for f in files)
        note = (
            f"{content / 1e9:.0f} GB: Merritt recommends objects under 30 GB"
            if content > OBJECT_ADVICE
            else ""
        )
        if form == "archivematica":
            from sipright import archivematica as am

            transfer = out / folder
            if transfer.exists():
                shutil.rmtree(transfer)
            (transfer / folder).mkdir(parents=True)
            for f in files:  # in a folder of the object's own: objects/IDENTIFIER/ in the AIP
                copied += _place(f["path"], transfer / folder / f["name"])
            meta = transfer / "metadata"
            (meta / "submissionDocumentation").mkdir(parents=True)
            (meta / "metadata.csv").write_bytes(
                am.metadata_csv(folder, am.dublin_core(identifier, mods_el))
            )
            (meta / "checksum.sha256").write_bytes(am.checksums(folder, files))
            history_xml = am.premis(
                folder, files, {f["rel"]: events_for(f["rel"], events) for f in files}
            )
            if history_xml:
                (meta / "premis.xml").write_bytes(history_xml)
            for name in ("mets.xml", "mods.xml"):
                (meta / "submissionDocumentation" / name).write_bytes(extras[name])
            report.append(
                {
                    **rec,
                    "package": f"{folder}/",
                    "files": len(files),
                    "size": content,
                    "checksum": f"sha-256:{_hash(meta / 'checksum.sha256', 'sha256')}",
                    "note": note.replace("Merritt recommends objects under 30 GB", "large")
                    if note
                    else "",
                }
            )
            log(f"made  {folder}/: {len(files)} file{'s' if len(files) != 1 else ''}")
            continue
        if form == "zips":
            target = out / f"{folder}.zip"
            extras["checksums.sha256"] = "".join(
                f"{f['sha256']}  {f['name']}\n" for f in files
            ).encode()
            with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
                for f in files:  # at the zip's root: Merritt keeps a zip's paths as they are
                    z.write(f["path"], f["name"])
                for name, data in extras.items():
                    z.writestr(name, data)
            algorithm, digest = "md5", _hash(target, "md5")
        else:
            objdir = out / folder
            if objdir.exists():
                shutil.rmtree(objdir)
            objdir.mkdir(parents=True)
            for f in files:
                copied += _place(f["path"], objdir / f["name"])
            listed = [(f["name"], f["sha256"], f["size"], f["mime"]) for f in files]
            for name, data in extras.items():
                (objdir / name).write_bytes(data)
                mime = "text/xml" if name.endswith(".xml") else "text/plain"
                listed.append((name, hashlib.sha256(data).hexdigest(), len(data), mime))
            text = checkm(
                OBJECT_PROFILE,
                OBJECT_FIELDS,
                [
                    manifest_line(
                        [
                            f"{base_url}{quote(folder)}/{quote(name)}",
                            "sha-256",
                            digest,
                            str(size),
                            "",
                            name,
                            mime,
                        ]
                    )
                    for name, digest, size, mime in listed
                ],
            )
            if len(text.encode()) > MANIFEST_LIMIT:
                shutil.rmtree(objdir)
                problem = "its manifest would be over Merritt's 5 MB limit; package it as a zip"
                report.append({**rec, "problem": problem})
                log(f"skip  {identifier}: {problem}")
                continue
            target = out / f"{folder}.checkm"
            target.write_text(text, encoding="utf-8")
            algorithm, digest = "sha-256", _hash(target, "sha256")
        size = target.stat().st_size
        report.append(
            {
                **rec,
                "package": target.name,
                "files": len(files),
                "size": size if form == "zips" else content,
                "checksum": f"{algorithm}:{digest}",
                "note": note,
            }
        )
        manifest.append(
            manifest_line(
                [
                    base_url + quote(target.name),
                    algorithm,
                    digest,
                    str(size),
                    "",
                    target.name,
                    ark,
                    _cell(local_id),
                    _cell(creator),
                    _cell(title),
                    _cell(date),
                ]
            )
        )
        if note:
            log(f"note  {identifier}: {note}")
        log(f"made  {target.name}: {len(files)} file{'s' if len(files) != 1 else ''}")
    batches = (
        write_batches(out, BATCH_PROFILE if form == "zips" else MANIFESTS_PROFILE, manifest)
        if merritt
        else []
    )
    if inventory:  # the batch against its baseline, if it has one: the evidence goes with it
        from sipright import baseline

        state = baseline.reconcile(Path(inventory).parent, inventory, history)
        if state is not None:
            baseline.write_changes(state, out / "reconciliation.csv")
            missing = state["counts"]["unrecorded"]
            log(
                f"{state['total']} change{'s' if state['total'] != 1 else ''} since the "
                f"baseline of {state['meta']['set_at']}"
                + (f", {missing} not recorded: describe them first" if missing
                   else ", all accounted for")
                + f"; see {out / 'reconciliation.csv'}"
            )  # fmt: skip
    csvio.write(out / "packages.csv", report, REPORT_FIELDS)
    made = sum(1 for r in report if r.get("package"))
    if copied:
        log(f"{copied} file{'s' if copied != 1 else ''} copied (couldn't link across drives)")
    if len(batches) > 1:
        log(f"the batch manifest is in {len(batches)} parts, each under Merritt's 5 MB limit")
    log(
        f"{made} package{'s' if made != 1 else ''} made, {len(report) - made} with problems; "
        f"see {out / 'packages.csv'}"
    )
    if held:
        its = "their" if held != 1 else "its"
        log(f"{held} object{'s' if held != 1 else ''} on hold until {its} issues are resolved; "
            "see outstanding.csv")  # fmt: skip
    result = {"made": made, "problems": len(report) - made, "manifests": batches}
    if hold is not None:
        result.update(held=held, overridden=overridden)
    return result
