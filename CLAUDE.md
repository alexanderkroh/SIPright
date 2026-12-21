# Claude's implementation guide

Read [AGENTS.md](AGENTS.md) first, including when starting from a GitHub chat.
It defines roles, queue order and handoffs. Use the [engineering guide](docs/engineering.md)
to choose tests for the change.

1. **Before editing**, check the live issue labels, accepted design decisions and
   latest review. If the issue is already underway, resume its branch. Confirm
   the base includes any prerequisite merges.
2. **Before a significant change**, post a short design proposal. Identify any
   choice that affects preservation, curator authority, existing decision sheets
   or package compatibility. Give a recommendation and explain the tradeoff.
3. **During implementation**, reproduce defects with disposable fixtures. Add a
   regression test that fails on the old code when practical. Keep fixes on the
   issue's branch. Raise newly discovered work separately.
4. **Before review**, inspect the entire diff, try to disprove the proposed fix,
   and check a nearby valid workflow. Complete the [PR template](.github/pull_request_template.md)
   even if the GitHub client opens a blank description.
5. **On revision**, answer each finding with the commit and test that address it,
   or explain any disagreement with evidence. Rerun affected checks, report the
   new head and update the issue label.

For a review of documentation written by another agent, flag conflicting
instructions, missing decisions and unnecessary work. Leave the merge to Alex.
