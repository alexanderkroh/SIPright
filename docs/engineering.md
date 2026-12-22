# Engineering and review

SIPright helps people prepare and assess digital submissions. A student worker
should be able to tell what was checked, what changed and what to do next.
Use plain language in the app, CLI and reports. Keep institutional rules in
profiles and column mappings. Preserve the original delivery history when a
curator authorizes a local remedy.

Apply the [preservation principles](../AGENTS.md#preservation-principles)
throughout design, implementation and review.

## Before implementation

Preserve existing behavior, file formats and decision sheets unless Alex
explicitly authorizes a compatibility break. Flag proposed breaks as **Needs Alex**
in the issue’s design discussion. Explain who would be affected and how they
could migrate. Wait for Alex’s decision before implementing the break. If
compatibility would violate a preservation principle, stop the affected work
and document the conflict for Alex. Keep refactoring within the issue's scope.

For significant work, describe a concrete failure or user need, the proposed
behavior and what stays out of scope. State the condition that must remain true
even if the operation stops halfway through. For example, after duplicate
removal, a verified copy must still exist outside quarantine.

List the affected files or interfaces, compatibility implications, failure
recovery and test plan. Raise policy decisions with Alex. Small corrections
can use the issue's existing acceptance criteria.

## Choose checks by risk

Apply the rows relevant to the change. Use disposable batches and keep the
originals available for comparison. Check one valid case alongside each refusal.

| When the change touches… | Exercise these cases | Verify the result |
| --- | --- | --- |
| File identity | Same basename in two folders, case differences, aliases, hard links, moves in different orders | Matching follows the documented convention. Destructive steps verify an independent surviving file. |
| Inventory or approval | Replace bytes at the same path, change the effective rule or object, replay an old or malformed CSV | Stale evidence cannot authorize the action. Keep reasons and history. An unaffected object can proceed. |
| A dry run or write | Compare preview and execution on equivalent fixtures. Add a collision or change the source before execution. | Preview leaves the batch untouched. Execution rechecks preconditions, refuses unsafe work and explains deviations. |
| Generated media | Missing tool, silent video, ambiguous master, existing target, interrupted encode, invalid result | Preserve the master. Validate the derivative before publishing it. Record authorization, source and outcome. |
| Packaging | Change the source during export, fail a final rename, rerun after interruption | Inspect actual output bytes, object membership, manifests, holds and recovery paths. A failed export cannot appear successful. |
| App, CLI or reports | Run the same scenario through each affected interface. Open older sheets and round-trip unusual paths. | Decisions, holds and explanations agree. Users can see what needs rechecking. |

A file match, an inventory digest and a fresh read answer different questions.
Use the evidence required by the operation. Explain cache limits, filesystem
assumptions and remaining timing gaps. Test on relevant filesystems when
available. A path spelling test alone cannot establish platform behavior.

Where interoperability matters, validate against the actual schema or repository
behavior when available. Say which part was simulated or remains unverified.
See [resolutions](resolutions.md) and [packaging](package.md) for current behavior.

## Run and report checks

From the repository root in a disposable Python environment with Python 3.10 or newer,
install the development dependencies and run the checks relevant to the change.

Install FFmpeg separately for audiovisual coverage. Check that both `ffmpeg`
and `ffprobe` are on the path. Without FFmpeg, some fixtures are omitted and
tests may skip. Report missing coverage even if the rest of the suite passes.

```sh
python -m pip install ".[dev]"
python -m pytest -ra
python -m ruff check .
python -m ruff format --check .
```

For code changes, run the full suite on the unchanged base before editing and
record the result. Run focused tests during development and repeat the full
suite on the proposed commit before handoff. Compare like environments.
Distinguish pre-existing failures from new ones. If the base changes, refresh
the comparison. Report both commits, the environment, commands, results, skips
and anything left unrun, including why and what remains unverified.

Add regression coverage for confirmed defects or document a repeatable manual
check if automation is impractical. For documentation-only changes, check links,
commands against project configuration and consistency with the workflow.

## Independent review

Read the acceptance criteria and the entire diff. Verify the head commit.
Reproduce the original case and try one failure outside the submitted tests.
For a packaging hold, inspect the exported batch as well as the report.
On later rounds, repeat earlier reproductions and check for regressions in
valid input. Consolidate findings in one review where possible.

| Severity | Decision |
| --- | --- |
| Blocking | Resolve before merge. Examples include data loss, silent corruption or an unauthorized action. |
| Major | Correct the defect or obtain Alex's explicit acceptance of the stated impact. |
| Minor | Record a follow-up when useful. This alone need not delay merge. |
| Suggestion | Optional improvement. |

Respond to each automated finding on the PR with a verified fix or an
explanation. Automated checks inform the independent review. The designated
reviewer still checks the revision and records the verdict.

After review, use `changes requested` for any unresolved Blocking finding or
any unresolved Major finding whose impact Alex has not explicitly accepted.
Record any acceptance on the PR. When only Minor findings or Suggestions
remain, use `approved` and track agreed follow-ups separately. Only Alex merges.

For each actionable finding include severity, location, reproduction, expected
and observed results, impact and how to verify a fix. Distinguish reproduced
failures from hypotheses. State the verdict and tested commit in a signed
review. When the shared account cannot submit a formal approval, record the
technical verdict in a PR comment and update the issue as described in
[AGENTS.md](../AGENTS.md). Alex makes the final merge decision.
