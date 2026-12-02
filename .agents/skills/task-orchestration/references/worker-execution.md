# Managed worker procedure

The coordinator provides one claimed task ID and attempt token, the plan and target root, the shared context path, and the report path. It supplies the role and any assigned workspace boundaries. The worker reads the task with `npm run -s orchestrate -- brief --plan-name <plan> --task-id <id> --attempt <token>`.

Read the assigned section and `AGENT_SYSTEM.md`. Batch the required source reads before modifying or deleting their files. Batch changed files after the work:

```sh
npm run -s orchestrate -- record-evidence --plan-name <plan> --task-id <id> --attempt <token> --read <file> <file>
npm run -s orchestrate -- record-evidence --plan-name <plan> --task-id <id> --attempt <token> --mutation <file> <file>
```

Work only within the assignment. Other workers may be active. Run the exact verification from the brief when applicable. Preserve source and test evidence in the assigned report, and include assumptions, changes, failures, and unresolved concerns. Start the report with `Attempt: <token>`. Builders, testers, live runners, and test resolvers include a `Verification: <check performed and outcome>` line before a passing verdict.

End the report with the terminal marker for the assignment. Builders and scenario writers use `Status: COMPLETE`. Paired reviewers, test assessment, and test execution use `Status: PASS`. Auditors may use `Status: ISSUES_FOUND` with source-backed findings. Test resolvers use `Status: RESOLVED`. Triage uses `Triage: CLEAN`. When the work fails or is blocked, preserve the reason before the final `Status: FAIL`, `Status: BLOCKED`, or `Triage: BLOCKED` marker.

The coordinator claims and settles managed task state. It reads the worker signal and report, closes the child, and consumes the result. End the worker response with the supplied lifecycle signal and exact output path.
