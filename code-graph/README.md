# Code Graph

Use Python 3.10 or later. For JavaScript and TypeScript analysis, use Node 22.14 or later and install the toolkit's npm dependencies. The examples run from the toolkit root.

The [Code Graph skill](../.agents/skills/code-graph/SKILL.md) directs agents through snapshot selection, relationship queries, and source verification.

## 1. Build or import a snapshot

Use portable source indexing for an ordinary repository or copied source tree.

```sh
python3 code-graph index-source --base-path /path/to/checkout --output /tmp/source-graph.json
python3 code-graph query --graph /tmp/source-graph.json --stats --json
```

Git selection includes tracked and nonignored untracked files from the requested tree. For a copied tree, the indexer walks the source and skips installed dependencies, virtual environments, and VCS metadata. Pass `--file-manifest` with a JSON array of root-relative paths to fix the input scope. The indexer reads source and supported declarations without running the target project. Keep the output outside the checkout if you want clean Git revision evidence on subsequent builds.

The source index includes local JavaScript, TypeScript and Python symbols, imports, call sites, and unresolved boundaries. Its entrypoint coverage includes supported Hono and FastAPI routes, MCP tool registrations, Node package commands, cron callbacks, and Python `__main__` guards including normal calls inside a `try` body and standard exit wrappers. It can connect statically identified Node launches to admitted Python scripts. Literal paths on supported Node filesystem and Python `pathlib` calls produce callable-owned read/write evidence. A relative effect path still depends on the runtime working directory.

Use repeatable `--python-root` flags to resolve imports in projects that place Python packages under additional source roots. For example, pass `--python-root services/search/lib` when that directory is on the application's import path. A module name shared by admitted files is ambiguous. Use `--validate` to check the graph and report import-cycle witnesses without writing a snapshot.

Use `--adw-declarations` when the target uses ADW's task manifest, role, and hook formats. It adds declared relationships to the same source index. The older `generate` command remains an alias that enables this option.

```sh
python3 code-graph index-source --base-path . --adw-declarations --output /tmp/adw.json
python3 code-graph query --graph /tmp/adw.json --neighborhood 'adw:execution-integrity:spec:review' --direction outgoing --json
```

Use `--runtime-traces FILE` to add explicitly supplied file-scoped observations. Each JSONL row carries a repository-relative `source_path` or a Python `module_name`, plus `db_operations` with `type` (`read` or `write`) and `collection`. Only admitted source files can receive observations. The index reports skipped rows by reason, including ambiguous module names, and records that the trace's revision is unverified.

For general multi-language analysis, save Gortex JSON with `nodes` and `edges`, such as a local `GET /v1/graph` response. The import preserves the exported relationships and marks missing endpoints.

```sh
python3 code-graph import-gortex /tmp/gortex-graph.json --output /tmp/relationships.json
```

To trace statically resolvable JavaScript or TypeScript launches of Python files, add `--source-root /path/to/checkout`. Install the npm dependencies first. For multi-repository exports, select the checkout with `--repo-prefix`. The resulting `spawns` edges cite the source call site and carry `adw_static_subprocess` provenance.

### Saved snapshot compatibility

The query and analyze readers accept flat snapshots with `nodes` and `edges` at the top level, and wrapped snapshots with those fields inside `graph`. Nodes can be an array of records with IDs or an object keyed by ID. A keyed record can omit its ID. If it includes one, it must match the key. Edges use an array in either form.

The shared snapshot reader validates fields such as node identifiers, edge endpoints and types, and selected metadata. Malformed inputs yield a nonzero exit with a diagnostic. Additional producer fields can remain in the file. Query statistics report `schema_version` when present, and compatibility depends on the input shape and consumed fields.

Relationship queries use the stored edge types. Feature analysis can normalize equivalent native and legacy relationship forms when ranking nodes. Source declarations, static inferences, and recorded observations carry different evidence. Read origin, scope, and coverage when available, and treat legacy evidence without those fields as unspecified. An observed trace alone does not establish that it came from the current checkout.

## 2. Query relationships

Look up a symbol, then use the returned ID to inspect its callers, callees, or other relationships. For repeated queries on a large live repository, use the Gortex daemon directly.

```sh
python3 code-graph query --graph /tmp/source-graph.json --symbol greet --language javascript --json
python3 code-graph query --graph /tmp/source-graph.json \
  --neighborhood '<symbol-id>' --direction incoming --edge-type calls --json
```

Use `--feature packages/catalog` to select nodes by their repository-relative directory and show direct relationships across its boundary. Use `--list-features` to list candidate directories. A short directory name is accepted when unique.

Use `--direction outgoing` to follow callees. Neighborhoods retain call sites that reach missing endpoints and stop at those endpoints. Query a placeholder ID directly to inspect its references. Use `--path FROM TO` to look for a directed path between exact IDs. A bounded miss can identify a depth limit or unresolved frontier.

Statistics and graph queries expose available `snapshot_coverage`, including parsed and skipped source files, unresolved sites, accepted and skipped runtime rows, and missing endpoints or export truncation. The revision can be unverified. A symbol query's own `truncated` flag describes its match limit.

### Trace an entrypoint

```sh
python3 code-graph query --graph /tmp/source-graph.json --list-endpoints --json
python3 code-graph query --graph /tmp/source-graph.json --trace /create --method POST --json
python3 code-graph query --graph /tmp/source-graph.json --entrypoint '<entrypoint-id>' --json
```

Use the entrypoint ID for tools, commands, jobs, or routes with ambiguous method and path. Look up a tool or command by name with `--symbol` and select the matching entrypoint ID. Router-relative paths retain their declared scope. Modern traces show registration, dispatch, callable relationships, and separate possible, observed, and file-context effects. They default to six hops and 200 edges. Use `--depth` and `--limit` to request a narrower result when the trace exceeds its output budget.

For supported Node handlers, `metadata.value_flow` shows source spans from request JSON or a tool parameter through bindings and statically resolved helpers to Zod parses or rejecting guards, then to a checked argument or return. With `index-source`, helpers can cross admitted source files. Each helper row records the call sites and destinations in `via`. A guard records the specific predicate it establishes on the continuing branch. Casts preserve lineage and supply no runtime proof. Fallback returns, uncertain mutation, dynamic calls and traversal limits can stop propagation. A claim about what ran requires a recorded observation at the appropriate scope.

## 3. Investigate trace gaps

```sh
python3 code-graph investigate --graph /tmp/source-graph.json --trace /api/tasks --method POST --json
python3 code-graph investigate --graph /tmp/source-graph.json --entrypoint '<entrypoint-id>'
python3 code-graph investigate --graph /tmp/imported-graph.json --path '<sender-id>' '<receiver-id>' --edge-type calls
```

The report gives the source location, reason, and next action for each encountered stop. It combines traversal stops, value boundaries and reported index gaps. It groups repeated evidence for the same reason and source span, and keeps evidence beyond the 25 examples in a normal trace. Adjust `--depth` and `--limit` to continue a bounded search. Review unresolved bindings, contracts, and file-scoped effects in source. Inspect runtime-selected targets when source cannot establish the binding.

For a missing registration or protocol handoff, add any known anchors with repeatable `--at FILE:LINE` flags. Those anchors are marked as supplied by the caller. A router-relative suffix match is a candidate that needs verification against the mount. A path miss shows the last reached symbol and the requested destination when available. The report covers the selected query and supplied coverage. Unsupported constructs can leave no graph evidence. A successfully produced report exits zero even when the trace or path is unresolved.

## 4. Summarize a directory or saved workflow

```sh
python3 code-graph analyze --graph /tmp/source-graph.json --feature packages/catalog --output /tmp/catalog-analysis.json
```

For a snapshot with embedded `workflow_chain` records, use `--workflow NAME` to summarize the declared workflow or `--reconcile NAME` to compare it with the directory of its declared handler. Use `query --entrypoint` to follow an actual indexed entrypoint. With `--output`, analysis writes JSON evidence and a text report. It checks destinations and stages all outputs before publication. Each replacement is atomic for its own file.

## Layout and tests

- [Indexing](codegraph/indexing/) builds source snapshots and imports exported graphs.
- [Query](codegraph/query/) provides relationship queries, entrypoint traces, and investigation reports.

```sh
python3 code-graph --help
npm run test:code-graph
```
