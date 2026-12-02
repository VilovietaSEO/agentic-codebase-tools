# Changelog

## Unreleased

### Added

- Add a portable `bin/adw2` command for tracing and running workflows against a selected checkout.
- Add the Architecture skill, managed runner, local task and audit stores, and five worker roles.
- Add an install and runtime smoke test for downloaded copies.
- Add managed Planning with saved Architecture context, conditional trace and research, and review tied to the exact Universal Spec.
- Add a local Code Graph CLI to build and query dependency snapshots, reconcile workflow and feature views, and incorporate recorded database operations.
- Import multi-language graph exports and query symbols, callers, and other relationships by edge type and direction.
- Add a project-local Code Graph skill for snapshot selection, relationship queries, and source verification.
- Add independent verification of high-impact Architecture findings and parallel specialist review lanes for runtime, trust, data, and UI changes.
- Add Task Orchestration to compile a reviewed Universal Spec into parallel build jobs, paired reviews, test and audit work, and phase and final triage.
- Record execution attempts in SQLite so workers can resume, submit evidence in batches, and attach corrective work before retrying a failed gate.

### Changed

- Let Architecture and Planning use shared manifests and worker templates when the target project has no local copy. Keep run artifacts and stores in the target project.
- Batch task creation and artifact acceptance and return a compact completion response.
- Update the SQLite driver and bundle SQLite 3.54.1.
- Organize worker directions alongside Architecture and Planning, with short Codex registrations that load the assigned role.
- Keep dependency IDs out of the default dispatch payload and expose them on demand.
- Return compact orchestration status and load the assigned worker directions and spec section when dispatching a job.
- Use one portable Code Graph indexer for source, with optional ADW declarations and recorded effects. The `generate` alias uses the same indexer.
- Select feature scopes by indexed directory paths and resolve Python imports through additional source roots supplied by the caller.

### Removed

- Remove the project-specific graph generator and mapper-directory input. Use `index-source` for source, `--runtime-traces` for recorded effects, and `import-gortex` for exported relationships. Existing snapshots remain queryable.

### Fixed

- Trace Python CLI dispatch through try bodies and standard exit wrappers.
- Prevent Code Graph revision checks from hanging when Git reads a large path list to inspect configured filters.
- Recover the saved mode on resume and exclude open worker tasks from redispatch.
- Verify completion of the ecosystem handoff while keeping the artifact valid JSON.
- Resume workspace-owned runs after moving the checkout.
- Save findings and their audit receipt in one transaction and return the same receipt on retry.
- Route Planning research to the researcher role and give research and review workers their exact stage output paths.
- Preserve concurrent dispatch records in SQLite and reject completion from a replaced worker.
- Accept explicit non-applicable checks, reject malformed audit records, and keep blocked work out of the Planning handoff.
- Match Planning’s Architecture probe to the requested feature and source revision.
- Ground Code Graph event infrastructure in the target checkout and report the route handler in endpoint traces.
- Resolve workflow-to-feature analysis through the declared backend entry point when their names differ.
- Keep Code Graph feature and workflow boundary explanations stable across repeated queries.
- Stop Code Graph neighborhoods from crossing unresolved endpoints, retain individual call sites, and surface Gortex export coverage in query results.
- Validate Code Graph snapshots at load time and return nonzero status for malformed snapshots and missing named graph lookups.
- Trace endpoint and workflow relationships within their declared scope, preserve database evidence provenance, and report gaps in source enrichment.
