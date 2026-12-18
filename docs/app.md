# app

**What it does.** Takes a curator through a submission from receipt to packaging, in a page
in your browser: who sent it, the standard it's held to, what's wrong and who resolves it,
the request to the producer, the replacements that come back, the submission's integrity,
and packaging each digital object once it's ready. Everything it does can also be done from
the command line, and the files it writes are the same.

```sh
sipright app                 # opens the page in your browser
sipright app --no-browser    # prints the address to open yourself
sipright app --port 9000     # another port (a free one is found if 8765 is taken)
```

Keep the terminal window open while you use the page; press Ctrl+C there to stop.

![A submission: where it stands, and its issues, requests, integrity, objects and standard](images/app.png)

## Overview

Start a **New Submission**, or open one in progress: every results folder under `sipright`
in your home folder with a submission record, with its producer, standard, status, how many
of its digital objects are packaged, and when it was last checked.

## New Submission

Four steps, then the whole submission is checked:

1. **Producer**: from the producers list, or add one. Its ID is permanent and never reused.
   Optionally, where the submission came from.
2. **Submission Standard**: a policy profile, pinned to the submission at its first check.
3. **Files and Description**: the submission folder, the producer's description
   spreadsheet (needed for packaging), and where to save results. A new submission always
   starts empty, and choosing another folder clears the spreadsheet and suggests a results
   folder of its own, so nothing carries over from the last submission.
4. **Reviewer**: named with every decision and every change recorded in the history.

## The submission

Where it stands, in one line: issues open, awaiting the producer, changes not recorded, or
ready; how many digital objects are packaged and ready. **Check Again** re-reads what's
changed; **Read Every File Again** re-reads everything (do it once before packaging). Then:

- **Outstanding Issues**: what the check found, grouped by how each will be resolved
  ([resolutions](resolutions.md)). Click a file name to see what was read from it.
  - *Requests to the Content Producer*: in the words the producer will read. When a
    replacement arrives, **Replacement received...** beside the file copies it in, sets the
    original aside in `_removed/`, and records the rescan in the history as a PREMIS event,
    with what was done and on what equipment.
  - *Safely Fix Now*: **Apply** makes every safe fix, checks each, records it, and checks
    the submission again.
  - *Curatorial Decisions Needed*: the recommended option preselected; or accept as is, or
    ask the producer instead, with a reason; or, where some of an issue's files can be fixed
    safely, fix those and decide the rest.
  - **More...** on any issue: accept it as is, give it another resolution, or tick some of
    its files to accept or split off, each with a reason.
  - *Needs a Tool*: fixes that need a tool that isn't installed, with the command.
  - *Advice*: what the standard recommends but doesn't require. It holds nothing.
- **Requests to the Content Producer**: the request as a letter, editable, with **Open in
  Email**, **Copy Text** and **Save**. SIPright never sends email: send it, then **Mark as
  Sent**. **Add a reminder** keeps a date to follow up.
- **Integrity**: the baseline (the submission as first checked), when every file was last
  read again, and every change since. Changes SIPright didn't make are described here, so
  each package's history is complete; a file overwritten with its original gone is flagged,
  with the original's checksum to find it in a backup. **Set a New Baseline**, with a
  reason, when a corrected submission arrives.
- **Digital Objects**: each one ready, on hold (and which issues hold it), unable to be
  packaged (and why), or packaged (when, and as what). **Package** makes the ready ones as
  zips or manifests for Merritt, or Archivematica standard transfers. **Override hold with
  reason** packages held objects too; the reason is recorded.
- **Submission Standard**: the standard it's held to, when it was pinned and by whom, and
  whether the profile has changed since. **Change Standard...**, with a reason, checks the
  submission against another; the old pinned copy is kept.
- **Decision Record**: every decision, by whom and why (`decisions.csv`), and every change
  made to the files (`history.csv`, written into each package as PREMIS events).

For anything else, such as the CSVs themselves, the command line and the results folder are
there: **Show Results Folder** opens it.

**What it writes** is exactly what the command line writes: `inventory.csv`, `issues.csv`,
`duplicates.csv`, `orphans.csv`, `fixes.csv` (what could be fixed, proposed at every check,
nothing applied), `outstanding.csv`, `submission.json`, `decisions.csv`, `request.md`, and
`packages/`, `manifests/` or `transfers/`, in the results folder. A results folder holds one
submission: checking another submission into it is refused. So
you can open them in a spreadsheet, share them, or carry on from the command line. Checking
the same submission again reuses the checksums of files that haven't changed, so it's quick.

**Safety.**
- The server answers only to this computer (it listens on 127.0.0.1), never the network.
- Each time the app starts it makes a new secret, which is in the address it opens; requests
  without it are refused, as are requests addressed to any other host name, so other web
  pages you have open can't use it.
- It only accepts JSON from its own page, runs one job at a time, and has no way to delete
  or move files in a submission except the fixes you approve and the replacements you record.

**Needs** only Python's standard library for the page and server. Reading Excel sheets needs
openpyxl (`pip install "sipright[excel]"`), and FFmpeg and Siegfried are used if
installed, as for the command line.
