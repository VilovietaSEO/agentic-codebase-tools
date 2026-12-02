---
name: execution-integrity
description: Review runtime reliability in ADW-2, including worker and job lifecycle, recovery, concurrent work, tool handoffs, and user-visible execution states. Run the managed execution audit, investigate a focused runtime question, or review a Universal Spec for runtime reliability.
---

# Execution Integrity

## Purpose

Explain how an operation starts, advances, recovers, and ends in the running system. Identify the failure modes an implementation or spec must address and the evidence needed to verify the outcome.

## Instruction

Start with the named user or system journey and its actual entrypoint. Use the selected environment and revision. Reuse [Architecture evidence](references/architecture-reuse.md) where it answers the runtime question. Use [diagnostic patterns](references/diagnose-patterns.md) when investigating a relevant failure class. Select patterns from the target’s actual technology, owners, components, and workloads.

For a spec review, inspect current behavior and identify requirements and verification for the proposed behavior. For a standalone audit, use source traces and safe, authorized runtime observations. Label which evidence supports each conclusion.

For a full audit, follow the [managed run](references/managed-run.md). It runs independent inventory and diagnosis checks in parallel, then produces synthesis, findings, an independent principles audit, and a reviewed Universal Spec. For a focused review, follow the steps below.

## Format for Skill Output

Return the exact journey, affected revision, relevant lifecycle states, evidence-backed failures, and the verification required after a correction. A specialist review follows the assigned output path and verdict format from the brief.

## Workflow

### Step 1. Trace the operation

Follow the entrypoint to admission, worker or service dispatch, persisted state, result, and caller feedback. Identify the component that owns each transition and which records prove it happened.

### Step 2. Examine failure and recovery

Check the consequential paths, including concurrent operations, retries, duplicate delivery, cancellation, stale results, and restart. Follow permissions and data across each handoff. Check displayed status and actual behavior on affected surfaces. Evaluate independent questions in parallel when their inputs and outputs can be assigned separately.

### Step 3. Record the findings

Give each finding an exact source or runtime anchor, user or system impact, the supported cause, a correction, and an observable acceptance check. Preserve explicit gaps where available evidence cannot settle the claim.

## Final Verification

Separate source evidence, an exercise with a disposable fixture, and observed behavior in the intended runtime. Check that the proposed correction handles the relevant failure and preserves independent parallel work.

## Report Format or Wrap-Up

Return the result and cite the selected evidence. For an assigned spec review, record the exact spec hash and verdict in the assigned artifact.
