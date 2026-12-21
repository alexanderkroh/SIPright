# match

**What it does.** Compares an inventory with a metadata spreadsheet, both ways round, and
writes `orphans.csv`. Nothing is changed.

Each row's `evidence` is what the finding is about, as JSON: the object (its identifier, as
packaging gives it, and the names in its row), the finding (without its row number, since
rows move), and the files concerned with the
SHA-256 the inventory recorded. A decision about the finding is bound to it (see
[resolutions](resolutions.md)).

```sh
sipright match inventory.csv --metadata sheet.xlsx --map profiles/meap/map.yaml -o orphans.csv
sipright match inventory.csv --metadata sheet.csv --column "File Name" -o orphans.csv \
    [--ignore-extension] [--kind image --kind audio]
```

| `status` | Means |
| --- | --- |
| `no metadata` | A file on disk that no row accounts for: undescribed, misnamed, or extra |
| `no file` | A name in the sheet with no file: missing, misnamed, or never made |
| `same name twice` | Two files in different folders share a name, so a row can't say which it means |
| `file count` | The sheet's number of files for an object doesn't agree with what's on disk |
| `numbering` | A multi-page object's page numbers have a gap, a repeat, mixed widths, or (if the map asks) no leading zero |
| `object folder` | A multi-page object has a folder to itself, but the folder isn't named for it |

**How a row names its files.** A cell can hold:
- an exact file name (`meap1234_ph_0001.tif`), for a simple object;
- several names separated by `|`;
- an object name with no extension (`meap1234_bk_044`), standing for every file named after
  it with a sequence number (`meap1234_bk_044_0001.tif`, `_0002.tif` ...), for a multi-page
  object, as the MEAP template asks.

Files are matched by name, ignoring folders and case. A lone `-` (a template's placeholder)
counts as empty.

**`--map` or `--column`.** A column map ([example](../profiles/meap/map.yaml)) gives the file
column, the file-count column (`count`), companion extensions (`companions`: a row naming
`reel.mp4` also accounts for `reel.avi`), and the page-number rules (`sequence`). With just
`--column`, objects still resolve, but there's no count to compare.

**Things to know.**
- The sheet can be CSV or Excel (`.xlsx`, with openpyxl installed; `sheet:` in the map names
  the tab). The header row is found by looking for the file column, so a row of section
  labels above it (as in MEAP's template) is fine; `header_row:` in the map says exactly.
- Column names are compared without regard to case, spacing or a `*` marking them required.
- `--ignore-extension` matches `MEAP001_0001` to `MEAP001_0001.tif`, for sheets that name
  every file without its extension.
- `--kind` limits the comparison, for example to images when the sheet only describes images.
- Row numbers are the spreadsheet's own, so they match what you see when you open it.
