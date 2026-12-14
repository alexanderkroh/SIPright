# check

**What it does.** Compares an inventory with a spec and writes `issues.csv`, one row per
problem: the file, the rule, what was expected, what was found, how serious, and why the
rule exists. Nothing is changed. It exits with status 1 if any error was found, so other
scripts can stop on it.

```sh
backlog-kit check inventory.csv --spec profiles/meap/spec.yaml -o issues.csv
```

**The spec** is a YAML file ([example](../profiles/meap/spec.yaml)):

- `system_files`: patterns for clutter (`.DS_Store`, `Thumbs.db`, `._*`).
- `filenames`: naming rules.
  - `files` and `folders`: each a `pattern` (a regular expression the name must match), with
    `expected` (the rule in plain words, for the report: few people read regular
    expressions), `severity` and `why`. Folders get their own rule because a repository's rules for file
    names can be stricter (MEAP: lowercase files, but `meap1234_Batch01` folders). A single
    `filenames.pattern` still works, for every part of a path.
  - `max_depth`: how many folders deep files may sit, counted from the folder inventoried.
  - `object_folders`: a folder named after a multi-page object (`meap1234_bk_044/`) may hold
    only that object's numbered files. (Whether every object's folder has its name needs the
    metadata; `match` checks that.)
- `kinds`: for each kind of file (matched by `kind` or `extensions`), a list of rules. Each
  rule names an inventory column (or `extension`, `size_mb`, or `bit_rate_mbps`) and one of:
  - `in`: a list of allowed values
  - `contains`: text that must appear, or a list of which any one will do
  - `min` / `max`: a numeric range

  A rule may also have `expected` (what the report says was expected, in plain words, such as
  "uncompressed video", in place of the list of values it compares), `severity` (error or
  warning), `why` (shown in the report),
  `when_extension` (only for some extensions), and `if_present` (skip files that have no
  value, such as a silent film's audio codec).
- `pairs`: preservation and access files that must come together, by name (a `.mkv` needs
  its `.mp4`).

**Reading the report.** Sort `issues.csv` by `rule`, then by `path`. Problems almost always
come in batches, and the batch tells you whether to fix files, redigitize, or ask the people
who made them.

**What the example spec can't check.** A TIFF's highlights and shadows (MEAP asks for none
brighter than 250-250-250 or darker than 5-5-5: look at the histogram), whether an access
copy's bit rate is constant, and an FFV1 file's version (MEAP accepts version 3). The spec
says so where each would go.
