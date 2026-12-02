## Step 7 — Layer Into Phases

**Constraint**: Test pipeline phase is mandatory. No mocks — tests use real implementations (unit: real logic; integration: real DB/services; E2E: real backend API; UI: real frontend rendering). Every route and service your design touches must appear in the test pipeline with specific test file paths and named test cases.

Sequence the file tree into phases where each phase:
- Is independently executable (a builder can run it without the next phase existing)
- Leaves the system in a valid state (types compile, existing tests still pass)
- Delivers a testable increment when possible

**Phase ordering rule:** data contracts before logic, logic before consumers, consumers before tests that cross layers.

```
Phase 0 — Data Contracts [Foundation]
  Files: src/schemas/estimate.schema.ts, src/types/estimate.ts, src/db/schema.ts
  Testable outcome: types compile, schema parse works, DB migration runs

Phase 1 — Service Layer [Feature]
  Files: src/services/estimates/IEstimateService.ts, EstimateService.ts, EstimateRepository.ts
  Depends on: Phase 0
  Testable outcome: EstimateService.createEstimate() callable in isolation

Phase 2 — Route Layer [Feature]
  Files: src/app/api/estimates/route.ts
  Depends on: Phase 1
  Testable outcome: POST /api/estimates returns 201 with valid body

Phase 3 — Test Pipeline [Cross-cutting, always last]
  Agent A: test-creator (coverage assessment — reads audit-db + trace, detects infra)
  Agent B: tester (execution — runs gap-fill tests once assessment passes)
  Agent C: test-resolver (conditional — only if tester reports FAIL or PARTIAL)
  Depends on: Phase 1, Phase 2
```

### Test Pipeline Phase — Design Rules (mandatory)

Every spec must end with a Test Pipeline phase. This is not optional. Add it after all feature phases regardless of scope.

**Step A — Scan existing coverage before designing anything:**
```bash
find {codebase}/tests/ -type f \( -name "*.test.ts" -o -name "*.integration.test.ts" -o -name "*.contract.test.ts" \) | sort
find {codebase}/tests/ -name "*.scenario.md" | sort
```
Read existing test files. Do not specify test files for paths already covered.

**Step B — Select test modes by priority order:**

| Priority | Mode | Use when |
|----------|------|----------|
| 1 | `integration` | Any route, service, or DB change — always required |
| 2 | `contract` | Any interface boundary change — each side gets a half-test |
| 3 | `golden-master` | Complex transformations, formatters, serializers — lock output shape |
| 4 | `system` | Cross-feature behavior, auth flows, multi-step user journeys |
| 5 | `ui` | Any UI component or page change |
| 6 | `scenario` | User-facing flows requiring browser navigation |
| 7 | `ux` | New interaction patterns needing usability review |
| 8 | `unit` | Pure utility functions with no I/O — supplementary only |

Unit tests alone are insufficient for any route, service, or DB work. Default to integration. Add contract at every interface boundary. Add golden-master wherever output shape must not drift. Unit is added after the others, not instead of them.

**Step C — Declare infrastructure requirements:**

For each integration/system test:
- Docker required: yes/no (needed for testcontainer, real DB in CI)
- Env vars: list exactly (e.g. `DATABASE_URL`, `STRIPE_TEST_KEY`)
- External service dependency: yes/no

**Step D — Specify each test file exactly:**

For every test file, write:
- Exact path (e.g. `tests/estimates/estimate-service.integration.test.ts`)
- Mode label from the table above
- 3–5 named test cases (e.g. "createEstimate — returns 409 on duplicate jobId")
- Infra tier: `testcontainer` | `live` | `browser` | `pure`

No file is "write tests for EstimateService." Every file has a declared path, mode, and named cases.

**Phase section format for the spec:**

```
Phase N — Test Pipeline [Cross-cutting]

  N.A Test Assessment
  Layer: test-assess | Agent: test-creator
  Reads: audit-db findings for affected area + trace/{feature}
  Produces: coverage-assessment.md (PASS → N.B; BLOCK → tc-* gap tasks → N.B)

  N.B Test Execution
  Layer: test | Agent: tester          (when tests use @testcontainers or are pure)
  Layer: live | Agent: live-runner     (when tests need docker-compose up first)
  Modes: {list applicable modes}
  Infrastructure: Docker={yes/no}, compose_file={path or none}, env_vars=[{list}]

  N.C Test Resolution — spawned dynamically by execute if N.B reports FAIL or PARTIAL
  Agent: test-resolver | no spec section needed — orchestrator spawns it
```

### Audit Phase — Design Rules (conditional)

Include `layer:audit` tasks in a phase when the builder work touches error-handling code: catch blocks, fallback logic, async fire-and-forget, error response shapes, or UI that renders error states.

**Two audit agents — declare which applies:**

| Agent | Deploy when |
|-------|------------|
| `silent-failure-hunter` | Builder created or modified any catch block, `.catch()`, fallback value, or async call |
| `log-auditor` | Builder created or modified error response shapes OR there is UI that renders error states |

Audit tasks run **after reviewers pass, before testing**. They are read-only — ISSUES_FOUND does not block phase advancement. Findings feed the debt-triage notes queue; debt-triage decides NEW TASK or DEFER.

**Spec section format for audit tasks:**

```
Phase N.D — Audit [Cross-cutting, conditional]

  Error Handling Audit
  Layer: audit | Agent: silent-failure-hunter
  Reads: builder output for {phase N tasks}
  Produces: silent-failures.md (PASS or ISSUES_FOUND — non-blocking)

  Log & Response Shape Audit
  Layer: audit | Agent: log-auditor
  Reads: builder output for {phase N tasks}
  Produces: log-audit.md (PASS or ISSUES_FOUND — non-blocking)
```

Only include audit sections when the signal is present. Do not add them to every phase reflexively.

**Checkpoint B — Design draft complete**

Append Step 5, 6, and 7 output to `$DESIGN_DRAFT`:

```markdown
## Section 5 — Class and Function Signatures
{paste Step 5 output verbatim}

## Section 6 — Grep-Test Renames
{list any renames from Step 6 verbatim}

## Section 7 — Phase Structure
{paste Step 7 phase layout verbatim}
```

`$DESIGN_DRAFT` is now complete. Steps 8–9 read from this file — they do not need any architecture reference files in context.

---
