## Step 11 — Report

```
Architecture Audit Complete

Codebase:  {CODEBASE_PATH}
Feature:   {FEATURE_NAME}
Output:    {OUTPUT_DIR}

Phase 1 — Inventory:   36 files written
Phase 2 — Diagnose:    30 files written across 8 categories
Phase 3 — Synthesize:  synthesis-vocabulary-type.md · synthesis-boundary.md · synthesis-structural.md · synthesis-coverage.md · synthesis-frontend.md · synthesis-test.md · ecosystem-handoff.json
Phase 3c — Issues:     issues/issues.jsonl  (N total: C CRITICAL, M MAJOR, O MINOR, P NOTE)
Phase 4 — Audit:       principles-audit.md
Phase 4b — Verified:   issues/finding-verification.jsonl (confirmed, refuted, unresolved)
Phase 4b — Enriched:   issues/issues-enriched.jsonl  (N on critical journeys)
Phase 4c — Persisted:  audit.db audit_id={audit_id}, findings_inserted={N}
[Phase 5 — Spec:       universal-spec.md]

[Synthesis Summary: N total findings — findings_total + remediation_items per synthesis file]
[Final Verdict from principles-audit.md]

Review flags: {N} (or "none")
{list any REVIEW NEEDED items}

Next:
  /task-orchestration convert-to-tasks {plan-name}
  (spec lives at {OUTPUT_DIR}/spec/universal-spec.md)
```

If any phase was blocked: report `BLOCKED — {agent} — {output file}` instead of complete.

Audit completion means the findings are ready for action. Report remediation completion from the verified finding statuses and the action ledger. List any confirmed findings still open, including minor issues, even when every compiled job is complete.
