# check

**What it does.** Compares an inventory with a spec and writes `issues.csv`, one row per
problem: the file, the rule, what was expected, what was found, how serious, and why the
rule exists. Nothing is changed. It exits with status 1 if any error was found, so other
scripts can stop on it.

```sh
backlog-kit check inventory.csv --spec specs/meap-example.yaml -o issues.csv
```

**The spec** is a YAML file ([example](../specs/meap-example.yaml)):

- `system_files`: patterns for clutter (`.DS_Store`, `Thumbs.db`, `._*`).
- `filenames.pattern`: a regular expression every file and folder name should match.
- `kinds`: for each kind of file (matched by `kind` or `extensions`), a list of rules. Each
  rule names an inventory column (or `extension`, or `size_mb`) and one of:
  - `in`: a list of allowed values
  - `contains`: text that must appear
  - `min` / `max`: a numeric range

  A rule may also have `severity` (error or warning), `why` (shown in the report), and
  `when_extension` (only for some extensions).
- `pairs`: preservation and access files that must come together, by name (a `.mkv` needs
  its `.mp4`).

**Reading the report.** Sort `issues.csv` by `rule`, then by `path`. Problems almost always
come in batches, and the batch tells you whether to fix files, redigitize, or ask the people
who made them.
