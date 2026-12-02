---
name: workflow
description: Plan an ADW software change from a request and relevant architecture evidence. Use for greenfield design, existing-code changes, refactors, or a reviewed Universal Spec ready for Task Orchestration.
---

# Workflow

## Purpose

Turn a request into a Universal Spec that a builder can execute from its assigned section. Settle the domain names, schemas, interfaces, files, dependencies, and acceptance criteria before implementation.

## Instruction

Workflow owns design decisions. Architecture supplies evidence. Task Orchestration converts the reviewed spec into tasks and manages implementation. Use the [managed runner](references/managed-run.md) to record phase outputs, resume the plan, and verify readiness.

Choose **design from scratch** for a new domain or feature. Choose **analysis-driven design** when existing types, files, flows, or constraints shape the change. In either mode, classify the need for trace, research, or reflection and confirm the proposed pre-work as described in [preflight](references/preflight.md).

Read the [architecture principles](../architecture/reference/01-principle.md) and [construction process](../architecture/reference/05-construction.md) before deciding the design. Read [building blocks](../architecture/reference/02-building-blocks.md) for types and interfaces and [structure](../architecture/reference/06-structure.md) for file placement.

For a spawned researcher or reviewer, request the final signal below. Consume the named output, verify the artifact or verdict, and close the child before advancing.

```text
ORCHESTRATOR_SIGNAL: DONE task={role-or-review-name} status={COMPLETE|PASS|BLOCKED} output={primary-output-path-or-none} next={continue|blocked}
```

## Format for Skill Output

Keep the context probe, confirmed pre-flight, any required trace or research, and the design draft under the plan’s `design/` directory. Write `spec/universal-spec.md` using the [Universal Spec contract](../../contracts/universal-spec-schema.md). Keep the independent review and final accepted verdict with the exact spec revision.

## Workflow

### Step 1. Resolve the request and confirm pre-work

Use [setup and modes](references/setup.md), then [preflight](references/preflight.md). Probe retained Architecture evidence, record the confirmed pre-work, and materialize the plan with the selected optional stages.

### Step 2. Acquire design context

Use [Architecture context](references/architecture-context.md). For existing-code design, read the affected code and relevant saved evidence. Refresh missing, stale, or unusable architecture evidence unless the user explicitly accepts live-code-only planning. Complete any selected trace or research before advancing.

### Step 3. Make the design decisions

Use [design](references/design.md) to name the domain, define boundary contracts, assign files and signatures, and check naming continuity. Use [phases and tests](references/phases-and-tests.md) to sequence work, include the mandatory test pipeline, and route conditional error-handling audits. Save the draft.

### Step 4. Write and review the spec

Use [spec and review](references/spec-and-review.md). Draft from the completed design. Run the selected [specialist reviews](references/specialist-reviews.md) in parallel. Resolve findings within the correction pass and record the independent verdict against the final spec.

## Final Verification

Verify precise names, paths, operations, dependencies, acceptance criteria, the test pipeline, and any conditional audit work. Reconcile the runner state. Hand off when it reports `ready_for_handoff`.

## Report Format or Wrap-Up

Give the selected mode, design and evidence paths, exact spec and verdict, and any remaining blocker. The reviewed spec is the input to Task Orchestration.
