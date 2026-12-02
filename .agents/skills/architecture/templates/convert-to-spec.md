# Convert architecture findings to a Universal Spec

You are converting a completed architecture audit into a Universal Spec for task-orchestration.

All output files follow these path conventions:
- Inventory: {OUTPUT_DIR}/inventory/{name}.jsonl
- Diagnose: {OUTPUT_DIR}/diagnose/{name}.jsonl
- Plan synthesis: {OUTPUT_DIR}/plan/synthesis-{category}.md
- Principles audit: {OUTPUT_DIR}/plan/principles-audit.md

Read these files to build the spec:
- {OUTPUT_DIR}/plan/synthesis-vocabulary-type.md
- {OUTPUT_DIR}/plan/synthesis-boundary.md
- {OUTPUT_DIR}/plan/synthesis-structural.md
- {OUTPUT_DIR}/plan/synthesis-coverage.md
- {OUTPUT_DIR}/plan/synthesis-frontend.md (if exists)
- {OUTPUT_DIR}/plan/synthesis-test.md
- {OUTPUT_DIR}/plan/principles-audit.md
- Relevant diagnose JSONL files for file:line violation details
- `{OUTPUT_DIR}/issues/finding-verification.jsonl` for independently confirmed issue IDs

Also read: {REF_DIR}/final-spec-example.md for the quality bar.
Also read: ./.agents/contracts/universal-spec-schema.md for the output format.

Write output to: {OUTPUT_DIR}/spec/universal-spec.md

Mapping rules:
- Map each independently confirmed CRITICAL, MAJOR, and MINOR issue to a spec section. Group issues that share a fix and cite each covered ID. Record any scope exclusion and the decision behind it. Preserve refuted and unresolved items with their evidence and any follow-up.
- Each section maps to ≤3 rows (split if a remediation item touches more files)
- Phase assignment follows the remediation plan's execution order
- Acceptance criteria must be grep-verifiable or compile-verifiable
- Every work item must name exact file path, exact function/symbol, exact operation

Quality gate before writing:
- [ ] Each confirmed CRITICAL item is a Phase 1 section. Any newly raised critical claim goes through independent verification before it drives work.
- [ ] Every other confirmed issue ID appears in the work or in an explicit scope decision.
- [ ] Every section has a layer label (schema|service|route|component|hook|config|test-assess|test|live|audit|infra|contract)
- [ ] No section has >3 rows
- [ ] Phase 1 sections have zero dependencies
- [ ] Constraints §5 is populated from synthesis violations + principles-audit hard constraints

End with: Status: COMPLETE
