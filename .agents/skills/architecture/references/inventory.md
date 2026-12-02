## Step 4 — Phase 1: Inventory

Dispatch the initial 35 tasks as one eligible wave within the runtime's worker limit. Each brief combines the shared context and the task-specific section below.

**Canonical brief format for all inventory agents:**

```
{CONTEXT_BLOCK with Current State = "Phase 1 inventory. No prior phases complete."}

## Context for Your Job
You are the {agent-name} inventory agent.

Read your task template: {TPL_DIR}/{template}.md
Substitute these values when executing the template:
  CODEBASE_PATH = {CODEBASE_PATH}
  FEATURE_NAME  = {FEATURE_NAME}
  CODEBASE_NAME = {CODEBASE_NAME}
  OUTPUT_PATH   = {OUTPUT_DIR}/inventory/{output}.jsonl

Reference files to read before executing:
  {REF_DIR}/{ref-01}.md
  {REF_DIR}/{ref-02}.md
  ...

Execute the template exactly. Write output to OUTPUT_PATH. End with a _summary JSON line with status "complete", "not_applicable", or "needs_more_context".
```

**Group A — Structure (9 agents)**

| Template | Output | Reference files |
|----------|--------|----------------|
| `inventory-enums.md` | `inventory/enums.jsonl` | 01, 02, 04 |
| `inventory-classes.md` | `inventory/classes.jsonl` | 01, 02, 04 |
| `inventory-structures.md` | `inventory/structures.jsonl` | 01, 02 |
| `inventory-schemas.md` | `inventory/schemas.jsonl` | 01, 02 |
| `inventory-types.md` | `inventory/types.jsonl` | 01, 02 |
| `inventory-interfaces.md` | `inventory/interfaces.jsonl` | 01, 02 |
| `inventory-entry-points.md` | `inventory/entry-points.jsonl` | 01, 02, 03 |
| `inventory-folder-structure.md` | `inventory/folder-structure.jsonl` | 01, 06 |
| `inventory-file-structure.md` | `inventory/file-structure.jsonl` | 01, 06 |

**Group B — Type system (6 agents)**

| Template | Output | Reference files |
|----------|--------|----------------|
| `inventory-type-aliases.md` | `inventory/type-aliases.jsonl` | 01, 02 |
| `inventory-type-dissolution.md` | `inventory/type-dissolution.jsonl` | 01, 02, 04 |
| `inventory-type-operations.md` | `inventory/type-operations.jsonl` | 01, 02 |
| `inventory-result-types.md` | `inventory/result-types.jsonl` | 01, 02, 03 |
| `inventory-data-transfer-objects.md` | `inventory/data-transfer-objects.jsonl` | 01, 02 |
| `inventory-domain-models.md` | `inventory/domain-models.jsonl` | 01, 02 |

**Group C — Observability (4 agents)**

| Template | Output | Reference files |
|----------|--------|----------------|
| `inventory-observability.md` | `inventory/observability.jsonl` | 01, 03 |
| `inventory-log-calls.md` | `inventory/log-calls.jsonl` | 01, 03 |
| `inventory-metric-emissions.md` | `inventory/metric-emissions.jsonl` | 01, 03 |
| `inventory-trace-spans.md` | `inventory/trace-spans.jsonl` | 01, 03 |

**Group D — Error handling (3 agents)**

| Template | Output | Reference files |
|----------|--------|----------------|
| `inventory-error-types.md` | `inventory/error-types.jsonl` | 01, 02 |
| `inventory-error-reports.md` | `inventory/error-reports.jsonl` | 01, 02, 03 |
| `inventory-try-catch-flow.md` | `inventory/try-catch-flow.jsonl` | 01, 02 |

**Group E — Dependencies (2 agents)**

| Template | Output | Reference files |
|----------|--------|----------------|
| `inventory-external-imports.md` | `inventory/external-imports.jsonl` | 01, 02 |
| `inventory-internal-imports.md` | `inventory/internal-imports.jsonl` | 01, 02 |

**Group F — Patterns (7 agents)**

| Template | Output | Reference files |
|----------|--------|----------------|
| `inventory-magic-numbers.md` | `inventory/magic-numbers.jsonl` | 01, 02 |
| `inventory-magic-strings.md` | `inventory/magic-strings.jsonl` | 01, 02 |
| `inventory-config.md` | `inventory/config.jsonl` | 01, 02 |
| `inventory-tests.md` | `inventory/tests.jsonl` | 01, 02, 04 |
| `inventory-state-shapes.md` | `inventory/state-shapes.jsonl` | 01, 02 |
| `inventory-event-shapes.md` | `inventory/event-shapes.jsonl` | 01, 02 |
| `inventory-feature-flags.md` | `inventory/feature-flags.jsonl` | 01, 02 |

**Group G — Frontend (4 agents)**

| Template | Output | Reference files |
|----------|--------|----------------|
| `inventory-frontend-components.md` | `inventory/frontend-components.jsonl` | 01, 02, 06 |
| `inventory-frontend-hooks.md` | `inventory/frontend-hooks.jsonl` | 01, 02, 06 |
| `inventory-frontend-state.md` | `inventory/frontend-state.jsonl` | 01, 02 |
| `inventory-frontend-render-boundaries.md` | `inventory/frontend-render-boundaries.jsonl` | 01, 02, 06 |

Before dispatching the dependent check, verify all initial outputs. The last non-empty line must parse as JSON with `"_summary":true` and a supported terminal status (`complete` or `not_applicable`). If a worker returns `"status":"needs_more_context"`, surface the reason and stop.

**Group H — Test Architecture (1 agent, after parallel wave)**

`inventory-test-surface.md` depends on three outputs from the parallel wave. Spawn after all 35 complete.

Brief Context for Your Job:
```
You are the test-surface inventory agent.
Read your task template: {TPL_DIR}/inventory-test-surface.md
Substitute:
  CODEBASE_PATH = {CODEBASE_PATH}
  FEATURE_NAME  = {FEATURE_NAME}
  CODEBASE_NAME = {CODEBASE_NAME}
  OUTPUT_PATH   = {OUTPUT_DIR}/inventory/test-surface.jsonl
  PRIOR_FILE_1  = {OUTPUT_DIR}/inventory/tests.jsonl
  PRIOR_FILE_2  = {OUTPUT_DIR}/inventory/entry-points.jsonl
  PRIOR_FILE_3  = {OUTPUT_DIR}/inventory/file-structure.jsonl
  PRIOR_FILE_4  = {OUTPUT_DIR}/inventory/frontend-components.jsonl  (use [ -f ] guard — safe if absent)
Reference files to read: {REF_DIR}/01-principle.md, 02-building-blocks.md, 04-diagnostics.md
Execute the template exactly.
```

Wait. Verify output ends with `_summary` with `status="complete"` or `status="not_applicable"`.

Print:
```
Phase 1 — Inventory complete (36 outputs)
  Structure:    enums · classes · structures · schemas · types · interfaces · entry-points · folder-structure · file-structure
  Type system:  type-aliases · type-dissolution · type-operations · result-types · data-transfer-objects · domain-models
  Observability: observability · log-calls · metric-emissions · trace-spans
  Errors:       error-types · error-reports · try-catch-flow
  Dependencies: external-imports · internal-imports
  Patterns:     magic-numbers · magic-strings · config · tests · state-shapes · event-shapes · feature-flags
  Frontend:     frontend-components · frontend-hooks · frontend-state · frontend-render-boundaries
  Test arch:    test-surface
```

### Mode check
If MODE is `inventory`: go directly to the report.

---
