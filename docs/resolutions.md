# outstanding, decide

**What they do.** `outstanding` gathers what `check`, `dupes`, `match` and `fix` found into
issues, and gives each issue one way to be resolved. `decide` records a curator's decision
about an issue. While a submission has open issues, the digital objects they touch are held
back from packaging. The rest are packaged.

```sh
sipright outstanding RESULTS [--spec spec.yaml | --profile meap]   # writes outstanding.csv
sipright decide ISSUE --dir RESULTS --recommended
sipright decide ISSUE --dir RESULTS --accept --reason "the only copy that survives"
sipright decide ISSUE --dir RESULTS --as decision --reason "we embed the profile here"
sipright decide ISSUE --dir RESULTS --split FILE [FILE ...] --reason "..."
```

`RESULTS` is the folder holding `issues.csv`, and `duplicates.csv`, `orphans.csv` and
`fixes.csv` if you've made them. Run `fix` (without `--apply`) first: it's what shows which
issues can be fixed safely.

## Terms

- **Digital object.** The unit of description and packaging: one row of the metadata sheet.
  It can be simple (one file) or complex (a book's pages, a film and its access copy).
- **Submission.** What one producer sends at one time. It is what's checked, and what
  decisions are recorded against. Its results folder holds its record (`submission.json`,
  see [producers](producers.md)) and its decisions (`decisions.csv`).
- **Batch.** A submission holding more than one digital object. The word is kept for that
  meaning only.
- **Issue.** One way a submission fails its standard: one rule, every file it applies to,
  and what was found in each. Rules about a single object (a missing access copy, a file in
  another object's folder, a wrong file count) are one issue per object. Each file closes on
  its own, and the issue closes with its last file.

Only errors are issues. Warnings stay in `issues.csv` as advice and hold nothing.

## Three resolutions

| Resolution | When | What happens |
| --- | --- | --- |
| **producer** | Only the producer can supply a better file: a scan at the wrong resolution, a lossy file where an uncompressed one was asked for, a file that can't be opened, a missing access copy | A request to the content producer: `sipright request` drafts it ([producers](producers.md)) |
| **fix** | A safe fix for every file of the issue: one that's `ready` in `fixes.csv`, or `needs a tool` that's installed | `decide --recommended` approves the fixes in `fixes.csv`; `fix --apply` makes them; checking again closes the issue |
| **decision** | Duplicates, files without metadata, wrong counts and numbering, anything only a person can do (`by hand`), a fix whose tool isn't installed (the recommended option names the tool), and rules the profile marks `decision` | The curator takes the recommended option, or decides another way |

Each issue has one resolution. When only some of an issue's files can be fixed safely, the
issue isn't a safe fix; the files that can be say so (*a safe fix is ready: split it off to
make it*), and `--split` moves them into an issue of their own, which then is one.

A rule's resolution comes from, in order:

1. the rule in the profile's spec, if it sets `resolution:`;
2. the profile's `resolutions:` list, by rule or field name;
3. a safe fix, if there is one for every file;
4. otherwise: a property of the file as it was made goes to the **producer**; everything else
   is a **decision**.

A reviewer can change an issue's resolution with `--as` and a reason. A fix can only be
chosen when every file has a safe fix.

## outstanding.csv

One row per file per issue:

| Column | |
| --- | --- |
| `issue` | The issue's ID, like `image-dpi`, `duplicate-3f2a9c1e` or `file-count-meap1234-bk-001`, for choosing what to decide. Issues for the same rule with different requirements are `-2`, `-3`... in the order they're found, and a duplicate group is named by the start of its checksum, so an ID can change from one check to the next; decisions don't depend on it (see below). A split-off issue gets `.2`, `.3`... |
| `resolution` | producer, fix or decision |
| `rule` | The rule (a spec field, a named rule, or a `match` status) |
| `file` | The file; for an object-level issue with no file, the object's name |
| `found`, `expected`, `why` | From `check` |
| `recommended` | The request sentence, the fix, or the recommended option |
| `status` | `open`; `requested` (a request was sent); `approved` (a fix approved, not yet made); `accepted` (accepted as it is); `decided` (the recommended option taken) |
| `decided_by`, `reason` | Who made the last decision about the file, and why |
| `note` | Why a file needs review again: a decision made before decisions were bound to their files, with who, when and why; or a clue that a decided file was renamed |

`open`, `requested` and `approved` hold the file's object. `outstanding` also records the
submission's status in `submission.json`: `issues open`, `waiting on producer` or `ready`. It
exits with 1 while any issue is open.

## decide

| | |
| --- | --- |
| `--recommended` | Take the recommended option. For a fix, approves it in `fixes.csv`; for a decision, closes the issue. Not for a producer request: use `sipright request`, or `--accept`. |
| `--accept --reason` | Accept the files as they are. |
| `--as producer\|fix\|decision --reason` | Change how the issue is resolved. |
| `--split FILE ... [--reason]` | Move these files into an issue of their own. |
| `--file FILE` | Decide for this file of the issue only (again for more). |
| `--by NAME` | Who decided; by default the submission's reviewer, or your login name. |

Every decision goes into `decisions.csv` in the results folder, with when, who, why, and
the files it covers.

**A decision covers what was reviewed, and nothing else.** With it, `decisions.csv` records
each finding it covers (`members`, as JSON) as it was when the decision was made:

- for a file: its path and the SHA-256 the inventory recorded, the rule, kind and material,
  and the requirement as it took effect, with its actual values (`requirement` in
  `issues.csv`; a rule's `expected` is only how it's described);
- for a duplicate: the group's full SHA-256 and the copy's path;
- for an object: its identifier as packaging gives it (`object_id`, or the file's name when
  that column names the files, or `local_id`) and the names in its row, the finding, and its
  files with their SHA-256s. Not the row's number: rows can be reordered.

A decision applies to a finding only while all of that is the same. Accepting a whole issue
accepts the files in it then: a file that fails the same rule later, a file replaced at the
same path, a raised threshold (even with the same wording), or an object whose pages have
changed is open again, for a decision of its own. Taking a recommended option also records
what was recommended: a duplicate whose suggestion changes from keep to quarantine is open
again. An edit elsewhere in the profile, or its rules in another order, changes nothing.
`profile` records the checksum of the profile in force, as provenance.

Accepting a file, or taking its recommended option, needs its checksum: a file the
inventory couldn't read can't be accepted, since there'd be no record of what was. `decide`
says which files, and records nothing; leave them out with `--file`, or inventory and check
again. Changing a resolution, splitting, and requesting new files from the producer don't
close anything, and work for them too.

The checksum is the inventory's. A quick inventory reuses the checksum of a file whose size
and modification time haven't changed, so a file replaced by another of the same size, with
its time put back, would keep its decision; a full inventory reads every file again. The
checksum is the one the inventory recorded, not a fresh reading at decision time.

A file with the same contents as one decided under another name has a `note` saying so: a
clue that it was renamed, for you to confirm by deciding again. It isn't decided for you.

**A report older than the inventory decides nothing.** `issues.csv`, `duplicates.csv` and
`orphans.csv` record the SHA-256 of each file they're about. If the inventory has been taken
again since and a file has changed or gone, its findings are open, whatever was decided,
with a `note` saying to check again, and can't be decided until they are: their objects stay
on hold. No file is read to find this out; the inventory is compared with the reports.

**Records are checked as they're read.** A finding's evidence must be about its own row in
the report (its own file, or its own name and object, and its own rule); a decision that
closes findings must meet the rules `decide` applied when it was made (every file bound to
its contents, with a checksum). Anything else closes nothing: the file stays open, with a
note, and the record stays in `decisions.csv`.

**A reroute covers the files it was made for.** If an issue is changed to another resolution
with `--as`, and a file fails the same rule later, the new file keeps the rule's own
resolution, and the rerouted files become an issue of their own named for it, like
`image-dpi-as-decision`, so each can be decided on its own.

**Decisions made before SIPright recorded this** (a `decisions.csv` without
`evidence_version`) close nothing now. Their files are open again, holding their objects,
with a `note` of who decided, when and why, and whether for the whole issue or the file.
Deciding again confirms it; the old decision stays in `decisions.csv`. An earlier decision
whose issue no longer exists (duplicate groups were numbered, `duplicate-1`, and are now
named by their checksum) isn't matched to anything: `outstanding` lists it, and the guided
view shows it under "Earlier decisions to review", and open duplicates say why. Splits and requests
sent that named their files still apply to those files, since neither closes anything.
Results checked by an earlier SIPright need checking again before files can be accepted:
`issues.csv` and `orphans.csv` then record what each finding was checked against. Decisions are the curator's record of review, not changes to the files,
so they stay there: they aren't PREMIS events, and aren't packaged. Changes to the files are
PREMIS events in `history.csv`, as before.

`outstanding` remembers the spec it was given, so `decide` and `request` resolve the issues
the same way without it. A results folder with a pinned profile always uses that.

## The hold

When the results folder has an `outstanding.csv`, `package` (given `--inventory` from that
folder) holds every digital object with an open issue: any of its files, or the object
itself. The others are packaged. `packages.csv` says which issues hold each object.

```sh
sipright package FOLDER --metadata sheet.xlsx --map map.yaml --inventory RESULTS/inventory.csv
sipright package ... --override "needed for the exhibition opening"   # experts only
```

`--override REASON` packages the objects on hold anyway, and records an `override` in
`decisions.csv` for each issue it overrode. Without an `outstanding.csv`, nothing is held, as
before.

## In a profile

```yaml
resolutions:              # by named rule, or by field in every kind
  unreadable: {resolution: producer, ask: "Please send these files again: they can't be opened."}
  folder depth: decision
  bwf: decision           # a Broadcast WAV description can be added here, with BWF MetaEdit

kinds:
  image:
    require:
      - {field: dpi, min: 400, max: 600, severity: error, why: "400 to 600 dpi",
         ask: "Please scan these again at 400 to 600 dpi; enlarging a scan adds no detail."}
      - {field: images_in_file, max: 1, severity: error, resolution: decision}
```

`ask` is the plain-language sentence a producer request uses for the rule. Without one, the
request says what was expected (*Please send new files: dpi should be 400 to 600 dpi.*).

## Where these decisions came from

The model above was set by Alex Kroh, in reviewing a design and a written spec for a guided
intake interface, December 2026, implemented with Claude:

- The persona: a curator making sense of submissions from many producers, validating them
  against an international or institutional standard, who wants to catch bad masters while
  producers can still redeliver.
- Three resolutions, worded as *Requests to the content producer*, *Safely fix now* and
  *Curatorial decisions needed*. Experts can also change an issue's resolution; guided users
  see the words only.
- One resolution per rule, with the opportunity to change it when there's a good reason.
- A fix that needs a tool counts as safe when the tool is installed.
- Decisions and producer requests stay local, not PREMIS events: PREMIS's *appraisal* event
  type means something else in the Library of Congress's vocabulary.
- Producers as a controlled vocabulary of IDs.
- *Digital object*, *submission* and *batch* defined, with *batch* reserved for a submission
  of more than one digital object.
- A hold, not a *block* or an *embargo* (which has an archival meaning of its own), applying
  to any open issue, and only to the digital objects it touches: an object that's ready
  proceeds.
