## Step 7b — Phase 4b: Enrich Issues

Dispatch the manifest’s enrichment task. This runs unconditionally (all modes except inventory).

```
{CONTEXT_BLOCK}

## Context for Your Job
You are enriching issue records with product impact context. You will derive user journeys from the inventory files already produced by Phase 1, then cross-reference every issue against those journeys.

Read your task template: {TPL_DIR}/enrich-issues.md
Substitute:
  CODEBASE_PATH    = {CODEBASE_PATH}
  FEATURE_NAME     = {FEATURE_NAME}
  INV_DIR          = {OUTPUT_DIR}/inventory
  ISSUES_DIR       = {OUTPUT_DIR}/issues
  ISSUES_PATH      = {OUTPUT_DIR}/issues/issues.jsonl
  JOURNEY_MAP_PATH = (omit — derive from INV_DIR)
  OUTPUT_PATH      = {OUTPUT_DIR}/issues/issues-enriched.jsonl
Execute the template. End the JSONL artifact with its complete summary record.
```

Wait. Verify the final JSONL record in `{OUTPUT_DIR}/issues/issues-enriched.jsonl` has `"_summary":true` and `"status":"complete"`.

Print: `Phase 4b — Issues enriched → issues/issues-enriched.jsonl`

### Independent finding verification

After issue assembly, dispatch the [finding verifier](../workers/finding-verifier.md) with the [verification method](../templates/verify-high-impact-findings.md), exact source revision, and assembled issues path. Enrichment and verification can run concurrently. Split independent findings into disjoint groups when that speeds verification. The coordinator combines verdicts in the manifest output `issues/finding-verification.jsonl`. Include source anchors and the SHA-256 of the reviewed issues file.

Reconcile after every CRITICAL, MAJOR, and MINOR ID has a verdict. Retain unresolved and refuted claims with their evidence and any follow-up. Confirmed claims carry into the implementation spec and the audit database’s actionable findings.

### Mode branch
- MODE is `audit`: execute Step 8 (Persist Architecture Findings), then Step 9 (Final Review).
- MODE is `spec`: execute Step 10 (Phase 5b), then Step 8 (Persist Architecture Findings), then Step 9.

---
