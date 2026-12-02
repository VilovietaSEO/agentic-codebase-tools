---
name: architecture
description: Run the managed ADW codebase inventory, architecture audit, or audit-to-spec workflow. Coordinate inventory and diagnosis waves, synthesize source-backed findings, check principles coverage, enrich and persist issues, and prepare a Universal Spec for task orchestration when requested.
---

# Architecture

## Purpose

Find what matters in an existing codebase and show how the evidence leads to a remediation plan. Use inventory mode for the codebase map, audit mode for diagnosis and prioritized findings, or spec mode when the findings must become executable work.

## Instruction

Keep the target source read-only. The coordinator scopes the run, dispatches workers, verifies their artifacts, and advances the run. Workers read their assigned templates and references and write their assigned outputs. Task Orchestration owns implementation, paired reviews, conditional audits, and test execution.

The architecture manifest defines the task list, phases, dependencies, roles, output paths, and completion markers. The architecture runner selects runnable tasks and reconciles state. Read the [managed execution procedure](references/managed-run.md) for dispatch and resume. Use a phase reference for its briefs, evidence, and quality checks. Resolve any conflicting task counts, order, or roles through the manifest and runner.

Use [Code Graph](../code-graph/SKILL.md) within inventory or diagnosis when it can locate callers, handoffs, or feature boundaries faster. Workers verify consequential links in source and apply their assigned diagnostic to draw findings.

Every worker brief requires this final line:

```text
ORCHESTRATOR_SIGNAL: DONE task={phase-or-template-name} status={COMPLETE|BLOCKED|NEEDS_MORE_CONTEXT} output={primary-output-path} next={continue|blocked}
```

Use the signal to wake the coordinator. Verify the actual output and recorded task state, then close the child before advancing. Send workers the shared context and their exact assignment. Each worker reads its own template and doctrine references.

## Format for Skill Output

Write the audit tree under the selected codebase’s `.agents/runs/architecture/` directory. Inventory mode returns inventory JSONL and coverage. Audit mode adds diagnoses, remediation tracks, the ecosystem handoff, issues and journey enrichment, a principles verdict, and the audit database receipt. Spec mode also returns `spec/universal-spec.md` with exact work items and verifiable acceptance criteria.

Use saved task artifacts and runner state as the evidence for each phase. Record the phase outcome before advancing. Surface the worker, output, and reason when a required result is blocked.

## Workflow

### Step 1. Resolve the run

Read [setup](references/setup.md). Resolve the target, scope, mode, revision, output tree, and shared brief from the codebase. On resume, reconcile the existing plan before dispatch.

### Step 2. Inventory

Read [inventory](references/inventory.md). Run the managed inventory wave, then the dependent test-surface check. Verify the JSONL summaries. In inventory mode, proceed to the report.

### Step 3. Diagnose

Read [diagnosis](references/diagnosis.md). Run all applicable manifest tasks for the selected mode. Run type-dissolution after trace. Verify each diagnosis artifact before synthesis.

### Step 4. Synthesize and check coverage

Use [synthesis](references/synthesis.md) for remediation tracks and the ecosystem handoff, [principles](references/principles.md) for the independent coverage check, and the issues section of synthesis for assembly. Follow the runner’s phase order. After issue assembly, run [independent finding verification and issue enrichment](references/enrichment.md) in parallel.

### Step 5. Convert to a spec when requested

Read [spec conversion](references/spec.md) in spec mode. Verify the spec artifact before closeout.

### Step 6. Persist and review

Read [closeout](references/closeout.md) for audit and spec modes. Ingest the audit, verify its receipt, and surface review flags. Follow the file-only exception in the closeout procedure if the user has explicitly accepted it.

## Final Verification

Confirm the runner and the artifacts agree on completion for the selected mode. Check source-backed remediation, principles coverage, issue enrichment, and database readback where required. In spec mode, verify the spec against the downstream format and its acceptance checks.

## Report Format or Wrap-Up

Read [reporting](references/report.md). Give the target, scope, artifact paths, coverage, review flags, and the strongest verified state. Use the spec handoff when conversion completed.
