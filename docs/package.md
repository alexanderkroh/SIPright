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

**Also written:** `packages.csv`, every row, packaged or not, with its checksum, the problem
if it wasn't packaged, a note if it's large, and its `fixity`: how its files' digests are
known (see "What is verified").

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
- With `--inventory`, formats come from the inventory, and its checksums are what each
  file is verified against as it's packaged (below).
- When you submit, Merritt also needs the collection's submission profile (the end of the
  collection's address plus `_content`, such as `merritt_demo_content`). That's given at
  upload, not in these files.

## What is verified

A package says what its files are: their MD5 in the METS, their SHA-256 in
`checksums.sha256`, the object manifest or Archivematica's `checksum.sha256`. So every
payload file is read as it's exported, and those digests are worked out from the bytes that
actually go out, then compared with the inventory's:

- **Zips**: each file is hashed as it's written into the zip, in the same read.
- **Manifests and Archivematica transfers**: each file is placed in the object's folder as
  a hard link, then the placed file is read and hashed. Where a link can't be made (another
  drive), the file is copied instead, and hashed in the same read that copies it. Just
  before the folder is put in place, every placed file is checked again together: its size,
  date, inode and change time must be as they were when it was verified. A linked file is
  the batch's own, so one rewritten while the rest of its object was read (even with its
  date put back, which only the change time shows) stops the object.

An object fails, and isn't packaged, if any of its files:

- **doesn't match the inventory**: its SHA-256 or MD5 differs from the one recorded (a
  rescan saved under the same name and size, with its date put back, is caught here; size
  and date can't show it);
- **changes while it's packaged**: its size, date (to the nanosecond) or inode differs
  between when its object was put together and when its bytes were read; or its change time
  differs between just before and just after the read (any write changes it, even one to a
  part already read with the date put back, and nothing can set it back); or fewer or more
  bytes were read than its size. This is what catches a change when there's no inventory to
  compare with;
- **can't be read**, even to be examined, or **can't be written into the package** (a full
  disk, say): the reason is given, and which it was, the batch's file or the package.

`packages.csv` names the file and the reason. A failed object isn't in the batch manifest,
and the others go ahead. In the app, it isn't marked packaged: it shows *Packaging failed*
with the reason, and the earlier packaging, if there was one, is kept with the failure in
the submission's record as its history.

Each package is built under a temporary name (`.IDENTIFIER.zip.part`, `.IDENTIFIER.part/`,
`.IDENTIFIER.checkm.part`) and put in place only once every file checks out. Putting it in
place is all or nothing: an earlier package is moved aside (`.NAME.old`), the new one moved
in, and the earlier one deleted only once every part is in place. If any step fails, what
was put in place is removed and the earlier package moved back, so a manifest's folder and
its `.checkm` never come from different runs. If moving one back fails too, `packages.csv`
names each backup that's still aside and where it belongs (*put …/.obj1.checkm.old back as
…/obj1.checkm*). Until that's done, packaging the object again is refused rather than
overwriting the backup, which may be the only copy of the earlier package.

So an earlier run's good package of an object that fails now is kept, and `packages.csv`
says what became of it, judged by its own checksums: *unchanged* if its files still match
them. Manifests and transfers share their files with the batch through hard links, so a
file *rewritten in place* (not saved as a new file, as most software saves) changes the
earlier package's copy too; then `packages.csv` names the file that changed and says not to
use that package.

The `fixity` column says how each object's digests are known:

- *verified against the inventory (SHA-256, MD5): 3 files*: the bytes exported match the
  digests recorded when the batch was checked;
- *computed while packaging, no earlier digest to compare: 1 file*: without an inventory, or
  where it has no digest for a file, the digest describes the bytes exported, but nothing
  earlier vouches for them. They're no more than that.

The inventory itself is never changed by packaging. If a file has changed since it, check the
batch again, then package. Check it **reading every file again** (*Read every file again* in
the app): a quick check keeps the checksum of a file whose size and date haven't changed,
which is exactly how a rescan with its date put back gets past it.

**The cost**: every payload byte is read once while packaging. Zips cost what they did
before, since the read that writes a file into the zip also hashes it. Without an inventory,
files are read once rather than twice. Manifests and Archivematica transfers with an
inventory used to read nothing, since their files are links; now they read the whole batch
once. For a 2 TB video batch on a disk that reads 200 MB/s, that's about three hours. When
an object fails and an earlier package of it is a manifest or transfer, that earlier
package's files are read once more to say whether it's still intact.

Change times are kept by the file system, not set by anyone, which is what makes them
trustworthy here; but anything that touches a file's metadata during packaging (an indexer
adding an attribute, a permissions change) changes them too, and stops the object. That
errs on the safe side: package it again.

**Not covered**: once packaged, a manifest's or transfer's files are still the batch's files
(hard links), so a later change to the batch changes the package. Verification here is at
the moment of packaging; keeping packages apart from the batch afterwards is a separate
matter.

## Objects on hold

When the inventory's folder also holds an `outstanding.csv`, every digital object with an
open issue is held: `packages.csv` gives *on hold* and the issues as its problem, and the
other objects are packaged. `--override REASON` packages them anyway and records the
override in `decisions.csv`. See [resolutions](resolutions.md).
