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
  `rename` (vouching from where it went). An unknown action doesn't keep anything;
- **a different file**: not the one being removed under another name. A hard link, or on a
  case-insensitive disk (the Mac's default) the same name in other capitals, is the same
  file, and a path listed twice is one file;
- **a real file in the collection**: not a link, not reached through a link that leads
  outside the folder, and not in `_removed/`;
- **not being removed itself** by any row of the sheet, grouped or not;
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
A move onto a path the sheet removes would then find it taken, and the removal would leave
it empty, so neither is done, and the log says so for both. A sheet with no grouped
removals runs in its own row order, as it always has. That is a change for one kind of
sheet: one that removes a duplicate and, in an earlier row, moves another file onto its
path. Before, the removal freed the path for the move; now both are skipped, and nothing is
lost.

**What it costs.** Each removal reads two files whole: the copy, then its survivor. A
group of three hour-long video files, keeping one, reads about four of them. Nothing is
carried over from a dry run: the run reads everything again.

**What it can't promise.** Between the last check and the removal there is a moment in
which another program could still change or delete the survivor. Run `apply` on a batch
no one else is working on.

**The log.** Every action is written to a log CSV next to the decisions file, with when it
happened, what was done, where the file went, and why anything was skipped. Keep it with
the inventory: together they show what was there and what was done.
