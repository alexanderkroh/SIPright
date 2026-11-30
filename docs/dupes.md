# dupes

**What it does.** Finds files with identical contents (the same SHA-256) and writes
`duplicates.csv`, one row per copy, grouped. The largest groups come first, by space wasted.
Nothing is changed.

```sh
backlog-kit dupes inventory.csv -o duplicates.csv
```

**The suggestion.** In each group, `suggested` says `keep` for one copy and `remove` for the
rest. The kept copy is the one that looks most like the original:
1. not in a folder or file named like a copy or backup ("Copy of", "backup", "old", "(2)")
2. then the shortest path
3. then the oldest

It's a starting point. Write your decision in `action`, then use [apply](apply.md).

**Things to know.**
- Identical contents are identical files, whatever their names: two scans that look the
  same but differ by a byte are not duplicates here.
- Empty files aren't grouped, since every empty file has the same checksum.
- A duplicate can be on purpose: a file kept in two projects, say. Decide by context, not
  by the count.
