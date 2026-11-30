# package

**What it does.** Builds one zip per object for a preservation repository, from a folder of
files and a metadata spreadsheet with one row per object.

```sh
backlog-kit package FOLDER --metadata sheet.csv --map maps/ucla-example.yaml \
    [--inventory inventory.csv] [--base-url https://...] -o packages/
```

**Each package** (`IDENTIFIER.zip`, with a folder of the same name inside) holds:
- **the object's files**
- **`mets.xml`**, which binds them:
  - `OBJID`: the object's ARK, or its local identifier
  - each file with its MIME type, size, date and MD5
  - a structural map in the order the spreadsheet lists the files
  - the descriptive metadata as MODS
- **`mods.xml`**: the same MODS on its own
- **`checksums.sha256`**: SHA-256 of every file

**Also written:**
- `batch-manifest.checkm`: a checkm manifest listing every package with its URL (from
  `--base-url`), MD5, size, file name, ARK, local identifier, creator, title and date.
- `packages.csv`: every row, packaged or not, with the problem if it wasn't.

**The map** ([example](../maps/ucla-example.yaml)) says which columns hold the identifier,
the local identifier, the file names, the MODS elements (an element path, optional
attributes, splitting on `|`, a name role) and the manifest's who/what/when.

**Things to know.**
- Files are found by name anywhere in the folder. A name found twice is a problem, not a
  guess.
- With `--inventory`, checksums and formats come from the inventory, so files aren't read
  again for them.
- The shape follows the Merritt repository's guidelines for digital objects (California
  Digital Library). Check the batch manifest profile with your repository before
  submitting.
