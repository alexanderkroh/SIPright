# producer, submission, request

**What they do.** `producer` keeps the list of who sends you submissions. `submission`
records who sent this one, and who is reviewing it. `request` drafts the requests to the
content producer for the issues only they can resolve, for you to send.

```sh
sipright producer add ucla-meap --name "UCLA MEAP" --contact meap@example.org
sipright producer list
sipright producer edit ucla-meap --other-name "Modern Endangered Archives Program"
sipright producer retire ucla-meap --reason "program ended"

sipright check inventory.csv --profile meap -o RESULTS/issues.csv --producer ucla-meap
sipright submission RESULTS --reviewer pat --origin "drive 7, received 2026-12-01"

sipright outstanding RESULTS
sipright request RESULTS                          # drafts RESULTS/request.md
sipright request RESULTS --sent --remind-on 2027-01-15
```

## The producers list

A controlled vocabulary, in `producers.yaml` beside your profiles folder
(`~/sipright/producers.yaml`, or `SIPRIGHT_PRODUCERS`). Each producer has:

| | |
| --- | --- |
| ID | Stable, lowercase letters, numbers, `-` and `_`. Never reused: a producer is retired, not deleted. |
| `name` | The preferred name. Renaming keeps the old name among the other names. |
| `other_names` | Other names it goes by; no two producers share a name. |
| `contact` | Who requests go to. |
| `notes` | Anything else. |

`check --producer ID` and `submission --producer ID` refuse an ID that isn't in the list, or
is retired. Submissions are recorded by ID, so a producer's history can be followed whatever
name its deliveries arrive under. Editing `producers.yaml` by hand is fine.

## submission.json

In the results folder:

| | |
| --- | --- |
| `producer` | The producer's ID |
| `contact` | Who to write to, if not the producer's contact |
| `origin` | Where it came from: a delivery, a drive, a transfer |
| `reviewer` | Who is reviewing it; decisions are recorded under this name unless `--by` says otherwise |
| `status` | `issues open`, `waiting on producer` or `ready`, set by `outstanding` |
| `requested_on`, `remind_on` | When a request was sent, and when to follow up |

## request

Writes `request.md`: a plain letter to the producer, addressed to the submission's contact or
the producer's, with one numbered request for each open producer issue: its request sentence
(the rule's `ask` in the profile), every file it applies to, and what was received. It is
signed by the reviewer, and ends with the issues' IDs as references. Edit it before sending;
in the app, it's edited on the page.

SIPright never sends email. Send the request yourself, then run `request --sent` to record
that it went: a `request sent` row in `decisions.csv` for each issue, the files' status
becoming `requested`, and the date in `submission.json`. `--remind-on YYYY-MM-DD` stores the
date to follow up.

A requested file still holds its object. It closes when the producer's new file passes the
check, or when you accept the one you have (`sipright decide ISSUE --accept --reason ...`).
