# package

**What it does.** Builds one zip per object for a preservation repository, from a folder of
files and a metadata spreadsheet with one row per object.

```sh
backlog-kit package FOLDER --metadata sheet.xlsx --map maps/meap-example.yaml \
    [--inventory inventory.csv] [--base-url https://...] -o packages/
```

**Each package** (`IDENTIFIER.zip`, with a folder of the same name inside) holds:
- **the object's files**
- **`mets.xml`**, which binds them:
  - `OBJID`: the object's identifier (an ARK, a local identifier, or, as in the MEAP map,
    the object's name)
  - each file with its MIME type, size, date and MD5
  - a structural map in order: as the spreadsheet lists the files, a multi-page object's
    pages by number, and companion files after the file that brought them
  - the descriptive metadata as MODS
- **`mods.xml`**: the same MODS on its own
- **`checksums.sha256`**: SHA-256 of every file

**Also written:**
- `batch-manifest.checkm`: a checkm manifest listing every package with its URL (from
  `--base-url`), MD5, size, file name, ARK, local identifier, creator, title and date.
- `packages.csv`: every row, packaged or not, with the problem if it wasn't.

**The map** ([example](../maps/meap-example.yaml)) says which columns hold the identifier,
the local identifier, the file names, the number of files, the companion extensions, the
page-number rules, the MODS elements and the manifest's who/what/when. A MODS rule gives a
column (or `columns: "Name.*"` for every matching column, with `role_from_header` taking the
role from `Name.author`) and an element path, and may add `attributes` (on the last element),
`parent_attributes` (on the first), `split` (one element per `|`-separated value), `merge`
(share one parent, so dates and places go in one `originInfo`), `lower` and `values` (to fit
a controlled list, such as MODS's `typeOfResource`). Manifest fields can list several
columns; the first filled in is used.

**Things to know.**
- Files are found by name anywhere in the folder; see [match](match.md) for how a row names
  them. A name found twice is a problem, not a guess.
- An object with fewer or more files than its count (the map's `count`) isn't packaged: a
  page lost on the way is caught here, not after ingest. Page-number gaps are reported by
  `match`; with `sequence: {strict: true}` they stop packaging too.
- With `--inventory`, checksums and formats come from the inventory, so files aren't read
  again for them.
- The shape follows the Merritt repository's guidelines for digital objects (California
  Digital Library). Check the batch manifest profile with your repository before
  submitting.
