# profiles

**What it does.** Bundles a policy into one thing you choose: the rules the files should
follow (`spec.yaml`), which column of the metadata sheet says what and how packages are made
(`map.yaml`), and what the policy is (`profile.yaml`). It then holds each batch to the
profile it started with, so you always know which rules a batch was checked against.

```sh
backlog-kit profile list                                   # the built-in profiles, and yours
backlog-kit profile duplicate meap --as "UCLA variant"     # a copy to change
backlog-kit profile pin "UCLA variant" batch07/            # hold this batch to it
backlog-kit check batch07/inventory.csv -o batch07/issues.csv   # uses the pinned rules
backlog-kit profile show batch07/                          # which rules, and has it changed?
```

In the app, choose the profile under **Policy profile** before the first check.

## What a profile is

A folder:

| File | What it holds |
| --- | --- |
| `profile.yaml` | `name`, `version`, `description`, and `based_on` for a copy |
| `spec.yaml` | What the files should be: names, folders, formats, technical limits ([check](check.md)) |
| `map.yaml` | Which column of the sheet says what, and how packages are made ([match](match.md), [package](package.md)). Optional: without one, a batch can be checked but not packaged |

**Built-in profiles** come with backlog-kit (`profiles/` in this repository) and are never
changed in place. **Yours** live in `~/backlog-kit/profiles`, or wherever the
`BACKLOG_KIT_PROFILES` environment variable points. `profile duplicate` copies one there as
version 1 of a new profile, noting what it's based on ("MEAP digitization (example) v1").

A profile is plain files, so it can be shared. An archive can send its profile to the people
digitizing for it, and they can check their own batches against it before submitting.

When you change a rule, raise `version` in `profile.yaml`. A change is noticed even if you
forget, since the app compares checksums, but the version number is what people read.

## Pinning

The first check of a batch copies its profile into the results folder (`profile/`), with
`pinned.json` saying where it came from, its version, and a SHA-256 over its files. From
then on, every step for that batch uses the pinned copy: the check, fixes, the metadata
match and packaging.

- **A batch keeps its rules.** Edit the profile, or choose another one in the app, and the
  batch is still checked against what it started with. The app says so: "Ours has changed
  since it was pinned (it's now version 2)", or "You chose MEAP, but this batch is pinned
  to Ours".
- **Changing a batch's rules is deliberate.** Moving it to another profile, or a newer
  version, needs a reason. The old pinned copy moves to `baselines/`, and the change is
  recorded.
- **Pinning is in the history** as a PREMIS "policy assignment" event, with the profile's
  checksum. The baseline records the profile too, so a baseline says which rules the batch
  was frozen under.
- **Packages carry it.** Each package's METS includes the policy assignment events, linked
  from the object rather than from each file, since the rules apply to the whole object.
- **Tampering shows.** If the pinned copy itself is edited by hand, the app says the results
  are no longer against the rules recorded, and offers to pin a profile again.

The command line follows the same rule: a step whose results folder has a pinned profile
uses it, and says so if you passed a different `--spec` or `--map`.

## Separate files

The app still accepts a spec and map file in place of a profile ("Separate spec and map
files instead"), and the commands still take `--spec` and `--map`. Nothing is pinned then:
the files are read as they are at each check, so a change to them changes the results
without a record. Use a profile for anything you'll submit.

## Not yet

Editing a profile in the app comes next. Until then, edit the YAML files in your copy.
