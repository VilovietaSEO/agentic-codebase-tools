## Pre-Flight Classification

After selecting a mode, classify what pre-work the request needs. Present the classification and wait for user confirmation before reading reference files or starting design.

### Signal Checklist

**Trace** — request touches existing code that may have type drift, field mismatches, or duplicated logic:
- "fix", "change", "refactor", "update", "extend" an existing feature
- Describes a bug that sounds like silent failure: wrong data, missing fields, inconsistent results across contexts
- The affected area crosses multiple layers (HTTP → service → DB)
- Audit-db has open CRITICAL or MAJOR findings in the relevant area

**Research** — design depends on information not in the codebase:
- Mentions a third-party service, external API, or library not currently used
- Asks "what's the best way to" or "how should we" — options exist and need evaluation
- Involves a pattern (auth strategy, caching approach, queue design) where trade-offs matter
- References an external spec, RFC, or standard that should govern the design

**Reflection only** — principles and existing audit context are sufficient:
- Purely additive: new entity, new endpoint, new feature following an established pattern
- No external dependencies to evaluate
- The pattern already exists in the codebase — this is an extension, not a decision

### Classification Output

Print this block, then stop and wait for user input before proceeding:

```
Pre-flight classification

Request: {one-sentence summary}

Suggested pre-work:
  [✓/✗] Trace      — {area affected, dimension suspected: structural/behavioral/operational/compute}
  [✓/✗] Research   — {what external information is needed}
  [✓/✗] Reflection — {whether principles + audit-db alone are sufficient}

Rationale:
  {2-3 sentences explaining the classification — what signals drove it}

Proceed with this plan, or describe what to change:
```

### After User Confirms

Execute pre-work in the order confirmed:

- **Trace confirmed**: use the [type and data-flow method](../../architecture/templates/diagnose-trace.md) or the [journey coverage method](../../architecture/templates/diagnose-test-architecture-coverage-vs-journeys.md). Use the matching Architecture inventory and consult current source. Apply [Code Graph](../../code-graph/SKILL.md) within this step when a graph for the target revision can find callers, handoffs, or affected behavior faster. Follow the source directly when a usable graph is unavailable.
- **Research confirmed**: assign the [researcher](../workers/researcher.md) the question and design decision it informs. Include the output type, a session directory under the plan, the source ID range, and the exact output path `design/research.md`. When work is split, give each researcher a distinct source range and output and assemble the planning brief from their results. Verify the report and synthesis before reconciling the stage. Resolve research gaps that block a design decision.
- **Reflection only**: proceed directly to Mode B Context Acquisition (if Mode B) or Step 1 (if Mode A).
- **User amends**: adjust the plan as directed, execute what they specified, then proceed.

Do not start Step 1 until pre-work is complete and its output is in context.

For a selected trace, save the question, checkout and revision, verified source anchors, and any boundary that remains unresolved in `design/trace.md`. Include the graph reference if used. Carry the affected callers, contracts, type names, and required behavior checks into the design and spec where they change implementation or review.

---
