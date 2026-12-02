## Step 6 — Phase 3: Synthesize

Update Current State in CONTEXT_BLOCK:
```
Phases 1–2 complete. All 28 diagnose files at {OUTPUT_DIR}/diagnose/.
```

**Sub-wave A — 6 parallel synthesis agents**

```
{CONTEXT_BLOCK}

## Context for Your Job
You are the {category} synthesis agent.

Read your task template: {TPL_DIR}/{template}.md
Substitute:
  CODEBASE_PATH = {CODEBASE_PATH}
  FEATURE_NAME  = {FEATURE_NAME}
  OUTPUT_PATH   = {OUTPUT_DIR}/plan/{output}.md
  [PRIOR_FILE_N = {OUTPUT_DIR}/diagnose/{file}.jsonl — listed per agent below]
Reference files to read: {REF_DIR}/01-principle.md, 02-building-blocks.md, 03-observability.md, 05-construction.md
Execute the template exactly. End with: Status: COMPLETE
```

| Template | Output | PRIOR_FILE inputs (in order) |
|----------|--------|------------------------------|
| `synthesize-vocabulary-type.md` | `plan/synthesis-vocabulary-type.md` | diagnose/grep-test.jsonl, variable-audit.jsonl, glossary-alignment.jsonl, trace.jsonl, type-dissolution.jsonl, schema-derivation.jsonl |
| `synthesize-boundary.md` | `plan/synthesis-boundary.md` | diagnose/boundary-completeness.jsonl, endpoint-drillability.jsonl, interface-gaps.jsonl, orchestration-seam.jsonl, external-boundary.jsonl |
| `synthesize-structural.md` | `plan/synthesis-structural.md` | diagnose/size-distribution.jsonl, folder-organization.jsonl, index-file-shape.jsonl, naming-specificity.jsonl, composition-root.jsonl, responsibility-scatter.jsonl |
| `synthesize-coverage.md` | `plan/synthesis-coverage.md` | diagnose/dead-code.jsonl, decision-log.jsonl |
| `synthesize-frontend.md` | `plan/synthesis-frontend.md` | diagnose/frontend-prop-drilling.jsonl, frontend-render-boundary-correctness.jsonl, frontend-component-size-distribution.jsonl, frontend-dead-components.jsonl |
| `synthesize-test.md` | `plan/synthesis-test.md` | diagnose/test-architecture-tier-presence.jsonl, test-architecture-folder-mirror.jsonl, test-architecture-runner-coherence.jsonl, test-architecture-infrastructure-completeness.jsonl, test-architecture-mock-usage.jsonl, test-architecture-coverage-vs-journeys.jsonl, test-architecture-coverage-vs-mover.jsonl |

Spawn all 6 in a single parallel call. Wait. Verify each ends with `Status: COMPLETE`.

**Sub-wave B — ecosystem-handoff (after 6 syntheses complete)**

```
{CONTEXT_BLOCK}

## Context for Your Job
You are the ecosystem-handoff agent. Writes audit metadata for downstream skills.

Read your task template: {TPL_DIR}/ecosystem-handoff.md
Substitute:
  CODEBASE_PATH = {CODEBASE_PATH}
  CODEBASE_NAME = {CODEBASE_NAME}
  FEATURE_NAME  = {FEATURE_NAME}
  DATE_SLUG     = {DATE_SLUG}
  OUTPUT_DIR    = {OUTPUT_DIR}
  OUTPUT_PATH   = {OUTPUT_DIR}/plan/ecosystem-handoff.json
Execute the template exactly. Write a JSON object with `"status":"complete"`.
```

Wait. Parse the handoff JSON and verify its completion status.

**Sub-wave C — assemble-issues (after ecosystem-handoff completes)**

```
{CONTEXT_BLOCK}

## Context for Your Job
You are the issues assembly agent. Convert all diagnose findings into structured, enrichment-ready issue records.

Read your task template: {TPL_DIR}/assemble-issues.md
Substitute:
  CODEBASE_PATH = {CODEBASE_PATH}
  FEATURE_NAME  = {FEATURE_NAME}
  DIAGNOSE_DIR  = {OUTPUT_DIR}/diagnose
  ISSUES_DIR    = {OUTPUT_DIR}/issues
  OUTPUT_PATH   = {OUTPUT_DIR}/issues/issues.jsonl
Execute the template exactly. End with: Status: COMPLETE
```

Wait. Verify `{OUTPUT_DIR}/issues/issues.jsonl` exists and its last non-empty line parses as JSON with `"_summary":true` and `"status":"complete"`.

Print:
```
Phase 3 — Synthesize complete (8 outputs)
  Vocabulary + Type:  plan/synthesis-vocabulary-type.md
  Boundary:           plan/synthesis-boundary.md
  Structural:         plan/synthesis-structural.md
  Coverage:           plan/synthesis-coverage.md
  Frontend:           plan/synthesis-frontend.md
  Test architecture:  plan/synthesis-test.md
  Ecosystem handoff:  plan/ecosystem-handoff.json
  Issues:             issues/issues.jsonl  (+ issues/issues-{category}.jsonl ×6)
```

---
