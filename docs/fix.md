# fix

**What it does.** Works out fixes for what `check` found, makes the ones you approve, and
records every change. Some problems can be fixed safely by a program, some could be if a
tool were installed, and some only a person can fix. `fix` sorts them into those three.

```sh
backlog-kit fix FOLDER --inventory inventory.csv --spec spec.yaml \
    [--metadata sheet.xlsx --map map.yaml] -o fixes.csv
# put yes in the approve column of the fixes you want, then:
backlog-kit fix FOLDER --apply fixes.csv [--metadata sheet.xlsx --map map.yaml]        # a dry run
backlog-kit fix FOLDER --apply fixes.csv [--metadata sheet.xlsx --map map.yaml] --do   # make them
```

In the app, the same thing is the **Fixes** tab: Find fixes, untick any you don't want,
Apply. The batch is checked again afterwards, and the changes are listed under **History**.

![The Fixes tab: seven fixes ready to approve, each with a box to tick, and below them what to do by hand](images/fixes.png)

## What it can fix

These change no file's contents, or can prove they haven't:

| Fix | When | How it's checked |
| --- | --- | --- |
| Set aside | Clutter (`.DS_Store`, `Thumbs.db` ...), and the extra copies of duplicate files | The file arrives in `_removed/`, unchanged |
| Rename | A name breaking the naming rules: made lowercase, with underscores for anything else, accents dropped; a multi-page object's page numbers padded with zeros (`_1` to `_001`) | The same file, the same size, under the new name |
| Move | A file filed in another object's folder, moved up beside it | The same file, the same size, in its new place |
| Rewrap | FFV1 video in a `.mov` or `.avi`, where the spec accepts FFV1 only in `.mkv` | Every video and sound packet of the new `.mkv` is identical to the original's (FFmpeg's framemd5, stream by stream) |

Renames aren't proposed when they'd clash with a name already there, or when a multi-page
object's numbers have gaps or repeats (a person has to say which page is which). Those are
listed to do by hand.

## What it won't fix

Some "fixes" would make a file pass the check without making it right, so the app has no
button for them, and says what to do instead:

- **A low-resolution scan** enlarged to 400 dpi adds size, not detail: scan it again.
- **A JPEG** converted to TIFF doesn't recover what the compression lost: make it again.
- **Sound** resampled to 96 kHz or 24-bit adds no detail: transfer it again.
- **A missing colour profile** can't be guessed: assign the one the scanner used.
- **Folders, access copies, Broadcast WAV descriptions:** what to do, and with which tool.

**Replace with**, on a by-hand problem with a file's content (resolution, format, profile,
sound), brings in a new file: the rescan or new transfer, wherever it is. You give the name it
should have in the batch, what was done (scanned or transferred again, edited, converted), a
sentence on how, and the equipment or software. The original goes to `_removed/`, the new file
is copied in and checked against its source, the batch is checked again, and both are
recorded: the original set aside (by the app) and the new file (as you reported it). A new name
is corrected in the copy of the metadata sheet. See [baseline](baseline.md) for recording
changes made outside the app.

When a fix is possible but its tool isn't installed (FFmpeg, for a rewrap), the fix is
listed as needing a tool, with the exact command to run and how to install the tool.

## How it's careful

- **Only what you approve.** Rows with `yes` in `approve` (or the ticked ones, in the app).
  Without `--do`, it only says what it would do.
- **Only the file the inventory saw.** Each file's SHA-256 is compared with the inventory's
  first; a file that's changed since is left alone, and the failure recorded.
- **Nothing overwritten, nothing deleted.** A file that's replaced (the `.mov` after its
  `.mkv` is proven) or set aside goes to `_removed/` at the top of the batch, keeping its
  path. `inventory`, `check` and `package` leave that folder out. Emptying it is up to you.
- **The sheet follows the files.** Renamed files are corrected in a copy of the metadata
  sheet (`sheet.corrected.csv` or `.xlsx`, in the results folder), including a multi-page
  object's name if its files' names changed. The original sheet isn't touched.
- **Renames that only change case** (`A.TIF` to `a.tif`) work on Mac and Windows drives,
  which treat those as the same name.

## The history

Every change, and every failed attempt, is appended to `history.csv` (beside the fixes CSV,
or in the app's results folder) as a PREMIS event:

| Column | |
| --- | --- |
| `event` | a UUID |
| `when` | UTC |
| `type` | PREMIS event type: filename change, migration, quarantine, metadata modification |
| `path`, `new_path` | the file before and after |
| `sha256`, `new_sha256` | its checksum before and after |
| `program` | what made the change (backlog-kit, or FFmpeg with its version) |
| `approved_by` | the person who approved it (the computer's user name) |
| `outcome`, `detail` | success or failure, and how it was checked |
| `basis` | how it's known: `verified` (made and checked by backlog-kit), `reported` (a person said what they did), `observed` (seen, not described) |

`package` writes each object's events into its METS, as PREMIS 3 events in `digiprovMD`
sections linked from the files they concern, following a file back through its earlier
names (a rewrapped `.mkv` carries its migration and its original's quarantine). So the
history goes with the object into the repository.
