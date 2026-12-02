---
name: code-graph
description: Trace callers, callees, execution paths, workflow handoffs, and recorded effects using ADW Code Graph and Gortex. Use for standalone source investigation or to support an existing Workflow trace or Architecture diagnosis.
---

# Code Graph

## Purpose

Answer a concrete question about how code connects. A trace can show who calls a symbol, how execution reaches a service or job, or which effects are supported by source or recorded evidence.

## Instruction

Use the graph to locate the relevant code. Read the source to establish what happens at each consequential boundary. Workflow uses that evidence to plan the change. Architecture applies its assigned diagnostic and judges what the evidence means for the design.

## Format for Skill Output

Return the answer, key callers or hops with source anchors, and any unresolved boundary that affects the answer. When using a graph, identify the checkout, revision, and snapshot or index. Distinguish declared relationships, static inferences, and observed effects at their recorded scope. For managed work, add the relevant evidence to the assigned trace or diagnostic artifact.

## Workflow

### Choose the evidence

Name the question, target checkout, and starting symbol, entry point, or workflow. Reuse a graph for the target revision when it covers the question. Use `index-source` for local JavaScript, TypeScript, and Python relationships, including supported entrypoints and Node-to-Python launches. Use Gortex for broader languages and repeated live queries. Import its export when you need a saved ADW snapshot. Add `--adw-declarations` for ADW task, agent, and hook definitions. For other Python layouts, provide the actual import roots with `--python-root`. If the graph is stale or outside the relevant scope, follow the path in current source. Use the [Code Graph guide](../../../code-graph/README.md) for supported commands.

### Follow the relationship

Resolve the exact symbol and language. Use an incoming neighborhood for callers, an outgoing neighborhood for callees, or a directed path between known IDs. Start with a shallow query and expand only when another hop answers the question. Use `--trace` for an exact route or `--entrypoint` with the ID of a tool, command, job, or ambiguous route. Read the source anchors for dispatch, checked values, and reachable effects. Use `query --feature DIRECTORY` to inspect relationships around a source directory. Base workflow claims on the indexed declarations and source anchors.

### Verify the handoff

Open the call site and the destination for each consequential link. When crossing an API, subprocess, job, or agent, inspect the declaration and the receiving code. Use recorded observations when the question depends on what actually ran. Read snapshot coverage for the revision, parsed or skipped files, and unresolved sites. Read traversal coverage for the actual stopping point. In a functionality audit, name the expected path, guard, or effect and verify it in source or runtime evidence before calling a gap a defect.

## Final Verification

Check that the answer follows from the cited code or observations. A bounded graph miss leaves the relationship unresolved until source or runtime evidence settles it.

## Report Format or Wrap-Up

For a standalone trace, lead with the answer and show the shortest verified chain that explains it. In Workflow, carry the callers, contracts, and unresolved boundaries that affect the change into `design/trace.md`. In Architecture, attach the verified evidence to the assigned diagnostic and its existing output.
