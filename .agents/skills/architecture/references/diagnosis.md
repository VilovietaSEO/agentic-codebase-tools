## Step 5 — Phase 2: Diagnose

Update Current State in CONTEXT_BLOCK:
```
Phase 1 complete. All 36 inventory files at {OUTPUT_DIR}/inventory/.
```

Dispatch the initial 29 tasks as one eligible wave within the runtime's worker limit. Run `diagnose-type-dissolution` after the trace dependency completes.

If a graph for the target revision is already available, share its reference with workers tracing callers or execution boundaries. Workers can query the same graph in parallel and confirm material links in source. Each worker records the evidence in its assigned diagnostic output and follows source directly where graph coverage ends.

**Canonical brief format for all diagnose agents:**

```
{CONTEXT_BLOCK}

## Context for Your Job
You are the {agent-name} diagnostic agent.

Read your task template: {TPL_DIR}/{template}.md
Substitute:
  CODEBASE_PATH = {CODEBASE_PATH}
  FEATURE_NAME  = {FEATURE_NAME}
  CODEBASE_NAME = {CODEBASE_NAME}
  INV_DIR       = {OUTPUT_DIR}/inventory
  OUTPUT_PATH   = {OUTPUT_DIR}/diagnose/{output}.jsonl
  [PRIOR_FILE_N = {OUTPUT_DIR}/inventory/{file}.jsonl  — only for agents listed below]

Reference files to read: {REF_DIR}/{refs}.md
Execute the template exactly. End with a _summary JSON line with status "complete", "not_applicable", or "needs_more_context".
```

**Sub-wave A — 29 parallel agents**

| Template | Output | PRIOR_FILE substitutions | Refs |
|----------|--------|--------------------------|------|
| `diagnose-grep-test.md` | `diagnose/grep-test.jsonl` | — | 01, 02, 04 |
| `diagnose-variable-audit.md` | `diagnose/variable-audit.jsonl` | — | 01, 02, 04 |
| `diagnose-glossary-alignment.md` | `diagnose/glossary-alignment.jsonl` | — | 01, 02 |
| `diagnose-trace.md` | `diagnose/trace.jsonl` | — | 01, 02, 04 |
| `diagnose-schema-derivation.md` | `diagnose/schema-derivation.jsonl` | — | 01, 02 |
| `diagnose-boundary-completeness.md` | `diagnose/boundary-completeness.jsonl` | — | 01, 02, 03 |
| `diagnose-endpoint-drillability.md` | `diagnose/endpoint-drillability.jsonl` | PRIOR_FILE_1=inventory/entry-points.jsonl | 01, 03 |
| `diagnose-interface-gaps.md` | `diagnose/interface-gaps.jsonl` | PRIOR_FILE_1=inventory/interfaces.jsonl, PRIOR_FILE_2=inventory/classes.jsonl | 01, 02 |
| `diagnose-orchestration-seam.md` | `diagnose/orchestration-seam.jsonl` | — | 01, 02, 03 |
| `diagnose-external-boundary.md` | `diagnose/external-boundary.jsonl` | — | 01, 02, 03 |
| `diagnose-size-distribution.md` | `diagnose/size-distribution.jsonl` | — | 01, 06 |
| `diagnose-folder-organization.md` | `diagnose/folder-organization.jsonl` | — | 01, 06 |
| `diagnose-index-file-shape.md` | `diagnose/index-file-shape.jsonl` | — | 01, 06 |
| `diagnose-naming-specificity.md` | `diagnose/naming-specificity.jsonl` | — | 01, 06 |
| `diagnose-composition-root.md` | `diagnose/composition-root.jsonl` | — | 01, 06 |
| `diagnose-scatter.md` | `diagnose/responsibility-scatter.jsonl` | — | 01, 02, 04 |
| `diagnose-dead-code.md` | `diagnose/dead-code.jsonl` | — | 01, 02, 04 |
| `diagnose-decision-log.md` | `diagnose/decision-log.jsonl` | — | 01 |
| `diagnose-frontend-prop-drilling.md` | `diagnose/frontend-prop-drilling.jsonl` | PRIOR_FILE_1=inventory/frontend-components.jsonl | 01, 02, 04 |
| `diagnose-frontend-render-boundary-correctness.md` | `diagnose/frontend-render-boundary-correctness.jsonl` | PRIOR_FILE_1=inventory/frontend-render-boundaries.jsonl, PRIOR_FILE_2=inventory/frontend-components.jsonl | 01, 02, 04 |
| `diagnose-frontend-component-size-distribution.md` | `diagnose/frontend-component-size-distribution.jsonl` | PRIOR_FILE_1=inventory/frontend-components.jsonl | 01, 02, 06 |
| `diagnose-frontend-dead-components.md` | `diagnose/frontend-dead-components.jsonl` | PRIOR_FILE_1=inventory/frontend-components.jsonl | 01, 02, 04 |
| `diagnose-test-architecture-tier-presence.md` | `diagnose/test-architecture-tier-presence.jsonl` | PRIOR_FILE_1=inventory/tests.jsonl | 01, 02, 04 |
| `diagnose-test-architecture-folder-mirror.md` | `diagnose/test-architecture-folder-mirror.jsonl` | PRIOR_FILE_1=inventory/tests.jsonl, PRIOR_FILE_2=inventory/file-structure.jsonl | 01, 02, 04 |
| `diagnose-test-architecture-runner-coherence.md` | `diagnose/test-architecture-runner-coherence.jsonl` | PRIOR_FILE_1=inventory/tests.jsonl | 01, 02 |
| `diagnose-test-architecture-infrastructure-completeness.md` | `diagnose/test-architecture-infrastructure-completeness.jsonl` | PRIOR_FILE_1=inventory/tests.jsonl | 01, 02 |
| `diagnose-test-architecture-mock-usage.md` | `diagnose/test-architecture-mock-usage.jsonl` | PRIOR_FILE_1=inventory/tests.jsonl | 01, 02, 04 |
| `diagnose-test-architecture-coverage-vs-journeys.md` | `diagnose/test-architecture-coverage-vs-journeys.jsonl` | PRIOR_FILE_1=inventory/test-surface.jsonl | 01, 02, 04 |
| `diagnose-test-architecture-coverage-vs-mover.md` | `diagnose/test-architecture-coverage-vs-mover.jsonl` | PRIOR_FILE_1=inventory/test-surface.jsonl | 01, 02, 04 |

Wait for all 29. Verify each output ends with `_summary` with `status="complete"` or `status="not_applicable"`.

**Sub-wave B — type-dissolution (after trace completes)**

```
{CONTEXT_BLOCK}

## Context for Your Job
You are the type-dissolution diagnostic agent. This runs after diagnose-trace because it consumes trace output.

Read your task template: {TPL_DIR}/diagnose-type-dissolution.md
Substitute:
  CODEBASE_PATH = {CODEBASE_PATH}
  FEATURE_NAME  = {FEATURE_NAME}
  INV_DIR       = {OUTPUT_DIR}/inventory
  OUTPUT_PATH   = {OUTPUT_DIR}/diagnose/type-dissolution.jsonl
  PRIOR_FILE_1  = {OUTPUT_DIR}/diagnose/trace.jsonl
Reference files to read: {REF_DIR}/01-principle.md, 02-building-blocks.md, 04-diagnostics.md
Execute the template exactly.
```

Wait. Verify output ends with `_summary` with `status="complete"` or `status="not_applicable"`.

Print:
```
Phase 2 — Diagnose complete (30 outputs across 8 categories)
  Vocabulary:    grep-test · variable-audit · glossary-alignment
  Type integrity: trace · type-dissolution · schema-derivation
  Boundary:      boundary-completeness · endpoint-drillability · interface-gaps · orchestration-seam · external-boundary
  Structure:     size-distribution · folder-organization · index-file-shape · naming-specificity · composition-root
  Responsibility: responsibility-scatter
  Coverage:      dead-code · decision-log
  Frontend:      frontend-prop-drilling · frontend-render-boundary-correctness · frontend-component-size-distribution · frontend-dead-components
  Test arch:     tier-presence · folder-mirror · runner-coherence · infrastructure-completeness · mock-usage · coverage-vs-journeys · coverage-vs-mover
```

---
