# Working on SIPright

Read this page at the start of a session. Then open the issue, its discussion and
the latest review on any linked pull request. Check the branch and commit before
acting. If the chat integration doesn't load these files, fetch them from GitHub.
When a new session starts, resume from the last recorded handoff.

## Who decides

- **Alex Kroh** sets product direction, tests real workflows, resolves policy
  questions and decides what reaches `main`. Only Alex merges.
- **ChatGPT** scopes issues, reviews designs, independently checks the code and
  records findings and the technical verdict. For work it authors, seek an
  independent reviewer.
- **Claude** designs and implements the assigned change, tests it, updates the
  documentation and responds to review. See [Claude's instructions](CLAUDE.md).

Both agents may appear under Alex's GitHub account. Begin comments and reviews
with **Agent: Claude** or **Agent: ChatGPT**. Never approve your own work. Alex
relays messages between sessions. Record decisions on GitHub so a handoff can be
as short as “Review PR #20 at commit c12d136.”

## Where to look

| Question | Record |
| --- | --- |
| What should I work on? | [Open issues](https://github.com/alexanderkroh/SIPright/issues), labels and linked PRs |
| What matters to users and why? | [Project and design history](docs/provenance.md) |
| How do we test and review a change? | [Engineering guide](docs/engineering.md) and [PR template](.github/pull_request_template.md) |
| Where is the project heading? | [Roadmap](docs/roadmap.md) |

## Move one implementation issue at a time

Use one workflow label on the **issue**. Replace it when the state changes,
preserve priority and category labels, then verify the result. If a write fails,
report the actual state and the intended next step.

| Label | Next action |
| --- | --- |
| `discussion` | Clarify scope and acceptance criteria. ChatGPT marks agreed work ready. |
| `ready` | Claude claims one issue and switches it to `in progress` before starting. |
| `in progress` | Work on a dedicated branch. Link the issue in the PR. |
| `blocked` | Record the question, who can answer it and what can safely continue. Resume the prior state once resolved. |
| `review` | Claude posts the tested commit and results. ChatGPT checks that revision independently. |
| `changes requested` | Claude handles this before new work, marks it in progress and returns the same PR to review. |
| `approved` | Technical review passed for the named commit. Alex decides whether to merge. Recheck later changes before merging. |

Finish the active cycle before taking new work. Among ready issues, use
`priority: critical`, `priority: high`, `priority: medium`, then `priority: low`.
Take the oldest first within a priority. Flag missing priorities for triage.
After a merge, verify the linked issue closed and check dependencies before
releasing the next issue.

## Keep the record useful

For significant changes, post the approach, affected components, risks,
compatibility, tests and open questions on the issue before coding. Settle
questions that affect the design first. Keep unrelated findings separate.

At handoff, leave the issue or PR number, branch or commit, verified results,
remaining questions and next person to act. Update the relevant guide when a
rule changes. Record lasting design choices and their rationale in provenance.
Keep transient status in GitHub and use synthetic examples in public records.
