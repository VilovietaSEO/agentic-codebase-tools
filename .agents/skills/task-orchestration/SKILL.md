---
name: task-orchestration
description: Convert planning material into a reviewed Universal Spec, compile that spec into a managed task graph, and coordinate parallel builds, independent review, audits, testing, recovery, and triage.
---

# Task Orchestration

## Purpose

Carry a reviewed plan through verified implementation. Keep parallel workers on independent assignments and use accepted evidence to release dependent work.

## Instruction

The coordinator owns scope, the task plan, and the Codex worker lifecycle. The runner validates the spec and task graph, claims work, accepts results, and determines convergence. Each worker reads the shared context and its assigned task and role only. Each source writer has an independent paired reviewer.

Use [intake and conversion](references/intake-and-conversion.md) and [conversion rules](references/conversion-rules.md) to turn raw planning material into the [Universal Spec](../../contracts/universal-spec-schema.md). Confirm intent, exact paths, symbols, acceptance criteria, test needs, and file ownership. Obtain the applicable independent review before compiling.

Use [managed execution](references/managed-run.md) when the reviewed spec already exists. The [work package](references/work-package.md) defines what to put in each assignment. The runner enforces dependencies, write ownership, reviewer separation, phase testing, and clean triage. Use [worker execution](references/worker-execution.md) for briefing, attempt handling, evidence logs, and closure. Load a worker method only when assigning that role.

## Format for Skill Output

Keep the spec and review, intake and phase records, shared context, and worker artifacts under the plan root. The task store persists ownership, dependencies, active attempts, and acceptance. Each assignment names its expected report and exact acceptance evidence.

## Workflow

### Step 1. Convert or accept the spec

Author missing design decisions from the source material, or confirm the existing reviewed handoff. End when the exact spec has an accepted review and the runner validates its task graph.

### Step 2. Compile the work

Compile the reviewed spec into managed tasks with the runner. Confirm the task count, paired reviews, dependency edges, and phase records before execution. A compile-only request ends here.

### Step 3. Execute eligible work in parallel

Claim tasks up to the number of free worker slots. Assign each result path exclusively. Close each completed child after collecting its signal, and consume the saved report against its attempt. Refill free slots with ready work. A blocked branch waits for its own correction while independent work continues.

### Step 4. Reconcile audits, tests, and triage

Use [verification and recovery](references/verification-and-recovery.md) for audit findings, test gaps and failure resolution, phase triage, and final static checks. Release work only when the runner accepts the required results.

## Final Verification

Use the convergence command to confirm that managed work, reviews, tests, and triage are settled. Report any blocked task with its evidence and the needed recovery. Keep actual behavior checks separate from source and fixture checks.

## Report Format or Wrap-Up

Return the exact reviewed spec, task and review outcome, verification evidence, final triage, and unresolved work. State whether the plan was compiled, executed, blocked, or completed.
