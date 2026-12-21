# Claude's implementation checklist

Start with [AGENTS.md](AGENTS.md), including in a fresh GitHub chat.

1. Check the live issue, latest review and [queue rules](AGENTS.md#move-one-implementation-issue-at-a-time).
   Resume the existing branch when revising work. Confirm prerequisite merges.
2. Follow the [design process](docs/engineering.md#before-implementation).
   Challenge questionable assumptions before building on them.
3. [Record the baseline](docs/engineering.md#run-and-report-checks). For a defect,
   prefer a separate commit containing the failing regression test before the
   fix when practical. Report the observed failure and the passing result.
4. Inspect the entire diff against the [risk checks](docs/engineering.md#choose-checks-by-risk).
   Complete the [PR template](.github/pull_request_template.md) even if the
   client opens a blank description.
5. Address each [review finding](docs/engineering.md#independent-review) with
   the relevant commit and verification or a reasoned disagreement. Follow the
   [handoff instructions](AGENTS.md#keep-the-record-useful).

When reviewing another agent's documentation, flag conflicting guidance,
missing decisions and unnecessary work. Leave the merge to Alex.
