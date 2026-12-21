# apply

**What it does.** Carries out the decisions someone wrote in a CSV. It's the only step that
changes files, so it's the most careful.

```sh
sipright apply FOLDER decisions.csv          # a dry run: what would happen
sipright apply FOLDER decisions.csv --do     # do it
```

**The CSV** needs `path` and `action` columns (`duplicates.csv` after review has them):

| `action` | Does |
| --- | --- |
| `keep` or blank | Nothing |
| `remove` | Moves the file to `_removed/` in the folder, keeping its path; deletes it outright only with `--delete` |
| `move` | Moves it to `target` (a path inside the folder) |
| `rename` | Renames it to `target` (a new name in the same folder, or a path) |

**Safeguards.**
- Without `--do`, it only reports, by the same checks a real run makes.
- A copy in a duplicate group is removed only while another copy is verified to survive
  (below).
- If the CSV has a `sha256` column, a file whose contents no longer match is skipped.
- It won't overwrite anything.
- Paths with `..`, and absolute paths, are refused.

## Removing duplicates

Rows that share a `group` are copies of one file (`duplicates.csv` groups them, with each
copy's SHA-256). A `remove` in a group is done only if, at that moment, another copy is
verified to survive. The survivor must be:

- **another row in the group that keeps its copy**: `keep`, a blank action, or a `move` or
  `rename`. An unknown action doesn't keep anything. A row vouches for the file that was at
  its path when the sheet was read, followed wherever any row of the sheet moves it; a path
  that was empty then vouches for nothing, whatever arrives there later;
- **a different file**: not the one being removed under another name. A hard link, or on a
  case-insensitive disk (the Mac's default) the same name in other capitals, is the same
  file, and a path listed twice is one file;
- **a real file in the collection**, where it ends up: not a link, not reached through a
  link that leads outside the folder, and not in `_removed/`. It's judged by where it ends
  up, not where it starts: a keeper moved into either can't vouch, and one moved out of
  `_removed/` into the collection can, in the preview as in the run;
- **not being removed itself** by any row of the sheet, grouped or not, by any path that
  leads to it, through a linked folder or in other capitals;
- **read just now and found to have the group's SHA-256.**

The copy being removed is checked first: it must be the file that was there when the sheet
was read (not another one put in its place since) and still have the group's SHA-256. Then
its survivor is read, and both are checked again (identity, size, date and change time)
immediately before the removal. If anything is missing, changed, unreadable or uncertain,
the copy stays, the log says why, and the run goes on with the next.

A group is left alone, and the log says why, if its rows don't agree on one SHA-256: one
missing, one that isn't a SHA-256, or two different ones. Other groups go ahead.

**The order things are done in.** In a sheet with removals in duplicate groups, every
`move` and `rename` is done first, in the sheet's order, then everything else, in the
sheet's order, so a copy that's moved vouches from where it went whichever row comes first.
Paths are compared by where they lead (through linked folders, and in other capitals, since
on the Mac's disks those are one name), and only ever to refuse. So that nothing depends on
the order rows happen to come in, these aren't done, in the preview or the run, and the
log says why for each:

- a move onto a path the sheet removes, and that removal: moved first, it would find the
  path taken, and the removal would then leave it empty;
- a move of a file the sheet also removes, and that removal;
- a move into or out of a path another move in the sheet also uses (moving `a` to `b` and
  `b` to `c`, say): what it finds would depend on the other;
- a removal by a path that leads outside the collection through a link;
- a move into a folder that's there but isn't a folder (a file of that name);
- two actions where one's file is the other's, or one's file is a folder on the way to the
  other's: a move to `kept` and another to `kept/sub`, or a move out of `_removed/b.tif`
  when removing `b.tif` would quarantine it there. Two moves into the same new folder are
  fine: making that folder changes nothing for either.

**One plan, decided first.** All of this is decided once, from the files as they are
before anything is touched, and the same way for a preview and a run: which moves and
removals may happen (a removal's quarantine slot must be free, a move's destination
empty), where each file the sheet names will end up, and which copies may vouch for each
removal. The run then does only what that plan allows, checked against the files as they
are at that moment, which can only take things away. Every action must still find the
file that was there when the sheet was read, and a keeper must be where the plan put it:
if its move fails in the run (a disk error, a file changed since), it can't vouch until
the sheet is previewed again. So, with the same sheet, files and `--delete`, **a run never
removes anything its preview didn't show it would.** A sheet with no grouped removals runs in its own row order, as it always has.

That is a change for one kind of sheet: one that removes a file and then, in a later row,
moves another file onto its path, when the sheet also removes a duplicate. Before, the
removal ran first and freed the path for the move; now both are skipped, and nothing is
lost. A rename that only changes capitals is skipped in such a sheet too, since it moves
into a path it also comes from.

**What it costs.** Each removal reads two files whole: the copy, then its survivor. A
group of three hour-long video files, keeping one, reads about four of them. Nothing is
carried over from a dry run: the run reads everything again.

A file's `path` is read exactly as the sheet gives it: a space at the start or end of a name
is part of it, as in the inventory. A `target` is trimmed of spaces at either end, as it
always has been, so a move or rename can't make a name that begins or ends with one.

**What it can't promise.** Between the last check and the removal there is a moment in
which another program could still change or delete the survivor. Run `apply` on a batch
no one else is working on.

**The log.** Every action is written to a log CSV next to the decisions file, with when it
happened, what was done, where the file went, and why anything was skipped. Keep it with
the inventory: together they show what was there and what was done.
