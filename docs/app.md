# app

**What it does.** Runs the steps from a page in your browser, for people who'd rather not use
a terminal. Pick a batch folder and its metadata sheet, and it checks the batch and shows what
to fix; then it can package it.

```sh
sipright app                 # opens the page in your browser
sipright app --no-browser    # prints the address to open yourself
sipright app --port 9000     # another port (a free one is found if 8765 is taken)
```

Keep the terminal window open while you use the page; press Ctrl+C there to stop.

The page opens in the **Guided View**, which walks a curator through a submission from
receipt to packaging. **Expert View** (top right) is the full report, with every step's
controls; the two read and write the same files, so a decision made in one shows in the
other.

## Guided View

![Outstanding Issues for the sample submission, grouped by resolution](images/guided-issues.png)

- **Overview.** Start a new submission, or open one in progress: every results folder under
  `sipright` in your home folder with a submission record, its producer, standard and
  status.
- **New Submission**, in four steps: the **producer** (from the producers list, or add one:
  its ID is permanent), the **submission standard** (a policy profile, pinned to the
  submission at its first check), the **files and description** (the submission folder, the
  producer's description spreadsheet, and where to save results), and the **reviewer**,
  whose name is recorded with every approval and decision. Then the whole submission is
  checked.
- **Outstanding Issues.** What the check found, as issues, grouped by how each will be
  resolved ([resolutions](resolutions.md)):
  - *Requests to the Content Producer*: what only the producer can put right, in the
    words the producer will read. Any can be accepted as it is instead, with a reason.
  - *Safely Fix Now*: **Apply** makes every safe fix, checks each, records it, and checks
    the submission again.
  - *Curatorial Decisions Needed*: the recommended option preselected; or accept as is, or
    ask the producer instead, with a reason; or, where some of an issue's files can be fixed
    safely, fix those and decide the rest.
  **Check Again** re-reads the submission, for example when replacements arrive.
- **Requests to the Content Producer.** The request as a letter, editable, with **Open in
  Email**, **Copy Text** and **Save**. SIPright never sends email: send it, then **Mark as
  Sent**, which records it with the date. **Add a reminder** keeps a date to follow up.
- **Ready for Preservation.** Each digital object: ready, on hold (and which issues hold
  it), or unable to be packaged (and why). **Package Ready Objects** packages the ready ones,
  as zips or manifests for Merritt or Archivematica standard transfers; the others wait. The
  **Decision Record** lists every decision, by whom and why, and every change made to the
  files.

## Expert View

![The app after checking the sample batch the tests make](images/app.png)

**The page.** On the left, what to check:
- **Batch folder**: the folder to check. Nothing in it is changed.
- **Metadata sheet** (optional): a CSV or Excel file with a row for each object.
- **Policy profile**: the rules the batch is held to, the MEAP example to begin with. The
  first check pins it to the batch; after that the batch keeps its rules, and the page says
  if the profile has changed or another was chosen, with a way to switch (and a reason, which
  is recorded). "Separate spec and map files instead" takes YAML files as before, with
  nothing pinned. See [profiles](profiles.md).
- **Save results in**: where the CSVs go. It starts as a folder named after the batch, under
  `sipright` in your home folder.

**Check batch** runs `inventory`, `check`, `dupes` and (with a sheet) `match`, and compares
the batch with its baseline. Tick **Read every file again** to re-read every file, not just
new and changed ones (do it once before submitting). It shows:
- a verdict: ready, ready with warnings to look at, or not ready, with the number of things
  to fix;
- the profile the batch is held to, its version, and when it was pinned;
- **Issues**: the same issues as the Guided View, every file of each with what was measured
  and expected. Change an issue's resolution, accept it as is, take the recommended option
  (approving a fix), or split ticked files into an issue of their own, each with a reason,
  recorded in `decisions.csv`. See [resolutions](resolutions.md).
- **Problems**: everything that doesn't meet the specifications, grouped by rule, errors
  first. Filter by errors or warnings, or search. Click a file to see what was read from it
  (format, resolution, bit depth, profile, codecs, checksum ...).
- **Metadata**: files no row describes, rows whose files are missing, file counts that don't
  agree, page numbering and object folders.
- **Duplicates**: files with the same contents, and which copy to keep. Nothing is removed
  from the page: edit `duplicates.csv` and run `sipright apply` for that, so removing
  files is always a separate, reviewed step (or a fix you approve, which sets files aside in
  `_removed/` rather than deleting them).
- **Fixes**: what can be fixed safely (renames, clutter and copies set aside, misfiled files
  moved, FFV1 rewrapped into `.mkv`), each with a box to tick; what needs a tool, with the
  command; and what only a person should do. Apply makes the ticked fixes, checks each one,
  then checks the batch again. See [fix](fix.md).
- **Changes**: the batch's baseline (set at the first check), every change since it, and
  whether the history accounts for each. Describe what was done by hand, read every file
  again, or set a new baseline. See [baseline](baseline.md).
- **History**: every change made to the batch, with the program, who approved it and how it
  was checked, as recorded in `history.csv`.
- **Package**: zips or object manifests for Merritt, or Archivematica standard transfers, as
  `sipright package` makes them, with the history of each object's files in its METS. Objects
  with open issues are held, and listed; **Override hold with reason** packages them anyway,
  and the reason is recorded with the submission.

**What it writes** is exactly what the command line writes: `inventory.csv`, `issues.csv`,
`duplicates.csv`, `orphans.csv`, `fixes.csv` (what could be fixed, proposed at every check,
nothing applied), `outstanding.csv`, `submission.json`, `decisions.csv`, `request.md`, and
`packages/`, `manifests/` or `transfers/`, in the results folder. So
you can open them in a spreadsheet, share them, or carry on from the command line. Checking
the same batch again reuses the checksums of files that haven't changed, so it's quick.

**Safety.**
- The server answers only to this computer (it listens on 127.0.0.1), never the network.
- Each time the app starts it makes a new secret, which is in the address it opens; requests
  without it are refused, as are requests addressed to any other host name, so other web
  pages you have open can't use it.
- It only accepts JSON from its own page, runs one job at a time, and has no way to delete
  or move files in a batch except the fixes you approve.

**Needs** only Python's standard library for the page and server. Reading Excel sheets needs
openpyxl (`pip install "sipright[excel]"`), and FFmpeg and Siegfried are used if
installed, as for the command line.
