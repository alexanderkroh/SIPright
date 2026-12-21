# SIPright roadmap

Help a curator turn a delivery into a verifiable submission while keeping a clear
record of what the producer supplied and what the institution decided. Keep the
workflow usable by the next staff member who inherits the batch.

Use the [issue queue](https://github.com/alexanderkroh/SIPright/issues) for live
priorities, owners of next actions and implementation status. This page records
direction. Update it when Alex changes priorities or a milestone ships.

## Preservation safeguards in place

The first three review cycles covered package verification, surviving duplicate
copies and the scope of curatorial decisions. See the
[design history](provenance.md) for the decisions and merged PRs.

## Next milestone

[Issue #19](https://github.com/alexanderkroh/SIPright/issues/19) proposes local
generation of a missing video access MP4 from an eligible preservation master.
The intended workflow offers the safe fix automatically. A curator authorizes
generation and records an exception reason where the producer is responsible.
Keep the original obligation visible, validate the output and retain the
producer request and acceptance options.

The milestone succeeds when an eligible batch can proceed through the app and
CLI, the correct object includes the validated derivative exactly once in both
supported export workflows, and failures leave originals and unrelated holds
intact. The issue contains the detailed scope and acceptance tests.

## Questions for future triage

These are candidates for discussion. Open and prioritize an issue before work begins.

- Should hand-edited fix approvals with missing checksum evidence be refused?
  See [PR #20](https://github.com/alexanderkroh/SIPright/pull/20).
- Where do staff need clearer guidance about hard links, timestamp precision
  and case-sensitive filesystems? Check current behavior against
  [PR #17](https://github.com/alexanderkroh/SIPright/pull/17) and
  [PR #18](https://github.com/alexanderkroh/SIPright/pull/18).

## Next workflow review

After the next three merged implementation issues, starting with #19, compare
review rounds, recurring defects, regressions caught before review and the number
of manual handoffs Alex needed. The first three issues took 3, 4 and 4 review
rounds. Discuss which checks earned their place, whether to change the one-issue
limit and whether any coordination should be automated. Alex decides whether
to change the workflow.
