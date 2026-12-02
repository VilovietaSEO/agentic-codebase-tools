# Managed execution audit

Use a short plan name and identify the journey and revision before dispatch. Add Architecture evidence or a Code Graph snapshot when it covers the same target. Verify findings from source or an authorized runtime exercise.

```sh
npm run -s orchestrate -- start-integrity --plan-name <name> --journey '<entrypoint and intended outcome>' --revision <revision>
npm run -s orchestrate -- next-actions --plan-name <name>
npm run -s orchestrate -- claim --plan-name <name> --limit <free-worker-slots>
```

Use the [orchestration commands](../../task-orchestration/references/managed-run.md) to bind worker threads, read briefs, record evidence, settle results, retry, and complete the audit. Dispatch each ready independent job to its named role. When a branch is blocked, inspect its receipt and use the attempt-specific retry once the cause is resolved. Keep unrelated branches moving. To resume, use `next-actions --details` and reconcile the saved worker threads.

Pass `--architecture <path>` for accepted Architecture artifacts and `--graph <path>` for a [Code Graph snapshot](../../code-graph/SKILL.md). Verify their source revision and use graph queries to locate the relevant boundaries.

A completed review is in `design/spec-review.md`. For remediation, run Task Orchestration with a distinct implementation plan name and the audit run path as its `--plan-root`. The reviewed `spec/universal-spec.md` must describe actual implementation work. A reviewed `# No changes required` report ends the audit.

## Worker procedure

Use `orchestrate brief` to get the method, required inputs, assigned artifact, and receipt path. Read and record the required inputs with `record-evidence --read`. Keep findings tied to observable evidence and label source, fixture, and runtime verification separately. Write only the assigned artifact and receipt. Record the artifact with `record-evidence --mutation` when the brief lists it under `filesExpected`.

- JSONL uses one object per observation and a final object such as `{"_summary":true,"status":"complete","count":2}`. For an inapplicable surface, use `{"_summary":true,"status":"not_applicable","count":0,"reason":"..."}`. Use `empty` when an applicable check returned zero observations, with a reason and count of zero.
- JSON uses an object with `"status":"complete"` and cites the source reports.
- Markdown artifacts end with `Status: COMPLETE`. The spec-review job uses one file for both its result and receipt.
- Start each receipt with `Attempt: <token>`. End with `Status: COMPLETE` for evidence work, `Status: PASS` for a passing review, or `Status: BLOCKED` or `Status: FAIL` with the cause and evidence before that line.

Return the receipt path and outcome. The coordinator settles the attempt after reading the child result.
