## Architecture Context Loading

This distribution does not include expert skills. Use architecture outputs and `audit.db` as the durable context layer.

Before designing, query `audit.db` for the latest completed architecture audit for this codebase. Use findings/glossary/decisions as the fast context surface, then read the audit `output_path` artifacts for deeper evidence when a design decision touches a finding.

From the target root, probe the completed architecture audit and save the evidence bundle:

```sh
npm run -s workflow -- probe --plan-name "$PLAN_NAME" --codebase "$CODEBASE_SLUG"
```

Pass `--feature` for the exact audit scope and `--git-sha` when the target revision is available. Treat a revision mismatch as a context gap.

The command writes `design/architecture-context.json` with the selected audit, source revision, freshness verdict, and evidence paths. It also saves the three latest audit rows, CRITICAL and MAJOR findings, glossary, and decisions as separate files. Relative audit paths resolve from the selected target root. Open only evidence files that affect the design.

If `has_architecture_context` is false, state:

```text
No completed architecture context found for this codebase. Run `architecture {CODEBASE_PATH}` first for the strongest design constraints, or confirm that workflow should continue from live code only.
```

---

## Mode B Only: Context Acquisition

If Mode B, read the codebase and audit DB before designing. Do not guess at what exists.

If no completed audit exists, the latest audit output path is missing, or the last audit is more than 7 days old, run `architecture {CODEBASE_PATH}` on the affected paths first, then return here with its output unless the user explicitly accepts live-code-only planning.

Glossary terms feed Step 1 naming directly — these are already-agreed canonical names for this codebase. Decisions feed the constraints section of the spec. CRITICAL and MAJOR findings are design constraints: the plan must not reproduce them.

If `ARCHITECTURE_CONTEXT.latest_output_path` exists, read only the architecture artifacts needed for the current design decision:

- `plan/synthesis-vocabulary-type.md` before naming and schema decisions.
- `plan/synthesis-boundary.md` before interface and route decisions.
- `plan/synthesis-structural.md` before file placement decisions.
- `plan/synthesis-test.md` before test phase decisions.
- `issues/issues-enriched.jsonl` when a DB finding needs product impact or journey context.

Read the key files in the affected area:
- The schema files (what shapes exist at boundaries)
- The type files (what types are in play)
- The interface files (what contracts exist at layer boundaries)
- The entry point files for the affected feature

From this reading, build a working model:
- What types already exist that this change touches
- What interfaces already exist at the relevant boundaries
- What names are already canonical (confirmed by glossary + grep)
- What findings indicate problems this design must not reproduce

---
