# apply

**What it does.** Carries out the decisions someone wrote in a CSV. It's the only step that
changes files, so it's the most careful.

```sh
backlog-kit apply FOLDER decisions.csv          # a dry run: what would happen
backlog-kit apply FOLDER decisions.csv --do     # do it
```

**The CSV** needs `path` and `action` columns (`duplicates.csv` after review has them):

| `action` | Does |
| --- | --- |
| `keep` or blank | Nothing |
| `remove` | Moves the file to `_removed/` in the folder, keeping its path; deletes it outright only with `--delete` |
| `move` | Moves it to `target` (a path inside the folder) |
| `rename` | Renames it to `target` (a new name in the same folder, or a path) |

**Safeguards.**
- Without `--do`, it only reports.
- It won't remove every copy in a duplicate group.
- If the CSV has a `sha256` column, a file whose contents no longer match is skipped.
- It won't overwrite anything.
- Paths with `..`, and absolute paths, are refused.

**The log.** Every action is written to a log CSV next to the decisions file, with when it
happened, what was done, where the file went, and why anything was skipped. Keep it with
the inventory: together they show what was there and what was done.
