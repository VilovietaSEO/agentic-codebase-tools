## Path Resolution (resolve first, before any command)

At the start of every command, resolve these four values. Everything else derives from them.

```
CODEBASE_NAME  = basename of the current working directory (e.g. example-project)
CODEBASE_PATH  = absolute path to the codebase (e.g. /path/to/project)
AGENT_ROOT     = {CODEBASE_PATH}/.agents
PLAN_ROOT      = {AGENT_ROOT}/runs/{plan-name}
```

`AGENT_ROOT` is the single source of truth for Codex workflow files, task records, agent outputs, and local SQLite databases for this codebase. Every file path in this skill is relative to `PLAN_ROOT`. Every `tasks.ts` call is prefixed with `CODEX_AGENT_ROOT={CODEBASE_PATH}`.

**If `AGENT_ROOT` does not exist, create it:**
```bash
mkdir -p {CODEBASE_PATH}/.agents/runs
```

**Verify resolution before proceeding:**
```
CODEBASE_NAME:  {value}
CODEBASE_PATH:  {value}
AGENT_ROOT:     {value}
PLAN_ROOT:      {value}
```

---

## Command: convert-to-spec

**Invocation:** `/task-orchestration convert-to-spec <source-path>`

Reads raw planning material and produces a Universal Spec file.

### Accepted Input Types

| Type | Signal | Approach |
|---|---|---|
| `/architecture:audit-to-spec` output | Has numbered findings, File Manifest section | Direct extraction — map findings to sections |
| Free-form design notes | Prose descriptions, verb phrases | Infer intent → extract sections → derive manifest |
| Code files to audit | `.ts`, `.py` source files | Architecture audit first, then convert findings |
| Mixed folder | Multiple file types | Read all, synthesize, classify |

### Steps

1. Read all files at `<source-path>`
2. Identify plan name from content (prompt user if ambiguous)
3. Consult `references/conversion-rules.md` for classification logic
4. Extract or infer each section — group related changes to same file
5. Classify each section by layer: `schema|service|route|component|hook|config|test|test-assess|live|audit|infra|contract`
6. Build File Manifest — every section must map to ≥1 file with op (`create`/`modify`/`delete`)
7. Extract symbols required/forbidden per file from spec directives
8. Assign phases using dependency rules from `references/conversion-rules.md`
9. Write Universal Spec to output path using `../../../contracts/universal-spec-schema.md` as template

**Output:** `{PLAN_ROOT}/spec/universal-spec.md`

**Quality gate — do not finalize until:**
- [ ] Every section has a layer label
- [ ] Every section has ≥1 manifest row
- [ ] No section has >3 manifest rows (split if more)
- [ ] Foundation Phase 0 sections have no dependencies
- [ ] Dependencies refer to earlier phases or acyclic work within the same phase
- [ ] Constraints section is not empty

---
