## Step 8 — Persist Architecture Findings To Audit DB

Run architecture ingestion from the target codebase root:

```bash
CODEX_AGENT_ROOT="{CODEBASE_PATH}" npm run -s audit -- architecture ingest \
  --codebase "{CODEBASE_SLUG}" \
  --feature "{FEATURE_NAME}" \
  --git-sha "{GIT_SHA}" \
  --output-dir "{OUTPUT_DIR}" \
  --mode "{MODE}"
```

This step is required for all modes except `inventory`. It creates or updates the codebase row, creates a completed audit row with `output_path={OUTPUT_DIR}`, and stores confirmed CRITICAL, MAJOR, and MINOR issues as DB findings. Match the inserted count to the confirmed issues in the verification artifact.

Verify the command prints JSON with:

```json
{"ok":true,"audit_id":123,"findings_inserted":1}
```

Read back the completed audit with `npm run -s audit -- audits list --codebase "{CODEBASE_SLUG}" --status complete --limit 3` from the same target. Match the receipt’s audit ID and output directory. Resolve relative stored paths against the target root. After an interrupted ingest, check for a completed record for this output before repeating the write.

If ingestion fails, report:

```text
BLOCKED — architecture DB ingest failed — {OUTPUT_DIR}
```

Do not report the architecture run complete until DB ingestion succeeds or the user explicitly accepts a file-only audit.

Print: `Phase 4c — Persist complete → audit.db audit_id={audit_id}`

---

## Step 9 — Final Review

Read these outputs:
```
{OUTPUT_DIR}/plan/synthesis-vocabulary-type.md  ← extract _summary (findings_total, remediation_items)
{OUTPUT_DIR}/plan/synthesis-boundary.md
{OUTPUT_DIR}/plan/synthesis-structural.md
{OUTPUT_DIR}/plan/synthesis-coverage.md
{OUTPUT_DIR}/plan/synthesis-frontend.md         ← may be empty on non-frontend
{OUTPUT_DIR}/plan/synthesis-test.md
{OUTPUT_DIR}/plan/principles-audit.md           ← extract Final Verdict
```

Check against the quality bar at `{REF_DIR}/final-spec-example.md`:
1. Do synthesis files have specific remediation items — each with file:line, exact action, acceptance criterion?
2. Does principles-audit return COMPLETE verdict (≥90% COVERED/CLEAN)?
3. Are there FINDING_MISSING items — violations found but not in the remediation plan?
4. Are CRITICAL items (unguarded entry points, type dissolution at boundaries) marked as do-first?

Flag failures as `REVIEW NEEDED: {specific gap}`. Do not block — surface in report and let convert-to-spec proceed.

---
