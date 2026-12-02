## Arguments

```
$ARGUMENTS: <codebase-path> [feature-name]

codebase-path  — absolute path to the codebase root (required)
feature-name   — name of the feature or domain to audit (optional; defaults to "full codebase")
```

---

## Step 1 — Parse Arguments and Resolve Mode

Parse $ARGUMENTS as flexible natural language. Extract these variables in order:

### CODEBASE_PATH
Required. Must be an absolute path. Verify it exists:
```bash
ls "{CODEBASE_PATH}/src" 2>/dev/null || ls "{CODEBASE_PATH}" 2>/dev/null
```
If path does not exist: stop — `Architecture cannot start — path does not exist: {CODEBASE_PATH}`

### FEATURE_NAME and FEATURE_PATH
Optional. Defaults to `"full codebase"` / `null`.

Natural language patterns that indicate feature scope:
- "around the cache feature" → FEATURE_NAME=cache
- "isolate the theme settings feature" → FEATURE_NAME=theme-settings
- "just src/services/cache" → FEATURE_PATH=src/services/cache, FEATURE_NAME=cache
- "feature <name>" or "--feature <name>" → FEATURE_NAME=<name>

If FEATURE_NAME given but FEATURE_PATH null, attempt to derive:
```bash
find "{CODEBASE_PATH}/src" -type d -name "*{FEATURE_NAME}*" | head -3
```
Use first match as FEATURE_PATH if found. Otherwise FEATURE_PATH remains null.

### MODE
One of: `inventory | audit | spec`. Default: `audit`.

| Pattern | MODE |
|---------|------|
| "only inventory" / "just inventory" / "--inventory" / "--only-inventory" | inventory |
| "spec" / "convert to spec" / "--spec" / "universal spec" | spec |
| (no match / default) | audit |

### Derived variables
```
CODEBASE_NAME  — last path segment of CODEBASE_PATH
CODEBASE_SLUG  — CODEBASE_NAME lowercase, spaces/underscores/punctuation → hyphens
DATE_SLUG      — today's date: YYYY-MM-DD
FEATURE_SLUG   — FEATURE_NAME lowercase, spaces/underscores → hyphens
OUTPUT_DIR     — {CODEBASE_PATH}/.agents/runs/architecture/{DATE_SLUG}-{FEATURE_SLUG}/
INV_DIR        — {OUTPUT_DIR}/inventory
DIAGNOSE_DIR   — {OUTPUT_DIR}/diagnose
ISSUES_DIR     — {OUTPUT_DIR}/issues
REF_DIR        — ./.agents/skills/architecture/reference
TPL_DIR        — ./.agents/skills/architecture/templates
```

### Resolve CODEBASE_SLUG from audit.db
```bash
npm run -s audit -- codebases list
```
Resolve a relative `path` against CODEBASE_PATH. Find the row whose resolved path matches CODEBASE_PATH or whose name matches CODEBASE_NAME. Store as CODEBASE_SLUG. If not found:
```bash
npm run -s audit -- codebases add \
  --slug "{CODEBASE_SLUG}" \
  --name "{CODEBASE_NAME}" \
  --path "{CODEBASE_PATH}"
```

### Resolve GIT_SHA
```bash
git -C "{CODEBASE_PATH}" rev-parse HEAD 2>/dev/null || echo "no-git"
```

### Print resolved configuration
```
/architecture
Codebase:  {CODEBASE_PATH}
Feature:   {FEATURE_NAME}  ({FEATURE_PATH or "full codebase"})
Mode:      {MODE}
Output:    {OUTPUT_DIR}
Git SHA:   {GIT_SHA}

Phase 1  — Inventory   (36 agents — 35 parallel, test-surface after)
[if MODE != inventory:]
Phase 2  — Diagnose    (30 agents — 29 parallel, type-dissolution after trace)
Phase 3  — Synthesize  (6 category syntheses + ecosystem-handoff, parallel)
Phase 3c — Issues      (assemble-issues → issues/issues.jsonl)
Phase 4  — Audit       (principles-audit)
Phase 4b — Enrich      (enrich-issues → issues/issues-enriched.jsonl)
Phase 4c — Persist     (audit-db architecture ingest)
[if MODE == spec:]   Phase 5b — Spec       (convert-to-spec → universal-spec.md)
```

---

## Step 2 — Set Up Output Tree

```bash
mkdir -p "{OUTPUT_DIR}/inventory"
mkdir -p "{OUTPUT_DIR}/diagnose"
mkdir -p "{OUTPUT_DIR}/plan"
mkdir -p "{OUTPUT_DIR}/issues"
mkdir -p "{OUTPUT_DIR}/spec"
```

---

## Step 3 — Build CONTEXT_BLOCK

Read these files from the codebase (do not read template files — agents do that):
- `{CODEBASE_PATH}/package.json` (or equivalent) → tech stack, dependencies
- `{CODEBASE_PATH}/README.md` if present → what the app does
- `{CODEBASE_PATH}/src` directory listing → folder structure overview

Build the CONTEXT_BLOCK once. Every agent brief is this block plus a "## Context for Your Job" section specific to that agent.

```
## System Identity
{CODEBASE_NAME} is a {stack} application. {2-3 sentences: what it does, who uses it, what FEATURE_NAME is responsible for.}

## Architecture Context
Tech stack: {versions}. Key patterns: {how layers connect, naming conventions, module boundaries}.

## Constraints
Read-only on source — never write to {CODEBASE_PATH}. Write output only to {OUTPUT_DIR}/. All JSONL outputs must end with a _summary record with status "complete", "not_applicable", or "needs_more_context".

## Current State
{Phase-specific — updated per phase below. "No prior audit phases complete." for Phase 1.}
```

---
