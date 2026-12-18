# profiles

**What it does.** Bundles a policy into one thing you choose: the rules the files should
follow (`spec.yaml`), which column of the metadata sheet says what and how packages are made
(`map.yaml`), and what the policy is (`profile.yaml`). It then holds each batch to the
profile it started with, so you always know which rules a batch was checked against.

```sh
sipright profile list                                   # the built-in profiles, and yours
sipright profile duplicate meap --as "UCLA variant"     # a copy to change
sipright profile pin "UCLA variant" batch07/            # hold this batch to it
sipright check batch07/inventory.csv -o batch07/issues.csv   # uses the pinned rules
sipright profile show batch07/                          # which rules, and has it changed?
```

In the app, choose the profile under **Policy profile** before the first check.

## The built-in profiles

| Profile | For | Written from |
| --- | --- | --- |
| MEAP digitization (example) | Batches for the Modern Endangered Archives Program: MEAP's naming, one folder level, 400–600 dpi 8-bit sRGB TIFFs, BWF audio, uncompressed or FFV1 video with an .mp4 access copy, and MEAP's metadata template | MEAP's guides for grantees and Merritt's guidelines |
| FADGI 3-star | Any collection, at FADGI's three stars: each image checked against its own material's rules (below), one set of rules for sound and video, FADGI's file naming, and a plain metadata sheet | FADGI's Technical Guidelines (3rd edition, 2023), chapters 3 and 9; NARA's audio master; the Library of Congress's preferred video formats |

### FADGI 3-star, by material

FADGI sets image rules by what was scanned, so the profile first works out each image's
material (see [check](check.md), `materials`):

1. **The metadata sheet.** The Genre column, then Type: MODS's types of resource (`text`,
   `still image`, `cartographic`) and common genre terms (`books`, `manuscripts`,
   `newspapers`, `negatives`...). `text` alone means unbound documents, the stricter rules;
   say `books` in Genre for bound volumes.
2. **The file's name or folder.** A `photographs/`, `negatives/`, `maps/` or `newspapers/`
   folder, or `_ph_` in the name.
3. **Otherwise documents,** shown as assumed so it can be put right.

The results say how many images were judged each way, and each file's details say which
rules it was held to and why.

| Material | FADGI section | ppi | Bits | Colour | Colour spaces |
| --- | --- | --- | --- | --- | --- |
| Books, general collections | 3.2 | 300 | 8 or 16 | grey or colour | Gray Gamma 2.2, sRGB, Adobe RGB, ProPhoto, eciRGB v2 |
| Rare and special books | 3.1 | 300 | 8 or 16 | colour | Adobe RGB, ProPhoto, eciRGB v2 |
| Documents (unbound), general | 3.4 | 300 | 8 or 16 | colour | Adobe RGB, sRGB, ProPhoto, eciRGB v2 |
| Manuscripts and rare documents | 3.3 | 300 | 8 or 16 | colour | Adobe RGB, ProPhoto, eciRGB v2 |
| Maps, posters, oversize | 3.6 | 300 | 8 or 16 | grey or colour | Gray Gamma 2.2, sRGB, Adobe RGB, ProPhoto, eciRGB v2 |
| Newspapers | 3.7 | 300 | 8 | grey or colour | Gray Gamma 2.2, sRGB |
| Prints and photographs | 3.8 | 400 | 8 or 16 (16 recommended) | colour | Adobe RGB, ProPhoto, eciRGB v2 |
| Negatives and transparencies | 3.9–3.11 | 1500; 3000 under 4x5 (a warning, since the file doesn't say the original's size) | 16 | grey or colour | Gray Gamma 2.2, Adobe RGB, ProPhoto, eciRGB v2 |

Each ppi has FADGI's 2% tolerance (294 for 300). For every material: TIFF (uncompressed, LZW
or ZIP) or JPEG 2000, and the resolution must be in the file. PDF/A, which FADGI allows for
some materials, isn't accepted, since its pages' resolution can't be read.

**Sound and video** are the same whatever the material: Broadcast WAV, uncompressed, 96 kHz,
24-bit (NARA's preservation master, which follows FADGI's embedding guidelines); FFV1 in
Matroska, or uncompressed QuickTime (the Library of Congress's preferred formats), with
10-bit 4:2:2 and 48 kHz 24-bit sound recommended. No access copy is required, unlike MEAP.

**Names** follow FADGI's chapter 9: lowercase, letters, numbers, `_` and `-`, a three-letter
extension, 32 characters at most.

What it can't check: FADGI's measured image quality (colour accuracy, sharpness, noise,
from a target imaged with the work), what the Broadcast WAV's description fields say, the
FFV1 version, and whether a JPEG 2000 is lossless.

The same files can pass one policy and fail another. Pyramid TIFFs, 16-bit images and
folders two levels deep are errors under MEAP and fine under FADGI. An 8-bit sRGB print
passes MEAP and fails FADGI, and a 48 kHz WAV is a MEAP warning but a FADGI error.

None of these is an official file of MEAP or FADGI, and both update their guidance: check
a profile against the current version before relying on it.

## What a profile is

A folder:

| File | What it holds |
| --- | --- |
| `profile.yaml` | `name`, `version`, `description`, and `based_on` for a copy |
| `spec.yaml` | What the files should be: names, folders, formats, technical limits ([check](check.md)); and how each rule's issues are resolved, with the sentence a request to the producer uses (`resolution:`, `ask:`, `resolutions:`; see [resolutions](resolutions.md)) |
| `map.yaml` | Which column of the sheet says what, and how packages are made ([match](match.md), [package](package.md)). Optional: without one, a batch can be checked but not packaged |

**Built-in profiles** come with SIPright (`profiles/` in this repository) and are never
changed in place. **Yours** live apart from them, in `~/sipright/profiles` (or wherever
the `SIPRIGHT_PROFILES` environment variable points): the app names that folder under the
profile menu, with a button to open it, and `profile list` and `profile duplicate` print it.
A profile that can't be read (a typo in its YAML, say) is listed with the reason, not left
out without a word. `profile duplicate` copies one there as version 1 of a new profile,
noting what it's based on ("MEAP digitization (example) v1").

Profiles made before SIPright was renamed from backlog-kit, in `~/backlog-kit/profiles`,
are still found there until a `~/sipright` folder exists, and the app keeps saving results
in `~/backlog-kit` until then too, so earlier batches keep their baselines and profiles.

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
