# Specialist review of a Universal Spec

Select the lanes whose boundaries the proposed change touches. Record that selection during preflight. Each worker gets the exact spec path and hash, its lane, the affected user or system journey, relevant source and audit evidence, and an exclusive result path. Start eligible lanes in parallel against the same spec revision.

| Lane | Trigger and review question |
| --- | --- |
| Runtime | Work changes lifecycle, async jobs, process or service handoffs, or recovery. Use the [Execution Integrity method](../../execution-integrity/SKILL.md) to test whether the spec accounts for races, retries, cancellation, restart, stale workers, and observable failure. |
| Trust | Work changes authority, protected data, credentials, or a trust boundary. Trace the principal, protected operation, permission decision, input validation, and sensitive-data handling. Check denied and cross-scope cases. |
| Data | Work changes durable writes, schemas, or migration. Check invariants, transaction scope, concurrency, idempotent replay, compatibility, and recovery or rollback using existing data. |
| UI | Work changes an operated user journey. Check keyboard and focus behavior, accessible names and feedback, responsive parity, and loading, empty, error, and recovery states. Specify the operated verification needed. |

Review applicable sections against the source behavior. Give each finding a spec section and evidence anchor, the consequence, and the smallest correction and verification that resolve it. Label predicted behavior separately from observed behavior. A missing material input is a blocking finding.

Write the result to the assigned `design/review-<lane>.md`. Include a line `Spec SHA256: <hash>` and finish with `STATUS: PASS` or `STATUS: FAIL`. Save the reason and exact gap on failure. Revised specs need passing receipts for the new hash. The final spec reviewer checks the results and the general spec checklist before handoff.
