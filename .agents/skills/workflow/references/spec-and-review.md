## Step 8 — Write the Spec File

**Read `$DESIGN_DRAFT` in full.** This is your only input — the design decisions made in Steps 1–7 are recorded there. Do not re-read any architecture reference files.

Write the complete spec to `$UNIVERSAL_SPEC`.

Follow the format in `.agents/contracts/universal-spec-schema.md`.

Every section of the spec corresponds to one phase/file group. Every section must have:
- The exact file path
- The operation (create/modify)
- The exact names of types, functions, classes, and fields to create (from Steps 1–6)
- The acceptance criteria (grep-verifiable or test-verifiable)
- The layer label

The spec is the commitment document. A builder reading any section must be able to implement it without referring back to this conversation.

---

## Step 8.5 — Spec Review Gate

Do not hand off until the spec passes review.

### Spec Review

Send the [task reviewer](../workers/task-reviewer.md) the spec path, its current SHA-256, and the review output path `design/spec-review.md`. Include this brief:

> **Your job**: Read `{UNIVERSAL_SPEC}` in full. Check every section against the checklist below. For each item that fails, name the exact spec section and gap. Put the observed `Spec SHA256: <hash>` in the review. List any gaps, then end the file with `STATUS: PASS` or `STATUS: FAIL`. Return the path and the lifecycle signal.
>
> Read the applicable specialist review receipts and apply the Output Checklist below. After corrections, obtain the required passing verdicts for the revised hash.

**On STATUS: PASS**: record the verdict for this spec revision and proceed to Step 9.

**On STATUS: FAIL**: address each gap in `$UNIVERSAL_SPEC` in one correction pass. Check the corrected spec against the review and checklist. Record the original findings and their resolution. Advance only when every gap is resolved. Use the [managed review receipt](managed-run.md) to bind the accepted verdict to the final spec.

---

## Step 9 — Hand Off to Task-Orchestration

When Workflow reports `ready_for_handoff`, give the exact plan and spec path to [Task Orchestration](../../task-orchestration/SKILL.md). Compile via `npm run -s orchestrate -- convert-to-tasks --plan-name <name>`. Starting workers requires the approved execution scope.

Do not hand off until the spec has zero ambiguous sections. If a section says "implement the business logic" without specifying what the logic is, go back and decide it now. The cost of a vague section is a builder agent that guesses wrong and a reviewer that fails the task.

---

## Output Checklist

Before handing off, verify:

- [ ] Every domain noun is named, defined, and placed in a file
- [ ] Every entry point boundary has a schema with field names and types written out
- [ ] Each boundary shape has one authoritative contract and uses the target stack’s validation and type conventions
- [ ] Every layer boundary has an interface with exact method signatures
- [ ] Every class has a verb-noun name stating single responsibility
- [ ] Every file in the tree is NEW or MODIFY with declared contents
- [ ] Every phase is independently executable and declares all dependencies
- [ ] The spec has no sections containing "TBD", "as needed", "implement X logic", or "handle edge cases"
- [ ] Every name passes the grep test — no generic names that would dissolve mid-journey
- [ ] Test Pipeline phase is present as the final phase (assessment + execution + resolution)
- [ ] Test modes are ranked by weight: integration and contract before unit; unit only for pure utilities
- [ ] Every test file has an exact path, mode label, and 3–5 named test cases
- [ ] Infrastructure requirements are declared (Docker, env vars, external services)
- [ ] Existing test coverage was scanned before specifying new tests
- [ ] Audit tasks (silent-failure-hunter / log-auditor) are included in phases where builder work touches error handling, catch blocks, fallback logic, or error response shapes
