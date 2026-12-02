# Verification and recovery

## Audit and tests

When a changed error boundary warrants inspection, include the audit sections for the silent-failure hunter or log auditor. Their read-only reports identify source locations, user impact, and the fix or verification needed. Run independent audits in parallel after the applicable implementation reviews.

Use the test assessment role to check coverage and infrastructure against the changed journey. Route executable coverage to the tester or live runner, and design user scenarios with the scenario writers. The role methods in `workers/` contain the relevant test modes, infrastructure, and evidence standards.

When assessment identifies missing tests, capture the exact gap and compile a scoped correction with `attach-follow-up`. When tests fail, route test-only corrections to the test resolver in that follow-up spec. The resolver changes only its assigned test files and verifies the original failure again. A source defect goes to a builder. Infrastructure gaps remain explicit until the target environment is available. Apply the role’s retry limit and retain evidence from each failed attempt.

## Triage

Review phase notes after implementation, review, audits, and testing. Separate new work, planned amendments, justified deferrals, and issues that require escalation. Phase triage passes when outstanding work required for that phase is settled. Final triage additionally runs the repository’s applicable static checks and identifies pre-existing failures with evidence. Save the final report under `agent-outputs/planner/`.

## Resume

Read `next-actions --details` and reconcile each running task with its saved attempt and bound worker thread. Recover any completed output against the saved attempt. If the previous worker has exited and its work remains unsettled, requeue that exact attempt. Keep unrelated ready jobs moving within the current phase. Run the final convergence command after clean final triage.
