## Step 1 — Name the Domain Nouns

This is the most important step. Every other decision follows from the names.

**Constraint**: If a glossary term covers the concept, use it exactly. If your noun would collide with an existing type name but represents a different concept, add a trust-level prefix (`Raw`, `Validated`, `Persisted`) to disambiguate. Document the rationale in the noun table.

Apply the rules from `05-construction.md §Step 1`:

For each core concept in the request:
1. Write the precise, verbose noun — not `plan`, but `MigrationPlan`; not `user`, but `AuthenticatedUser` vs `DatabaseUserRow`
2. Test it: grep for this name in the existing codebase — does it appear? Would it clash? Would it be ambiguous?
3. Position it in the trust hierarchy: `raw`, `validated`, `parsed`, `persisted`, `transformed`
4. Define it in one sentence

**Output table:**

| Noun | Trust level | Definition | File it will live in |
|------|-------------|------------|---------------------|
| `EstimateRequest` | raw | Unvalidated input from the client POST body | `src/schemas/estimate.schema.ts` |
| `ValidatedEstimate` | validated | Estimate after schema parse, ready for service layer | `src/types/estimate.ts` |
| `PersistedEstimate` | persisted | Estimate row as stored in DB, from ORM select | `src/db/schema.ts` (inferred) |

Do not proceed to Step 2 until every concept in the request has a row in this table.

---

## Step 2 — Decide the Schema at Every Entry Point

For each noun that crosses a boundary (HTTP input, external API response, file read, DB jsonb column), write the exact schema structure.

Apply `05-construction.md §Step 2`.

**Constraint**: Keep one authoritative definition for each boundary shape. Use the target language’s existing schema, parser, code generation, or typed contract. In a Zod-based TypeScript project, derive the type with `z.infer<typeof XSchema>`. Specify how each changed unguarded boundary will be validated.

**Output:**

```
File: src/schemas/estimate.schema.ts

EstimateRequestSchema — z.object({
  jobId: z.string().uuid(),
  lineItems: z.array(LineItemSchema),
  requestedBy: z.string().min(1),
  validUntil: z.string().datetime().optional(),
})
  → type EstimateRequest = z.infer<typeof EstimateRequestSchema>

LineItemSchema — z.object({
  description: z.string().min(1),
  quantity: z.number().positive(),
  unitCost: z.number().nonnegative(),
})
  → type LineItem = z.infer<typeof LineItemSchema>
```

For every schema: write the field names, types, and constraints. No implementation yet — just the contract.

---

## Step 3 — Design the Interfaces at Layer Boundaries

For each layer boundary the feature crosses, write the interface contract.

Apply `05-construction.md §Step 4`.

**Constraint**: Every class in your design gets an `I`-prefixed interface at its layer boundary. Consumers import the interface, not the class. No exceptions.

**Boundaries to identify:**
- Route handler → service (what does the route hand in, what does it get back?)
- Service → repository (what DB operations are needed?)
- Service → external API client (what calls are made?)
- Any service → service dependency

**Output:**

```
File: src/services/estimates/IEstimateService.ts

interface IEstimateService {
  createEstimate(request: ValidatedEstimate): Promise<OperationResult<PersistedEstimate>>
  getEstimate(estimateId: string): Promise<OperationResult<PersistedEstimate>>
  updateEstimateStatus(estimateId: string, status: EstimateStatus): Promise<OperationResult<void>>
}
```

Every method: exact name, exact parameter types (using the nouns from Step 1), exact return type. No hand-waving.

---

## Step 4 — Decide the File Tree

With nouns, schemas, and interfaces decided, lay out every file that will exist.

Apply `./.agents/skills/architecture/reference/06-structure.md` for placement and naming rules.

**Constraint**: No file named `utils`, `helpers`, `common`, or `shared` without a domain qualifier. Wiring goes in the composition root. File size declarations must be honest — if a file will be >200 LOC, split it here, not during implementation.

```
src/
  schemas/
    estimate.schema.ts          [NEW] EstimateRequestSchema, LineItemSchema
  types/
    estimate.ts                 [NEW] EstimateStatus enum, derived types
  db/
    schema.ts                   [MODIFY] add estimates table definition
  services/
    estimates/
      IEstimateService.ts       [NEW] interface contract
      EstimateService.ts        [NEW] implementation
      EstimateRepository.ts     [NEW] DB operations
  app/
    api/
      estimates/
        route.ts                [NEW] POST /api/estimates, GET /api/estimates/[id]
  __tests__/
    services/
      EstimateService.test.ts   [NEW]
```

For each file:
- Mark it NEW or MODIFY
- State what it will contain (types/classes/functions by name)
- State its approximate size band (single-op unit 12–50 lines, domain manager 50–200, etc.)

No file is "TBD." No file is "contains helpers." Every file has a declared purpose and contents list before the builder touches it.

**Checkpoint A — Write design draft to disk**

After completing the file tree, write `$DESIGN_DRAFT` with this structure:

```markdown
# Design Draft — {PLAN_NAME}

## Section 1 — Domain Nouns
{paste Step 1 output table verbatim}

## Section 2 — Schemas
{paste Step 2 output verbatim}

## Section 3 — Interfaces
{paste Step 3 output verbatim}

## Section 4 — File Tree
{paste Step 4 output verbatim}
```

Steps 5–7 append to this file. Do not hold all four sections in context — write them to disk and continue.

---

## Step 5 — Define the Class and Function Signatures

For each non-trivial class or function, write the signature now.

Apply `05-construction.md §Step 5` for class naming rules.

**Constraint**: Signatures follow house-style patterns verbatim. Any utility already in the codebase is used from its canonical location — never re-implemented inline.

```
EstimateService implements IEstimateService
  createEstimate(request: ValidatedEstimate): Promise<OperationResult<PersistedEstimate>>
    — validates via EstimateRequestSchema (already done at route layer, service trusts it)
    — calls EstimateRepository.insert(request)
    — returns OperationResult.ok(persistedEstimate) or OperationResult.err(reason)

EstimateRepository
  insert(estimate: ValidatedEstimate): Promise<OperationResult<PersistedEstimate>>
  findById(estimateId: string): Promise<OperationResult<PersistedEstimate | null>>
  updateStatus(estimateId: string, status: EstimateStatus): Promise<OperationResult<void>>
```

Every class gets a verb-noun name that states single responsibility. Every method gets an exact signature. If a name is vague (`handle`, `process`, `manage`), rename it here — not in the code review.

---

## Step 6 — Verify Every Name Passes the Grep Test

Before writing the spec, run the grep test mentally on every domain noun from Step 1.

For each noun, trace: where is it born → how does it travel → where is it consumed?

If the noun disappears mid-journey (becomes `data`, `result`, `payload`), it will fail the grep test. Rename the intermediate forms now.

Check for:
- Nouns that are too generic — would grep return noise?
- Names that duplicate existing canonical names in the codebase
- Trust-level prefixes missing at boundaries (`raw`, `validated`, `persisted`)

Fix all renames before writing the spec. The spec is the commitment — names decided in the spec become the names in the code.

---
