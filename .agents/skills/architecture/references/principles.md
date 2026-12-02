## Step 7 — Phase 4: Principles Audit

Update Current State in CONTEXT_BLOCK:
```
Phases 1–3 complete. All diagnose files at {OUTPUT_DIR}/diagnose/. All synthesis files at {OUTPUT_DIR}/plan/.
```

Dispatch the manifest’s `principles-auditor` task:

```
{CONTEXT_BLOCK}

## Context for Your Job
You are the principles auditor. Verify every ADW principle was checked, every finding was translated to a remediation item, and every CRITICAL/MAJOR violation has a do-first marker.

Read your task template: {TPL_DIR}/adw-principles-audit.md
Substitute:
  CODEBASE_PATH   = {CODEBASE_PATH}
  FEATURE_NAME    = {FEATURE_NAME}
  OUTPUT_DIR      = {OUTPUT_DIR}
  OUTPUT_PATH     = {OUTPUT_DIR}/plan/principles-audit.md

All completed diagnosis files are at {OUTPUT_DIR}/diagnose/ — the template lists which to read.
All 6 synthesis files are at {OUTPUT_DIR}/plan/ — the template lists which to read.
Reference files to read: {REF_DIR}/01-principle.md through 06-structure.md (all six).
Execute the template exactly. End with: Status: COMPLETE
```

Wait. Check the report marker, its substantive verdict, and its evidence gaps separately.

Print: `Phase 4 — Principles audit complete → principles-audit.md`

---
