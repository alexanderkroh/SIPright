# SIPright

Get digitization batches ready for repository ingest. A SIP, in preservation terms, is a Submission Information
Package: what a producer hands a repository. SIPright helps get it right before it goes:
it checks a batch against your policy (a profile: MEAP's and FADGI's come with it), fixes
what can be fixed with your approval, records every change, and packages the batch for
ingest.

It was written for digitization programs whose batches arrive in shared storage faster than
anyone can review them, and for the people preparing those batches. Formerly backlog-kit.

Each step reads and writes a CSV you can open in a spreadsheet. So a person looks at every
result, and makes every decision, before the next step acts on it. Nothing is changed
without asking twice.

| Step | What it does | Writes |
| --- | --- | --- |
| `inventory` | Every file: path, size, date, SHA-256 (and MD5), format, and the properties a spec cares about (resolution, bit depth, colour profile, pyramid TIFFs, codec, pixel format, sample rate, bit rate, Broadcast WAV or not) | `inventory.csv` |
| `check` | The inventory against a spec, such as [profiles/meap/spec.yaml](profiles/meap/spec.yaml): wrong formats, low resolution, missing colour profiles, compressed "preservation" files, missing access copies, clutter, file and folder names, folders nested too deep | `issues.csv` |
| `dupes` | Files with identical contents, grouped, with a suggestion of which copy to keep | `duplicates.csv` |
| `match` | The inventory against a metadata spreadsheet (CSV or Excel): files no row describes, rows whose files aren't there, file counts that don't agree, multi-page objects with missing or badly numbered pages | `orphans.csv` |
| `apply` | Carries out decisions someone wrote in a CSV (remove, move, rename): a dry run unless you say `--do`; removals go to a quarantine folder; every action logged | a log CSV |
| `fix` | Fixes for what `check` found: renames, clutter and copies set aside, misfiled files moved, FFV1 rewrapped into `.mkv`, each verified; what needs a tool, with the command; and what only a person should do. Every change recorded as a PREMIS event | `fixes.csv`, `history.csv` |
| `baseline` | The state a batch started from, and every change since: changed, renamed, removed or added, each matched to the history (made by the app, described by a person, or not yet recorded); a full re-read catches silent corruption | `baseline.csv`, `changes.csv` |
| `profile` | A policy, bundled: the spec, the column map and what the policy is, chosen once per batch and pinned to it, so a batch is always held to the rules it started with; changing them is deliberate and recorded | `profile/` |
| `package` | Objects for the Merritt repository: each with its files, METS (identifier, MIME types, checksums, order), MODS from the spreadsheet and Merritt's `mrt-erc.txt`, as zips or as object manifests Merritt checks file by file, plus batch manifests within Merritt's limits. Or, with `--as archivematica`, each object as an Archivematica standard transfer: Dublin Core, a checksum file it verifies, and the history as PREMIS events it imports | `packages/` |
| `app` | All of the steps from a page in your browser, running on your own computer | the same files |

## Install

Python 3.10 or newer:

```sh
python3 -m pip install sipright          # or, from a copy of this folder: pip install .
sipright --help
```

Optional, and better with them: [Siegfried](https://github.com/richardlehane/siegfried) (`sf`)
identifies formats against PRONOM; without it, formats are recognised from their first bytes.
FFmpeg's `ffprobe` reads audio and video properties; without it they're left blank.

## In your browser

```sh
sipright app
```

opens a page, running on your own computer, that takes a curator through a submission from
receipt to packaging: its producer and standard, what's wrong and who resolves it (the
producer, a safe fix, or a curatorial decision), the request to the producer, replacements as
they arrive, every change since the submission's baseline, and packaging each digital object
for Merritt or Archivematica once its issues are closed. It writes the same files as the
commands below, so the two can be used together. Nothing leaves your computer, and nothing in
the submission is changed unless you approve a fix or record a replacement. See
[docs/app.md](docs/app.md), [docs/resolutions.md](docs/resolutions.md) and
[docs/profiles.md](docs/profiles.md).

![A submission in the app: where it stands, with its issues, request to the producer, integrity, digital objects and standard](docs/images/app.png)

## Policy profiles

The rules a batch is checked against are a **profile**: a folder with the spec (what the files
should be), the column map (which column of the sheet says what) and a note of what the
policy is and its version. SIPright comes with two: one written from the Modern
Endangered Archives Program's guides, and one from FADGI's Technical Guidelines at three
stars, which checks each image against the rules for what was scanned (a book page, a
print, a negative), worked out from the metadata sheet or the file's name. Duplicate one to
make your own, or write one for your own policy.

The first check pins the profile to the batch: a copy goes beside the results, and every
later step uses it. Edit the profile and the batch keeps the rules it started with, until
you move it to the new version, with a reason that goes into the history and into each
package's METS. See [docs/profiles.md](docs/profiles.md).

## A first pass over a folder

```sh
sipright inventory "/Volumes/Projects/Batch 07" -o batch07/inventory.csv --md5
sipright check batch07/inventory.csv --spec profiles/meap/spec.yaml -o batch07/issues.csv
sipright dupes batch07/inventory.csv -o batch07/duplicates.csv
sipright match batch07/inventory.csv --metadata "Batch 07 metadata.xlsx" \
    --map profiles/meap/map.yaml -o batch07/orphans.csv
```

Then open the CSVs. `check` prints a summary by rule, which is usually where the story is:
one camera left at 300 dpi, one batch exported as JPEG, every WAV missing its Broadcast WAV
chunk.

To weed duplicates: open `duplicates.csv`, write `keep` or `remove` in the `action` column
(the `suggested` column is a starting point, not a decision), save, and:

```sh
sipright apply "/Volumes/Projects/Batch 07" batch07/duplicates.csv        # what would happen
sipright apply "/Volumes/Projects/Batch 07" batch07/duplicates.csv --do   # do it
```

Removed files go to `_removed/` in the folder, keeping their paths, so the decision can be
checked and undone. When everyone agrees, delete `_removed/` (or run with `--delete` next
time). `apply` refuses to remove every copy of a duplicate group, to touch a file whose
contents changed since the inventory, or to reach outside the folder.

The next inventory is fast: `--previous batch07/inventory.csv` reuses the checksums of every
file whose size and date haven't changed.

## Outstanding issues, and who resolves them

Once a submission is checked, `outstanding` groups what was found into issues (one rule,
every file it applies to) and gives each one way to be resolved: a **request to the content
producer**, when only they can supply a better file; a **safe fix**; or a **curatorial
decision**, with a recommended option.

```sh
sipright producer add ucla-meap --name "UCLA MEAP" --contact meap@example.org   # once
sipright check batch07/inventory.csv --profile meap -o batch07/issues.csv --producer ucla-meap
sipright fix "/Volumes/Projects/Batch 07" --inventory batch07/inventory.csv --profile meap
sipright outstanding batch07                                  # writes batch07/outstanding.csv
sipright request batch07                                      # drafts batch07/request.md
sipright request batch07 --sent --remind-on 2027-01-15        # once you've sent it
sipright decide duplicate-1 --dir batch07 --recommended
sipright decide image-dpi --dir batch07 --accept --reason "the only copy that survives"
```

While an issue is open, `package` holds the digital objects it touches and packages the
rest. Every decision, with who and why, is kept in `decisions.csv`. See
[docs/resolutions.md](docs/resolutions.md) and [docs/producers.md](docs/producers.md).

## Packaging for a repository

```sh
sipright package "/Volumes/Projects/Batch 07" --metadata "Batch 07 metadata.xlsx" \
    --map profiles/meap/map.yaml --inventory batch07/inventory.csv \
    --base-url https://files.example.org/batch07/ -o batch07/packages
```

Each metadata row becomes an object holding:
- the object's files: the ones its row names, every page of a multi-page object named by
  object name, and any companion files (a film's preservation file beside its `.mp4`)
- `mets.xml`: the object's identifier as OBJID, each file with its MIME type, size and MD5, a
  structural map in order, and the descriptive metadata as MODS
- `mods.xml`
- `mrt-erc.txt`: Merritt's who/what/when/where, which makes the object findable in Merritt
  and lets a corrected package come in as a new version of the same object

By default each object is a zip (`IDENTIFIER.zip`, files at its root, with `checksums.sha256`).
With `--as manifests` each is a folder plus an object manifest listing every file's SHA-256,
so Merritt verifies each file as it ingests it. Either way `batch-manifest.checkm` lists
them all with URLs, checksums, sizes and the who/what/when, split into parts if it would pass
Merritt's 5 MB limit. `packages.csv` reports every row, including the ones that couldn't be
packaged and why: no identifier, a file that isn't there, fewer files than the sheet's file
count says, or an identifier used twice. See [docs/package.md](docs/package.md).

For Archivematica, `--as archivematica` makes each object a standard transfer, ready to start
as it is: its files, `metadata/metadata.csv` (the MODS as Dublin Core), a `checksum.sha256`
Archivematica checks every file against, and the batch's history as PREMIS events
(`premis.xml`) that Archivematica adds to each file's own history in the AIP:

```sh
sipright package "/Volumes/Projects/Batch 07" --metadata "Batch 07 metadata.xlsx" \
    --map profiles/meap/map.yaml --inventory batch07/inventory.csv \
    --as archivematica -o batch07/transfers
```

Which column goes where is set in a map ([profiles/meap/map.yaml](profiles/meap/map.yaml)),
so a different metadata template needs a different map, not different code. Column names are
found whatever their case or spacing, and the header row is found even under a row of
section labels, as in MEAP's template.

The packaging follows Merritt's user documentation and, where that's silent, its ingest code
(CDLUC3/mrt-ingest): how zips are unpacked, and how `mrt-erc.txt` is read. The tests check
every manifest against the rules Merritt's own manifest validator applies, and the METS
against the METS schema. The MODS isn't schema-validated here.

## Principles

- **People decide; scripts repeat.** Every destructive step reads a decision someone wrote,
  shows what it would do, and logs what it did.
- **CSV in, CSV out.** Every result opens in a spreadsheet, can be sorted, annotated and
  shared, and is the record of what was found.
- **Specs and mappings are data.** When the digitization guidelines change, edit the YAML,
  not the code.
- **Small and standard.** Python and two widely used libraries (PyYAML, Pillow); openpyxl to
  read Excel sheets (`pip install "sipright[excel]"`), and Siegfried and FFmpeg if you
  have them.
- **Written for the next person.** Each step has a page in [docs/](docs/) saying what it does,
  what to check, and what can go wrong.

## Tests

```sh
pip install ".[dev]"
pytest
```

The tests build a small, deliberately untidy batch shaped like a MEAP delivery: good and bad
TIFFs (one a pyramid), multi-page books with a missing page, unpadded page numbers and a
misnamed folder, a Broadcast WAV and a plain WAV, an uncompressed video and an FFV1 one with
their access copies, an FFV1 video in the wrong wrapper with none, a duplicate, clutter, bad
names, a folder nested too deep, and a metadata sheet laid out like MEAP's template (as CSV
and as Excel) with a row whose file was never scanned. Each step is run against it.

## Status

Version 0.7, a working sample. The built-in profile, `profiles/meap/`, is an example written from the Modern Endangered Archives Program's guides for grantees (the
Digital Projects Guide, the print/image, audio and video digitization guides, the Metadata
Handbook and the Metadata Template) and the Merritt repository's guidelines for digital
objects. It is not an official file of either, and both programs update their guidance:
check it against the current versions before relying on it. Each file says which
documents it follows, and notes what it can't check.

## Contributing

Start with the [shared workflow](AGENTS.md) and [engineering guide](docs/engineering.md).
The [roadmap](docs/roadmap.md) describes project direction. See the
[issue queue](https://github.com/alexanderkroh/SIPright/issues) for current work.

## Credits

Alex Kroh conceived and directs SIPright, drawing on his work in audiovisual
digitization and preservation. He sets its purpose and audience, tests it and
decides what is merged. Claude (Anthropic) writes most of the code, tests and
documentation. ChatGPT (OpenAI) helps scope issues, review designs and
independently test proposed changes. The [design history](docs/provenance.md)
records how these decisions were made.

MIT licensed.
