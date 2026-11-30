# match

**What it does.** Compares an inventory with a metadata spreadsheet, both ways round, and
writes `orphans.csv`. Nothing is changed.

```sh
backlog-kit match inventory.csv --metadata sheet.csv --column "File Name" -o orphans.csv \
    [--ignore-extension] [--kind image --kind audio]
```

| `status` | Means |
| --- | --- |
| `no metadata` | A file on disk that no row names: undescribed, misnamed, or extra |
| `no file` | A row naming a file that isn't there: missing, misnamed, or never made |
| `same name twice` | Two files in different folders share a name, so a row can't say which it means |

**Things to know.**
- Files are matched by name, ignoring folders and case. A cell can name several files,
  separated by `|`.
- `--ignore-extension` matches `MEAP001_0001` to `MEAP001_0001.tif`, for sheets that name
  objects, not files.
- `--kind` limits the comparison, for example to images when the sheet only describes images.
- Row numbers count the header as row 1, as a spreadsheet shows them.
