# baseline

**What it does.** Records the state a batch started from, and accounts for every change
since. It answers the question to ask before submitting: what is different from where we
started, and does the history explain every difference?

```sh
backlog-kit baseline set inventory.csv --note "as received from the scanning team"
# ... later, after a new inventory:
backlog-kit baseline compare inventory.csv          # writes changes.csv; exit 1 if any unrecorded
# describe the unrecorded changes in changes.csv's type, description and program columns, then:
backlog-kit baseline record changes.csv
```

The baseline, history and changes live beside the inventory (or in `--dir`). In the app,
all of this is the **Changes** tab, and the first check sets the baseline for you.

![The Changes tab after a rescan, an edit and a rename: all three accounted for](images/changes.png)

## The baseline

`baseline.csv` is a frozen inventory: every file's path, size, SHA-256 and properties.
`baseline.json` says when it was set, by whom, and the note you gave it.

- **The app sets it at the first check,** noted "set automatically at the first check".
  People forget to set one, and a baseline can't be made after the fact.
- **It's never edited.** Setting a new one, after a corrected batch arrives say, needs a
  reason. The old baseline moves to `baselines/`, and the change is recorded.
- **Setting it is in the history:** a PREMIS "message digest calculation" event, with
  `baseline.csv`'s own checksum, so the reference point is documented too.

## Changes, and whether they're accounted for

Comparing an inventory with the baseline finds:

| Change | What the app sees |
| --- | --- |
| Overwritten | A file that now holds another file's contents (one renamed or copied over it), while its own original contents are nowhere in the batch. Listed first, in red, with the original's SHA-256 so it can be found in a backup |
| Removed | A file that's no longer there |
| Changed | The same path with new contents (an edit, a rescan saved over it), and which properties changed (dpi 300 → 600, say) |
| Renamed or moved | A file's contents at a new path and no longer at their own, including onto a name that was taken, and two names swapped |
| Added | A file that wasn't in the baseline |

Changes are followed by contents, not only by names. So renaming `meap1234_ph_0001.tif` to
`meap1234_ph_0005.tif`, when that name was taken (Finder's "Replace"), shows as what it is: the
rename, and `meap1234_ph_0005.tif` overwritten, its original gone.

Each change is then matched to the history since the baseline. A file as it is now is
explained by an event that left it there with that checksum, following renames back. A file
that's gone is explained by an event that took it away (renamed, rewrapped, set aside,
deleted). Each change ends up as one of:

- **Made and checked by the app** (`verified`): a fix the app applied.
- **Described** (`reported`): someone said what they did, and with what.
- **Recorded, not described** (`observed`): saved without a description. The history shows
  that it happened, and that no one explained it.
- **Not recorded** (`unrecorded`): nothing explains it yet. Describe these before submitting.

## Recording what was done by hand

For each unrecorded change you give:
- **what was done,** one of PREMIS's event types: scanned or transferred again (capture),
  edited (modification), converted (migration), normalized, renamed or moved, made new,
  deleted;
- **a sentence** on how;
- **the equipment or software.**

Each becomes an event with two parts kept apart:

> Reported: Rescanned at 600 dpi with an sRGB profile. Observed: the file's contents changed
> (new SHA-256); dpi 300 → 600; checked now: no problems.

That way a later reader can tell what the app verified from what a person said. In the PREMIS
the app writes into METS, the person is the *implementer* and the equipment or software the
*executing program*.

The best way to bring in a rescan is the app's **Replace with** button on a by-hand problem
(see [fix](fix.md)). It keeps the original in `_removed/`, which a file overwritten outside the
app can't do.

## Reading every file again

A quick check (the default) reuses the checksums of files whose size and date haven't changed,
which is what makes checking again fast. But silent corruption, or an edit by a program that
put the date back, changes neither. **Read every file again** (the checkbox under Check batch,
or the button on the Changes tab) reads every file. Do it once before submitting. It's recorded
as a PREMIS "fixity check", and the Changes tab says when it was last done.

## In packages

When the inventory given to `package` has a baseline beside it, `package` writes
`reconciliation.csv` next to the packages (every change since the baseline, and how each is
accounted for) and warns if any aren't recorded. Each object's METS already carries its own
events from the history.
