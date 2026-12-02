# Verify findings that can drive a spec

Read the assembled `issues/issues.jsonl` in the assigned audit directory. Review every CRITICAL, MAJOR, and MINOR issue against the exact target revision and its cited source or safe, authorized runtime evidence. Read the relevant diagnostic only to understand the claim. Reproduce the reasoning independently.

For each finding, determine whether the cited mechanism causes the stated consequence, which credible alternative explanations the evidence supports, and whether the proposed change addresses the cause. Record the smallest follow-up that could resolve any uncertainty. Work read-only and redact sensitive evidence.

Independent findings may be reviewed concurrently by fresh workers with disjoint finding IDs. Return one verdict per issue to the coordinator. The verification artifact is the combined record. It can be produced in parallel with issue enrichment.

Write one JSON object per reviewed issue to `issues/finding-verification.jsonl`:

```json
{"id":"issue-id","verdict":"confirmed","evidence":"src/example.ts:21 shows the causal path","consequence":"observed or supported impact","remediation":"why the proposed change addresses the cause"}
```

Use `confirmed`, `refuted`, or `unresolved`. An anchor alone is insufficient if the claim depends on behavior the anchor cannot establish. Only confirmed findings can drive the implementation spec. Retain refuted and unresolved records in the audit.

Finish with a `complete` JSONL summary carrying `"scope":"actionable"` and `input_sha256`, the hexadecimal SHA-256 of the exact assembled issues file. Emit only that summary when every record is informational. Use `needs_more_context` when the assembled issue input itself is missing or unreadable.
