"""package: one zip per object, ready to hand to a preservation repository, following the
shape the Merritt repository (California Digital Library) describes for digital objects.

For each row of a metadata spreadsheet (one row per object), the package holds the object's
files, a METS file binding them (the object's identifier as OBJID, each file with its MIME
type, size and MD5, a structural map in order), its descriptive metadata as MODS (inside the
METS, and as mods.xml), and a SHA-256 checksum file. A batch manifest lists every package
with its URL, checksum, size and Merritt's who/what/when, for submitting them together.

Columns are mapped by a small YAML file (maps/meap-example.yaml), so a different template
needs a different map, not different code. A row can name its files exactly, or by object
name for a multi-page object (see objects.py). Rows with a problem (no identifier, a file that
isn't there, fewer files than the sheet says) are listed in packages.csv and not packaged.
"""

import hashlib
import mimetypes
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

import yaml

from backlog_kit import __version__, csvio
from backlog_kit.inventory import walk
from backlog_kit.objects import DEFAULT_SEQUENCE, Index, sequence_problems, split_names

METS = "http://www.loc.gov/METS/"
MODS = "http://www.loc.gov/mods/v3"
XLINK = "http://www.w3.org/1999/xlink"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
for prefix, uri in (("mets", METS), ("mods", MODS), ("xlink", XLINK), ("xsi", XSI)):
    ET.register_namespace(prefix, uri)
BATCH_PROFILE = "http://uc3.cdlib.org/registry/ingest/manifest/mrt-container-batch-manifest"
REPORT_FIELDS = ["object_id", "local_id", "title", "package", "files", "size", "md5", "problem"]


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


def mets(object_id: str, label: str, mods_el: ET.Element, files: list[dict]) -> bytes:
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
    ET.SubElement(agent, _q(METS, "name")).text = f"backlog-kit {__version__}"
    dmd = ET.SubElement(root, _q(METS, "dmdSec"), {"ID": "DMD1"})
    wrap = ET.SubElement(dmd, _q(METS, "mdWrap"), {"MDTYPE": "MODS"})
    ET.SubElement(wrap, _q(METS, "xmlData")).append(mods_el)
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
            },
        )
        ET.SubElement(el, _q(METS, "FLocat"), {"LOCTYPE": "URL", _q(XLINK, "href"): f["name"]})
    smap = ET.SubElement(root, _q(METS, "structMap"), {"TYPE": "physical"})
    top = ET.SubElement(
        smap, _q(METS, "div"), {"TYPE": "Object", "LABEL": label or object_id, "DMDID": "DMD1"}
    )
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
    return (v or "").replace("|", ";").replace("\n", " ").strip()


def _first(row: dict, sheet: csvio.Sheet, names) -> str:
    """The first non-empty cell among column names (one, or a list), where a name may be a
    pattern like "Name.*"."""
    if not names:
        return ""
    headers = []
    for name in [names] if isinstance(names, str) else names:
        headers += sheet.matching(name) if "*" in name else [sheet.column(name)]
    return next((row[h].strip() for h in headers if h and (row.get(h) or "").strip()), "")


def run(root, metadata, map_path, out, inventory=None, base_url=None, log=print) -> dict:
    root, out = Path(root).resolve(), Path(out)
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
    if not base_url:
        base_url = "https://example.org/packages/"
        log(
            "No --base-url: the batch manifest uses https://example.org/packages/; put the "
            "packages where the repository can fetch them and run again with their address."
        )
    base_url = base_url.rstrip("/") + "/"
    out.mkdir(parents=True, exist_ok=True)
    report, manifest = [], []
    m = cfg.get("manifest") or {}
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
        files = []
        for p in paths if not problem else []:
            rel = p.relative_to(root).as_posix()
            inv = known.get(rel, {})
            st = p.stat()
            files.append(
                {
                    "path": p,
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
        if problem:
            report.append({**rec, "problem": problem})
            log(f"skip  {rec['object_id'] or f'row {line}'}: {problem}")
            continue
        identifier = oid or local
        folder = safe_name(identifier)
        mods_el = mods(row, cfg.get("mods", []), sheet)
        zip_path = out / f"{folder}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            z.writestr(f"{folder}/mets.xml", mets(identifier, title, mods_el, files))
            z.writestr(f"{folder}/mods.xml", _xml(mods_el))
            z.writestr(
                f"{folder}/checksums.sha256",
                "".join(f"{f['sha256']}  {f['name']}\n" for f in files),
            )
            for f in files:
                z.write(f["path"], f"{folder}/{f['name']}")
        md5 = _hash(zip_path, "md5")
        size = zip_path.stat().st_size
        report.append(
            {**rec, "package": zip_path.name, "files": len(files), "size": size, "md5": md5}
        )
        manifest.append(
            " | ".join(
                [
                    base_url + zip_path.name,
                    "md5",
                    md5,
                    str(size),
                    "",
                    zip_path.name,
                    identifier if identifier.lower().startswith("ark:") else "",
                    local if identifier.lower().startswith("ark:") else identifier,
                    _cell(_first(row, sheet, m.get("creator"))),
                    _cell(title),
                    _cell(_first(row, sheet, m.get("date"))),
                ]
            )
        )
        log(f"made  {zip_path.name}: {len(files)} file{'s' if len(files) != 1 else ''}")
    (out / "batch-manifest.checkm").write_text(
        "#%checkm_0.7\n"
        f"#%profile | {BATCH_PROFILE}\n"
        "#%prefix | mrt: | http://merritt.cdlib.org/terms#\n"
        "#%prefix | nfo: | http://www.semanticdesktop.org/ontologies/2007/03/22/nfo#\n"
        "#%fields | nfo:fileUrl | nfo:hashAlgorithm | nfo:hashValue | nfo:fileSize | "
        "nfo:fileLastModified | nfo:fileName | mrt:primaryIdentifier | mrt:localIdentifier | "
        "mrt:creator | mrt:title | mrt:date\n" + "".join(f"{x}\n" for x in manifest) + "#%eof\n",
        encoding="utf-8",
    )
    csvio.write(out / "packages.csv", report, REPORT_FIELDS)
    made = sum(1 for r in report if r.get("package"))
    log(
        f"{made} package{'s' if made != 1 else ''} made, {len(report) - made} with problems; "
        f"see {out / 'packages.csv'}"
    )
    return {"made": made, "problems": len(report) - made}
