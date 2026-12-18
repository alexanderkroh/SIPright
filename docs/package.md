# package

**What it does.** Gets objects ready for the Merritt repository (California Digital Library),
from a folder of files and a metadata spreadsheet with one row per object. It follows
Merritt's documentation and, where that's silent, what Merritt's ingest code does.

```sh
sipright package FOLDER --metadata sheet.xlsx --map profiles/meap/map.yaml \
    [--as zips|manifests] [--inventory inventory.csv] [--base-url https://...] -o packages/
```

**Every object gets:**
- **its files**
- **`mets.xml`**, which binds them:
  - `OBJID`: the object's identifier (an ARK, a local identifier, or, as in the MEAP map,
    the object's name)
  - each file with its MIME type, size, date and MD5
  - a structural map in order: as the spreadsheet lists the files, a multi-page object's
    pages by number, and companion files after the file that brought them
  - the descriptive metadata as MODS
  - what was done to the files: PREMIS 3 events (renames, rewraps, files set aside,
    rescans and edits people described), each linked from the files it concerns, read from
    `history.csv` beside the inventory (or `history=` in Python)

With a [baseline](baseline.md) beside the inventory, `package` also writes
`reconciliation.csv` (every change since the baseline, and how it's accounted for), and warns
if any aren't recorded.
- **`mods.xml`**: the same MODS on its own
- **`mrt-erc.txt`**: Merritt's own who/what/when/where. Merritt preserves METS and MODS but
  doesn't search them; this is what makes the object findable. Its values take precedence
  over the manifest's and the upload form's. `where` is the identifier: a value with `ark:/`
  in it is read as the primary identifier, anything else as the local one. Merritt looks the
  local identifier up before assigning an ARK, so a corrected package with the same identifier
  becomes a **new version** of the object, not a second object. Anything missing is written
  `(:unas)`, unassigned, which Merritt passes over.

## Two ways to send them

**Zips** (`--as zips`, the default): `IDENTIFIER.zip` per object, with a `checksums.sha256`
of its files, and `batch-manifest.checkm` (a batch of containers) listing every zip with its
URL, MD5, size and metadata. The files sit at the zip's root, because Merritt unpacks a zip
exactly as its entries are named: a folder inside would become part of every stored path.

**Object manifests** (`--as manifests`): a folder per object (`IDENTIFIER/`), an object
manifest beside it (`IDENTIFIER.checkm`) listing every file with its URL, SHA-256, size and
MIME type, and `batch-manifest.checkm` (a batch of manifests) listing those with their own
SHA-256. Merritt checks each file against its SHA-256 as it ingests it, so a file damaged on
the way is caught there. With zips, Merritt can only check the zip as a whole. The files
have to be served one by one at `--base-url`. They're hard links to the originals where
possible, so they take no more space; across drives they're copied, and the log says how many.

## For Archivematica

`--as archivematica` makes each object an Archivematica **standard transfer**, a folder you
can start as it is, with nothing to edit first:

```
packages/IDENTIFIER/
  IDENTIFIER/<the object's files>          -> objects/IDENTIFIER/ in the AIP
  metadata/
    metadata.csv                           Dublin Core, for the folder objects/IDENTIFIER
    checksum.sha256                        every file, checked as the transfer starts
    premis.xml                             what was done to the files (only if anything was)
    submissionDocumentation/mets.xml, mods.xml
```

- **`metadata.csv`**: the row's MODS as Dublin Core, after the Library of Congress's MODS to
  Dublin Core mapping: titles to `dc.title`; names to `dc.creator` (no role, or author or
  creator) or `dc.contributor`; the key date to `dc.date`; subjects to `dc.subject`, places
  and periods to `dc.coverage`; genre and resource type to `dc.type`; extent and form to
  `dc.format`; descriptions and notes to `dc.description`; rights to `dc.rights` (with their
  labels); the holding institution and shelf location to `dc.source`; the collection to
  `dc.relation`. The identifier comes first. Archivematica puts it in the AIP's METS as the
  folder's descriptive metadata. The full MODS goes in as submission documentation, so
  nothing is lost in the crosswalk.
- **`checksum.sha256`**: Archivematica's "Verify metadata directory checksums" step checks
  every file against it, so a file damaged between SIPright and Archivematica stops the
  transfer there. It lists exactly the object's files, as that step requires.
- **`premis.xml`**: the [history](fix.md) of the object's files (renames, rewraps, rescans
  people described) as PREMIS 3 events, which Archivematica's "Load PREMIS events from
  metadata/premis.xml" step adds to each file's own history in the AIP, beside its own
  events. That step imports nothing unless everything in the file holds together, so each
  event links only to files in the transfer (a file's earlier name stays in the event's
  detail), and every event has an agent: the program and the person who approved it, or,
  for an event neither was recorded for, SIPright as its recorder. The policy profile's
  pinning concerns the batch, not a file, so it isn't imported; it's in the METS.

Start the transfers as **Standard** transfers. Files are hard links to the originals where
possible, as with manifests. One transfer per object makes one AIP per object, the same unit
as Merritt's; to run many, Archivematica's automation-tools starts each folder in turn.

, every row, packaged or not, with its checksum, the problem
if it wasn't packaged, and a note if it's large.

## Merritt's limits, enforced

- **5 MB a manifest.** A batch manifest that would be bigger is split into
  `batch-manifest-1.checkm`, `-2` ... An object manifest can't be split, so an object whose
  manifest would be over 5 MB isn't packaged that way (package it as a zip).
- **30 GB an object.** Merritt recommends objects under 30 GB for direct upload; larger ones
  are packaged, with a note in `packages.csv` and the log.
- **Unique local identifiers.** Merritt asks for local identifiers unique across all your
  collections, and uses them to find an object again. An identifier used twice in one sheet,
  or two that would make the same package name, stop the second row.
- **Manifest values.** A `|` in a value is written `%7C`, line breaks become spaces, and a
  cell of several names (`Diop, Awa | Ndiaye, Moussa`) becomes one value joined with "; ",
  since Merritt's fields can't repeat. Empty cells after the file name are left off unless a
  later cell has a value, as Merritt's manifest guide asks.
- **Names `package` writes.** An object file called `mets.xml`, `mods.xml`, `mrt-erc.txt` or
  `checksums.sha256` would be overwritten, so the row is refused until it's renamed.

The tests check every manifest they make against the rules Merritt's own manifest validator
applies (CDLUC3/mrt-doc, `manifest/`): the header and end, the profile, the prefixes, the
fields in order, URLs, checksum algorithms and lengths, sizes, ARKs, and unique names of the
right kind.

## The map

The map ([example](../profiles/meap/map.yaml)) says which columns hold the identifier, the
local identifier, the file names, the number of files, the companion extensions, the
page-number rules, the MODS elements and the manifest's who/what/when. A MODS rule gives a
column (or `columns: "Name.*"` for every matching column, with `role_from_header` taking the
role from `Name.author`) and an element path, and may add `attributes` (on the last element),
`parent_attributes` (on the first), `split` (one element per `|`-separated value), `merge`
(share one parent, so dates and places go in one `originInfo`), `lower` and `values` (to fit
a controlled list, such as MODS's `typeOfResource`). Manifest fields can list several
columns; the first filled in is used.

## Things to know

- Files are found by name anywhere in the folder; see [match](match.md) for how a row names
  them. A name found twice is a problem, not a guess.
- An object with fewer or more files than its count (the map's `count`) isn't packaged: a
  page lost on the way is caught here, not after ingest. Page-number gaps are reported by
  `match`; with `sequence: {strict: true}` they stop packaging too.
- With `--inventory`, checksums and formats come from the inventory, so files aren't read
  again for them.
- When you submit, Merritt also needs the collection's submission profile (the end of the
  collection's address plus `_content`, such as `merritt_demo_content`). That's given at
  upload, not in these files.

## Objects on hold

When the inventory's folder also holds an `outstanding.csv`, every digital object with an
open issue is held: `packages.csv` gives *on hold* and the issues as its problem, and the
other objects are packaged. `--override REASON` packages them anyway and records the
override in `decisions.csv`. See [resolutions](resolutions.md).
