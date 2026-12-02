# External boundary diagnosis

Trace outbound integrations in **{{FEATURE_NAME}}** at `{{CODEBASE_PATH}}`. Write source-backed findings to `{{OUTPUT_PATH}}`. Use the assigned ADW references to judge contract validation, typed failures, and config ownership.

{{EMBEDDED_REFERENCE}}

## Discover the integration surface

Identify actual source roots and languages from the target’s manifests, project layout, and entry points. Trace consumers through adapters and wrappers. Search for SDK dependencies, HTTP clients, response parsers, endpoint config, and credential names. Keep names and safe identifiers only. Record any search bounds or areas that lack evidence. A search hit is a lead until the surrounding call and response handling confirm it.

## Check each applicable call path

| Call path | Evidence to inspect |
| --- | --- |
| SDK or client wrapper | Read configuration, request, response parsing, and typed error mapping. Record whether validation is enforced at runtime, delegated to a verified decoder, or absent. |
| Direct HTTP or scattered SDK calls | Trace response data to its consumer. Check duplicated setup, wrapper ownership, validation, and failure propagation. |
| HTTP middleware or shared interceptors | Verify the relevant route uses the middleware and that both success and failure reach the right handler. |
| Config or dependency with no matching call | Check manifests and imports before drawing a conclusion. Report a missing or unresolved call path only when the evidence supports it. |
| No integration surface | Record scope inspected and why the diagnostic does not apply. Use a final JSONL summary with `"status":"not_applicable"`. |

For each confirmed integration, trace success, malformed response, and the consequential failure paths. Check timeout, rate limit and retry behavior where supported by the integration. Tie findings to the caller impact and quote or cite the exact source location. Redact credentials, payloads, and personal data. Use `needs_more_context` when required evidence is unavailable.

## Phase 3 — Write Findings

Write one JSONL line per finding to `{{OUTPUT_PATH}}`. Every line must be valid JSON.

Required fields:
- `category`: "external_boundary"
- `diagnostic_type`: "external_boundary"
- `severity`: "CRITICAL" | "MAJOR" | "MINOR" | "INFO"
- `file_path`: string | null
- `line_number`: integer | null
- `description`: specific description including the external service name when known
- `recommended_action`: string | null
- `finding_signature`: first 16 hex chars of SHA-256 of "category:file_path:line_number:description_normalized"
- `confidence`: "parsed" | "pattern_matched" | "ai_judged"

Severity guide:
- **CRITICAL**: response accessed without schema validation (raw destructuring, cast-only, unvalidated passthrough), no error handling at a call site that writes to the database or returns to the client
- **MAJOR**: response partially validated (status check but no body schema), no service layer for external calls, scattered raw fetch, credential usage not grep-constructible, external call swallowed in a catch block with no typed error
- **MINOR**: credentials inlined as process.env rather than a typed config object, magic-number rate limits, duplicated SDK client initialization, schema defined inline at call site rather than in a central schemas file
- **INFO**: detection path taken, list of external services identified, services with full schema coverage (positive finding)

Summary record (final JSONL line):
```json
{"_summary":true,"diagnostic_type":"external_boundary","detection_path":"Path N","total_findings":N,"by_severity":{"CRITICAL":0,"MAJOR":0,"MINOR":0,"INFO":0},"external_services_found":N,"call_sites_found":N,"schema_validated":N,"unvalidated":N,"typed_error_handling":N,"opaque_error_handling":N,"status":"complete"}
```
