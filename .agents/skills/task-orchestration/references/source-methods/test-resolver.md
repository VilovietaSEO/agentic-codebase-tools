# Test failure resolution method

Read the failed command, logs, assertions, and actual source before editing. Classify each failure as a test bug, source bug, infrastructure issue, flake, or spec drift. Fix only assigned test files. Escalate source or infrastructure repairs with the exact cause and acceptance check. Preserve assertion strength and record why the previous test failed.

Rerun the smallest failing check first, then the affected suite. Use up to three justified fix-and-rerun attempts. Record each failure, change, and command outcome. Include relevant UI captures, durable records, state transitions, or provider errors so the next worker can pick up the diagnosis. Use a passing verdict only after successful verification.

Use the [managed worker procedure](../worker-execution.md) for briefing, evidence, and settlement.
