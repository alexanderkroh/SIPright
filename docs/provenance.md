# Provenance: who decided what

SIPright asks every batch to account for what was done to it, by whom, and on what basis.
This page does the same for SIPright itself. It records where its design decisions came from:
the maintainer, Claude (the AI model by Anthropic that writes most of the code), an outside
requirement such as a repository's documented rules, or an earlier part of SIPright. Each
feature that changes the design adds a section here.

## The project

- **Maintainer: Alex Kroh.** Alex sets the direction, tests each change on a real setup,
  reports what doesn't work or doesn't read clearly, and decides what is merged. Nothing
  reaches `main` without his review. He brings the field knowledge SIPright is measured
  against: audiovisual digitization and preservation practice, running digitization labs,
  OAIS packaging at the Brown Media Archives and Peabody Awards Collection, and an
  understanding of what programs like UCLA's MEAP need from their deliveries.
- **Requirements Alex has set and kept to throughout:** plain language that a student worker
  or someone outside the field can follow; tools that keep working for the next person after
  the one who set them up; honesty about what hasn't been checked; and validation against
  real schemas and real repository behaviour, not hand-written approximations.
- **How it started.** In November 2026, while preparing an application to UCLA's Modern
  Endangered Archives Program, Alex asked Claude to research what MEAP does. Reading the
  findings (years of grantee batches piling up across Google Drive and network storage
  faster than anyone could document them, with Merritt as the preservation repository),
  Alex observed that custom Python scripts could handle the project systematically,
  producing and transforming files and metadata to MEAP's specifications. Claude agreed and
  set out principles for scripts that would outlast a short appointment and student turnover:
  single-purpose steps, CSV in and out with people deciding, a dry run by default, the spec
  as a file, and documentation for the next person. It then proposed building a small
  standalone toolkit, drawn from Alex's Scene Seen project, as a work sample: inventory and
  spec checks, duplicates and orphans, Merritt packaging. Alex took it up. It was called
  backlog-kit until December 2026.
- **In Alex's words:** "I recognized that MEAP's backlog was a scripting problem and steered
  the conversation toward building it, knowing Claude could carry it out; I direct SIPright's
  purpose and audience rather than its implementation." The record of the conversation shows
  what was said; this is why it was said, from the person who said it. Like a producer's
  direction, it often takes the form of an observation or a question.
- **How it is built.** Claude writes the code, tests and documentation, and proposes most of
  the implementation designs. Alex directs by asking questions, accepting or redirecting
  proposals, and testing. Specific features (MEAP's spec checked against MEAP's guides,
  Merritt packaging, the app, fixes with a PREMIS history, baselines, policy profiles) came
  out of that exchange. Their individual origins are in the pull requests and conversations
  rather than here.
- **Commit authorship.** Commits before pull request #10 are under Alex's name but were
  largely written by Claude. From #10 on, commits Claude wrote carry a `Co-authored-by:
  Claude` line, and design decisions are recorded on this page.

## Archivematica transfers (`package --as archivematica`), December 2026

How it came about: Alex installed Archivematica 1.18 to evaluate it hands-on. After running a
transfer through it, he asked what Archivematica does that is more valuable than what
SIPright does, and how its AIPs are managed downstream. Claude answered that the two
complement each other: SIPright decides whether a delivery is ready, and Archivematica
preserves it. Claude proposed that SIPright produce transfers Archivematica can start
without editing. Alex agreed.

| Decision | Origin |
|---|---|
| Connect SIPright to Archivematica rather than compete with it | Proposed by Claude in answer to Alex's question; agreed by Alex |
| One transfer per object | Claude, following SIPright's existing one-package-per-object model for Merritt |
| Files in a folder named after the object (`objects/ID/` in the AIP) | Claude: Archivematica's `metadata.csv` describes folders by path, so the object needs a folder |
| Standard transfer, not a bag | Claude |
| Descriptive metadata as Dublin Core | Requirement: `metadata.csv` takes Dublin Core |
| The Library of Congress's MODS to Dublin Core mapping | Claude chose it as the established crosswalk |
| Names with a role of author, as well as creator or none, become `dc.creator` | Claude; the LC mapping makes only "creator" a creator. Open to revision |
| Holding institution and shelf location as `dc.source`; rights keep their labels | Claude |
| Full MODS and SIPright's METS kept as submission documentation | Claude, so nothing is lost in the crosswalk |
| `checksum.sha256`: paths inside `objects/`, one line per file | Requirement: Archivematica's checksum step |
| The history goes in as `premis.xml` | Claude, after finding Archivematica's pre-ingest event import |
| Every event and object linked both ways, only to files in the transfer | Requirement: Archivematica imports nothing otherwise |
| An earlier filename kept in the event's detail rather than as a link | Claude, as a consequence of the requirement above |
| An event with no recorded agent gets "SIPright VERSION" as its recorder | Claude. Open to revision: the agent is accurate as the recorder, not as the actor |
| Batch-level policy assignment not imported, only kept in the METS | Claude: Archivematica's import is per file |
| Tests against the PREMIS schema Archivematica ships, its import rules, and `sha256sum -c --strict` | Claude, applying Alex's standing requirement of validation against the real thing |
| A pull request rather than a patch, with this record and co-authorship | Alex |
| Testing on a live Archivematica before merging | Alex's server and installation; still to be done |

## Guided intake: issues, resolutions, producers and the hold, December 2026

The model is Alex's, set while reviewing a design and a written spec: the persona, the three
resolutions and their wording, one resolution per rule that can be changed for a good reason,
a fix that needs a tool counting as safe only when the tool is installed, decisions and
producer requests kept local rather than as PREMIS events, producers as a controlled list of
IDs, the terms *digital object*, *submission* and *batch*, and a *hold* applying per object.
They're listed in [resolutions](resolutions.md#where-these-decisions-came-from). The code,
the issue IDs, and the default request sentences are Claude's, implementing that spec.

## The guided interface in the app, December 2026

The screens follow the design Alex reviewed and revised: Overview; New Submission in four
steps (producer, submission standard, files and description, reviewer); Outstanding Issues
in three sections, *Requests to the Content Producer*, *Safely Fix Now* and *Curatorial
Decisions Needed*; the request as an editable letter with a *Follow-Up Notice* and *Add a
reminder*; *Ready for Preservation* with the Decision Record; and an Expert View in which
experts can also change an issue's resolution and override a hold with a reason. The
wording of headings and labels is Alex's, declarative rather than conversational. The
implementation is Claude's, including two choices made in building it: a *Mark as Sent*
button in place of the design's *Send*, since SIPright never sends email, and the request
drafted as a plain letter signed by the reviewer.

## One view, December 2026

Alex judged the guided screens clearer than the Expert View, noted that the overall status
of a batch was hard to see once a baseline, issues and packages existed, and that changing
the batch folder could leave the previous metadata sheet loaded. He asked whether the Expert
View offered anything compelling, and decided to fold it in, with the command line and a file
explorer standing in for raw access to the files. Claude listed what only the Expert View
did (recording replacements, integrity against the baseline, a full re-read, file details,
warnings, changing the standard) and proposed the Submission page that brings them together.

## Independent review and preservation safeguards, December 2026

Alex chose to coordinate development through GitHub. He sets priorities and
decides what to merge. Claude implements changes and adds regression tests.
ChatGPT scopes issues with Alex, reviews proposed designs and tests revisions
independently. Alex relays handoffs. Signed comments distinguish the agents
when they use the same account.

Three early reviews shaped how SIPright handles evidence.

- **Package verification** ([issue #14](https://github.com/alexanderkroh/SIPright/issues/14),
  [PR #17](https://github.com/alexanderkroh/SIPright/pull/17)).
  A source can change after inventory. The export checks the bytes it reads
  against available checksums. Review extended the tests to changes during
  publication and recovery after manifest failures. A hard link still shares
  later changes with its source.
- **Duplicate removal** ([issue #15](https://github.com/alexanderkroh/SIPright/issues/15),
  [PR #18](https://github.com/alexanderkroh/SIPright/pull/18)).
  Two paths can point to one file. Claude proposed checking for an independent
  surviving copy and planning moves before removals. ChatGPT agreed to that
  order. In a test with a directory alias, the first implementation missed
  that two paths led to the same destination after a move. In three of six row
  orders it deleted both test copies in permanent mode or quarantined both in
  the default mode. The fix accounted for equivalent paths and gave preview
  and execution one shared plan made before any files change.
- **Curatorial decisions** ([issue #16](https://github.com/alexanderkroh/SIPright/issues/16),
  [PR #20](https://github.com/alexanderkroh/SIPright/pull/20)).
  Reusing a filename or issue label can accidentally extend an old exception.
  Decisions now record the reviewed findings and the relevant evidence.
  Review covered changed objects, stale reports and edited CSV rows. Matching
  a sheet name can ignore case and folders while approval of a particular file
  still depends on its recorded path and contents.

After these cycles Alex requested persistent guidance for future sessions.
The [shared workflow](../AGENTS.md) records how to hand work over. The
[engineering guide](engineering.md) turns these failures into checks for future
changes. The [roadmap](roadmap.md) sets the next review point.
