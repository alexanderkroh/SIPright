# backlog-kit

Small, documented scripts for getting a digital backlog under control: a shared drive or
storage folder of digitized and born-digital files that has grown faster than anyone could
document it.

Each step reads and writes a CSV you can open in a spreadsheet. So a person looks at every
result, and makes every decision, before the next step acts on it. Nothing is changed
without asking twice.

| Step | What it does | Writes |
| --- | --- | --- |
| `inventory` | Every file: path, size, date, SHA-256 (and MD5), format, and the properties a spec cares about (resolution, colour profile, codec, sample rate, Broadcast WAV or not) | `inventory.csv` |
| `check` | The inventory against a spec, such as [specs/meap-example.yaml](specs/meap-example.yaml): wrong formats, low resolution, missing colour profiles, compressed "preservation" files, missing access copies, clutter, awkward names | `issues.csv` |
| `dupes` | Files with identical contents, grouped, with a suggestion of which copy to keep | `duplicates.csv` |
| `match` | The inventory against a metadata spreadsheet: files no row describes, rows whose file isn't there | `orphans.csv` |
| `apply` | Carries out decisions someone wrote in a CSV (remove, move, rename): a dry run unless you say `--do`; removals go to a quarantine folder; every action logged | a log CSV |
| `package` | One zip per object, with its files, METS (identifier, MIME types, checksums, order), MODS from the spreadsheet, and checksums, plus a batch manifest for submitting them, in the shape the Merritt repository describes | `packages/` |

## Install

Python 3.10 or newer:

```sh
python3 -m pip install backlog-kit          # or, from a copy of this folder: pip install .
backlog-kit --help
```

Optional, and better with them: [Siegfried](https://github.com/richardlehane/siegfried) (`sf`)
identifies formats against PRONOM; without it, formats are recognised from their first bytes.
FFmpeg's `ffprobe` reads audio and video properties; without it they're left blank.

## A first pass over a folder

```sh
backlog-kit inventory "/Volumes/Projects/Batch 07" -o batch07/inventory.csv --md5
backlog-kit check batch07/inventory.csv --spec specs/meap-example.yaml -o batch07/issues.csv
backlog-kit dupes batch07/inventory.csv -o batch07/duplicates.csv
backlog-kit match batch07/inventory.csv --metadata "Batch 07 metadata.csv" \
    --column "File Name" -o batch07/orphans.csv
```

Then open the CSVs. `check` prints a summary by rule, which is usually where the story is:
one camera left at 300 dpi, one batch exported as JPEG, every WAV missing its Broadcast WAV
chunk.

To weed duplicates: open `duplicates.csv`, write `keep` or `remove` in the `action` column
(the `suggested` column is a starting point, not a decision), save, and:

```sh
backlog-kit apply "/Volumes/Projects/Batch 07" batch07/duplicates.csv        # what would happen
backlog-kit apply "/Volumes/Projects/Batch 07" batch07/duplicates.csv --do   # do it
```

Removed files go to `_removed/` in the folder, keeping their paths, so the decision can be
checked and undone. When everyone agrees, delete `_removed/` (or run with `--delete` next
time). `apply` refuses to remove every copy of a duplicate group, to touch a file whose
contents changed since the inventory, or to reach outside the folder.

The next inventory is fast: `--previous batch07/inventory.csv` reuses the checksums of every
file whose size and date haven't changed.

## Packaging for a repository

```sh
backlog-kit package "/Volumes/Projects/Batch 07" --metadata "Batch 07 metadata.csv" \
    --map maps/ucla-example.yaml --inventory batch07/inventory.csv \
    --base-url https://files.example.org/batch07/ -o batch07/packages
```

Each metadata row becomes `IDENTIFIER.zip`, holding:
- the object's files
- `mets.xml`: the object's ARK (or local id) as OBJID, each file with its MIME type, size and
  MD5, a structural map in order, and the descriptive metadata as MODS
- `mods.xml`
- `checksums.sha256`

`batch-manifest.checkm` lists every package with its URL, MD5, size, identifiers and the
who/what/when the Merritt repository asks for. `packages.csv` reports every row, including
the ones that couldn't be packaged and why: no identifier, or a file that isn't there.

Which column goes where is set in a map ([maps/ucla-example.yaml](maps/ucla-example.yaml)),
so a different metadata template needs a different map, not different code.

Check two things with your repository before submitting:
- The batch manifest's profile line follows Merritt's checkm manifest format as CDL publishes
  it; confirm the batch profile with them.
- The tests validate the METS against the METS schema. The MODS isn't schema-validated here.

## Principles

- **People decide; scripts repeat.** Every destructive step reads a decision someone wrote,
  shows what it would do, and logs what it did.
- **CSV in, CSV out.** Every result opens in a spreadsheet, can be sorted, annotated and
  shared, and is the record of what was found.
- **Specs and mappings are data.** When the digitization guidelines change, edit the YAML,
  not the code.
- **Small and standard.** Python and two widely used libraries (PyYAML, Pillow); Siegfried and
  FFmpeg if you have them.
- **Written for the next person.** Each step has a page in [docs/](docs/) saying what it does,
  what to check, and what can go wrong.

## Tests

```sh
pip install ".[dev]"
pytest
```

The tests build a small, deliberately untidy delivery: good and bad TIFFs, a Broadcast WAV
and a plain WAV, an uncompressed video with its access copy, a lossless video without one, a
duplicate, clutter, a name with a space, and a metadata sheet with a row whose file was never
scanned. Each step is run against it.

## Status

Version 0.1, a working sample. `specs/meap-example.yaml` and `maps/ucla-example.yaml` are
examples written from public documentation: the Modern Endangered Archives Program's
digitization guidance and the Merritt repository's guidelines for digital objects. They are
not official files of either. Check them against the current versions before relying on them.

MIT licensed.
