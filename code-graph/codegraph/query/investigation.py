"""Turn gaps encountered by a graph query into source-anchored investigation tasks."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from .entrypoint_trace import (
    DEFAULT_TRACE_DEPTH, DEFAULT_TRACE_LIMIT, MAX_TRACE_DEPTH, SOURCE_ANCHOR_KEYS,
    route_entrypoints, trace_entrypoint,
)
from .snapshot_query import SnapshotQuery


QUERY = "adjust_query"
COVERAGE = "check_coverage"
SOURCE = "review_source"
RUNTIME = "check_runtime"

# Each reason describes the evidence this analyzer stopped at and the next check.
ACTIONS = {
    "depth_limit": (QUERY, "The trace reached its hop budget.",
                    "Increase --depth or start at this location to continue."),
    "edge_limit": (QUERY, "The trace reached its relationship budget.",
                   "Increase --limit or narrow the starting point or relationship types."),
    "ambiguous_entrypoint": (QUERY, "Several indexed declarations match the requested route.",
                             "Verify the router or service for each candidate and rerun with the matching --entrypoint ID."),
    "route_not_indexed": (SOURCE, "The graph has no exact HTTP registration for this method and path.",
                          "Find the registration or generated route table. Check router mounts, method, framework support, and source scope."),
    "entrypoint_not_indexed": (SOURCE, "This ID has no supported entrypoint registration in the snapshot.",
                               "Find its declaration or startup registration and check whether it is in the indexed scope."),
    "dispatch_not_indexed": (SOURCE, "The entrypoint is indexed, but its dispatch relationship is missing.",
                             "Read the registration and follow the handler argument or dispatcher to its declaration."),
    "callback_unresolved": (SOURCE, "The entrypoint declares callbacks whose bindings were unresolved.",
                            "Follow the callback arguments, factory return, or registration wrapper to the actual handlers."),
    "path_endpoint_not_indexed": (SOURCE, "A requested symbol is missing or unresolved in the snapshot.",
                                   "Check the symbol ID against its declaration and the files admitted to the index."),
    "path_not_recorded": (SOURCE, "The search ran out of recorded relationships before reaching the destination.",
                          "Read the last indexed source and the requested destination. Check for an indirect callback, dispatcher, protocol, or storage handoff."),
    "contract": (SOURCE, "The graph reached an interface or signature.",
                 "Inspect the construction and dependency bindings. If runtime configuration selects the implementation, check the active binding."),
    "dynamic_dispatch": (RUNTIME, "Static resolution could not establish which callable this dispatch selects.",
                         "Inspect the dispatch table or dependency binding. If the target depends on runtime state, capture the selected target at this call site."),
    "ambiguous_target": (SOURCE, "The analyzer could not establish a unique destination.",
                         "Check the receiver and binding at this site, including aliases, overrides, and selected configuration."),
    "inferred_target": (SOURCE, "The graph contains a candidate without enough evidence to follow it as a resolved call.",
                        "Verify the candidate against the declaration, receiver type, and actual dispatch."),
    "missing_endpoint": (SOURCE, "The relationship has no usable target in the snapshot.",
                         "Resolve the target from the call site or export a graph that includes its declaration."),
    "target_not_exported": (SOURCE, "The export references a target ID without supplying its node.",
                            "Check whether the exporter resolved the target, then look for its declaration or obtain an export that includes it."),
    "unresolved_binding": (SOURCE, "The indexed call site has no resolved binding.",
                           "Check imports, re-exports, factories, or external dependencies. Inspect the target contract if it is outside this checkout."),
    "ambiguous_import": (SOURCE, "More than one admitted module matches this import.",
                         "Check the application's import roots and module precedence, then narrow the source scope if needed."),
    "unresolved_relative_import": (SOURCE, "The relative import has no admitted destination.",
                                   "Check the file manifest, package root, and generated or missing modules."),
    "unresolved_callable": (SOURCE, "The indexed call site has no resolved callable.",
                            "Read the binding at this call site and check for an alias, indirect call, or external implementation."),
    "non_local_subprocess": (RUNTIME, "The trace reached a subprocess without an indexed local target.",
                             "Resolve the executable and arguments from configuration or capture them in a safe runtime observation."),
    "dynamic_path": (RUNTIME, "The resource path depends on runtime input or configuration.",
                     "Trace the path inputs and configuration. Observe the resolved destination if it is environment-dependent."),
    "type_only_expression": (SOURCE, "The expression changes the static type without checking the value at runtime.",
                             "Check whether a runtime guard or parser covers the same value on the relevant paths."),
    "unchecked_value": (SOURCE, "This use has no established runtime validation in the value trace.",
                        "Follow the exact value into the receiver and check for a guard, parser, or alternate unchecked path."),
    "callee_effects_unresolved": (SOURCE, "The value may change inside the called function.",
                                  "Inspect the implementation and aliases. Verify whether it mutates, replaces, or retains the value."),
    "mutable_helper_binding": (SOURCE, "The helper binding can be reassigned.",
                               "Inspect assignments and configuration to establish which helper is used on the selected path."),
    "unsupported_branch": (SOURCE, "Value analysis stopped at control flow it cannot prove.",
                           "Trace this value through each relevant branch, including early exits and exception handlers."),
    "unsupported_expression": (SOURCE, "Value analysis stopped at an expression it cannot model.",
                               "Read the expression and establish which input fields reach the result or side effect."),
    "unresolved_call": (SOURCE, "Value analysis could not follow this call.",
                        "Resolve the receiver and argument binding or inspect the runtime-selected implementation."),
    "helper_analysis_limit": (SOURCE, "Value analysis reached an internal helper limit or a recursive call.",
                              "Follow the helper chain from this site and verify the value at its next use."),
    "value_event_limit": (SOURCE, "Value analysis reached its per-handler evidence limit.",
                          "Inspect the remaining value flow from this site, focusing on the next consumer or runtime check."),
    "file_scope_only": (SOURCE, "The snapshot attributes this evidence to a file rather than a specific callable.",
                        "Locate the effect inside the file and verify which callback or worker can reach it."),
    "legacy_trace_scope": (SOURCE, "This snapshot supplies a file-level route trace.",
                           "Open the handler and verify which reported relationships belong to that callable."),
    "unparsed_target": (COVERAGE, "The target source could not be parsed into the snapshot.",
                        "Check the parser error and rebuild with the target source included."),
    "skipped_source_files": (COVERAGE, "The index skipped selected source files.",
                             "Review the source selection and index diagnostics to find and include any relevant files."),
    "syntax_error_files": (COVERAGE, "The index could not parse some selected files.",
                           "Review the index diagnostics and verify the parser mode or syntax before rebuilding."),
    "truncated_snapshot": (COVERAGE, "The imported graph export is truncated.",
                           "Export a complete graph for this scope and rerun the investigation."),
    "runtime_rows_skipped": (COVERAGE, "The index skipped runtime trace rows.",
                             "Check the runtime trace diagnostics and replace missing observations if they affect this investigation."),
    "trace_failed": (QUERY, "The trace returned an error before it could complete.",
                     "Read the query error and retry with a valid or narrower scope."),
}


def _site(record: dict, *, declaration: bool = False) -> dict | None:
    anchor = {key: record[key] for key in SOURCE_ANCHOR_KEYS
              if type(record.get(key)) in (str, int)}
    if declaration:
        for key in ("line", "column"):
            if type(record.get(f"start_{key}")) is int:
                anchor[key] = record[f"start_{key}"]
    return anchor if isinstance(anchor.get("file_path"), str) and anchor["file_path"] else None


def _declaration(api: SnapshotQuery, node_id: str | None) -> dict:
    node = api._nodes_by_id.get(node_id, {})
    path = _site(node, declaration=True)
    return {"id": node_id, **({"name": node["name"]} if node.get("name") else {}),
            **({"site": path} if path else {})}


def _route_candidates(api: SnapshotQuery, method: str, path: str) -> list[dict]:
    clues = []
    for node, route in route_entrypoints(api):
        local = route["path"]
        if route["method"] == method and route.get("path_scope") == "router_relative":
            if len(local) > 1 and local.startswith("/") and len(path) > len(local) and path.endswith(local):
                clues.append({**_declaration(api, node["id"]), "declared_path": local, "basis": "path_suffix"})
    return sorted(clues, key=lambda candidate: candidate["id"])


def _coverage_findings(coverage: dict):
    if coverage.get("truncated") is True:
        yield {"reason": "truncated_snapshot"}
    languages = coverage.get("source_index_coverage", {}).get("languages", {})
    for language, counts in sorted(languages.items()):
        for key in ("skipped_files", "syntax_error_files"):
            if counts.get(key, 0) > 0:
                yield {"reason": "skipped_source_files" if key == "skipped_files" else key,
                       "scope": language, "occurrences": counts[key]}
    enrichment = coverage.get("source_enrichment_coverage")
    if isinstance(enrichment, dict):
        for key in ("missing_files", "outside_root_files", "syntax_error_files"):
            count = enrichment.get(key)
            if type(count) is int and count > 0:
                yield {"reason": "syntax_error_files" if key == "syntax_error_files" else "skipped_source_files",
                       "scope": f"source enrichment ({key})", "occurrences": count}
    runtime = coverage.get("runtime_trace", {})
    if runtime.get("skipped_rows", 0) > 0:
        yield {"reason": "runtime_rows_skipped", "scope": "runtime trace", "occurrences": runtime["skipped_rows"]}


def _deduplicate(gaps: list[dict]) -> list[dict]:
    findings = {}
    for gap in gaps:
        reason = gap["reason"]
        site = gap.get("site")
        anchor = tuple(site.get(key) for key in SOURCE_ANCHOR_KEYS) if site else None
        key = (reason, anchor, gap.get("scope"))
        if anchor is None or not site.get("line"):
            key += (gap.get("source"), gap.get("target"), gap.get("subject"))
        if key not in findings:
            action, why, next_step = ACTIONS.get(reason, (
                SOURCE, f"The analyzer stopped with reason `{reason}`.",
                "Open the source at this site and identify the evidence needed to resolve this relationship.",
            ))
            findings[key] = {
                "reason": reason, "why": why, "next_step": next_step, "action": action,
                "custom_investigation": action in (SOURCE, RUNTIME),
                "occurrences": 0, **({"site": site} if site else {}),
                **{field: gap[field] for field in
                   ("scope", "subject", "candidates", "query_error", "site_basis") if field in gap},
                "evidence": [],
            }
        item = findings[key]
        item["occurrences"] += gap.get("occurrences", 1)
        evidence = {field: gap[field] for field in (
            "source", "target", "target_site", "edge_type", "origin", "operation", "property_path", "entrypoint", "via",
        ) if gap.get(field) is not None}
        if evidence and evidence not in item["evidence"]:
            item["evidence"].append(evidence)
    return list(findings.values())


def build_report(api: SnapshotQuery, request: dict) -> dict:
    stops: list[dict] = []
    mode = request["mode"]
    hints = request["source_hints"]
    if mode == "path":
        result = api.find_path(request["source"], request["target"], depth=request["depth"],
                               edge_types=frozenset(request["edge_types"]), stops=stops, scan_limit=request["limit"])
    elif mode == "entrypoint":
        result = trace_entrypoint(api, request["entrypoint"], request["depth"], request["limit"], stops=stops)
    else:
        result = api.get_trace_slice(request["path"], request["method"], depth=request["depth"],
                                     limit=request["limit"], stops=stops)
    metadata = result["metadata"]
    # Other explored branches are outside the answer when the requested path was found.
    gaps = []
    if not metadata.get("found"):
        for stop in stops:
            target_site = _declaration(api, stop.get("target")).get("site")
            gaps.append({**stop, "site": _site(stop), "target_site": target_site})
    if "error" in metadata:
        reason = metadata.get("stop_reason", "trace_failed")
        gap = {"reason": reason, "query_error": metadata["error"]}
        if reason == "ambiguous_entrypoint":
            gap["candidates"] = [_declaration(api, node_id) for node_id in metadata["candidate_ids"]]
        if reason == "route_not_indexed":
            gap["candidates"] = _route_candidates(api, request["method"], request["path"])
        if reason in ("path_endpoint_not_indexed", "entrypoint_not_indexed"):
            gap["subject"] = metadata.get("unresolved_endpoint") or request.get("entrypoint")
            gap["site"] = _declaration(api, gap["subject"]).get("site")
        if not gap.get("site") and len(hints) == 1:
            gap.update(site=_site(hints[0]), site_basis=hints[0]["basis"])
        gaps.insert(0, gap)
        status = "trace_failed" if reason == "trace_failed" else "unresolved"
    elif mode == "path":
        status = "path_found" if metadata["found"] else "bounded_miss"
        if status == "bounded_miss" and not gaps:
            last = _declaration(api, metadata.get("last_reached"))
            gaps.append({"reason": "path_not_recorded", "site": last.get("site"), "source": last["id"],
                         "target": request["target"]})
    else:
        status = "traced"
        for row in metadata.get("value_flow", []):
            if row.get("kind") == "boundary" and isinstance(row.get("reason"), str):
                gaps.append({**row, "source": row.get("callable"), "site": _site(row.get("site") or {}),
                             "site_basis": "value_analysis"})
        for row in metadata.get("effects", {}).get("file_context", []):
            gaps.append({**row, "reason": "file_scope_only", "site": _site(row)})
        if metadata.get("relationship_scope") == "file_context":
            handler = metadata["handler"]
            gaps.append({"reason": "legacy_trace_scope", "site": {"file_path": handler["file"],
                                                                    "line": handler.get("line")}})
    coverage = api.snapshot_coverage
    gaps.extend(_coverage_findings(coverage))
    findings = _deduplicate(gaps)
    return {
        "request": request, "status": status,
        "scope": "Gaps observed in this query and reported snapshot coverage.",
        "snapshot_coverage": coverage,
        "traversal": {key: value for key, value in metadata.get("traversal", {}).items() if key != "frontier"},
        "summary": {"findings": len(findings),
                    "custom_investigation": sum(item["custom_investigation"] for item in findings),
                    "by_action": dict(Counter(item["action"] for item in findings)),
                    "by_reason": dict(Counter(item["reason"] for item in findings))},
        "findings": findings,
        **({"last_reached": _declaration(api, metadata["last_reached"])} if metadata.get("last_reached") else {}),
        **({"destination": _declaration(api, request["target"])} if mode == "path" else {}),
        **({"path_nodes": [node["id"] for node in result["nodes"]]} if metadata.get("found") else {}),
    }


def _source_hint(value: str) -> dict:
    path, sep, line = value.rpartition(":")
    if not sep or not path or not line.isdecimal() or int(line) < 1:
        raise argparse.ArgumentTypeError("expected FILE:LINE with a positive line number")
    return {"file_path": path, "line": int(line), "basis": "provided_by_requester"}


def _location(site: dict | None) -> str:
    if not site:
        return "No indexed source location"
    coordinates = [str(site[key]) for key in ("line", "column") if site.get(key)]
    return ":".join((site["file_path"], *coordinates))


def _print_report(report: dict) -> None:
    summary = report["summary"]
    print(f"Investigation — {report['status'].replace('_', ' ')}")
    request = report["request"]
    if request["mode"] == "route":
        print(f"Route · {request['method']} {request['path']}")
    elif request["mode"] == "entrypoint":
        print(f"Entrypoint · {request['entrypoint']}")
    print(report["scope"])
    total, custom = summary["findings"], summary["custom_investigation"]
    print(f"{total} {'finding' if total == 1 else 'findings'} · "
          f"{custom} {'needs' if custom == 1 else 'need'} custom investigation")
    for hint in request["source_hints"]:
        print(f"Provided source anchor · {_location(hint)}")
    for item in report["findings"]:
        print(f"\n{_location(item.get('site'))} — {item['reason'].replace('_', ' ')} ({item['occurrences']})")
        if item.get("scope"):
            print(f"  Scope · {item['scope']}")
        print(f"  {item['why']}")
        print(f"  {item['action'].replace('_', ' ').capitalize()} · {item['next_step']}")
        for candidate in item.get("candidates", []):
            print(f"  Candidate · {_location(candidate.get('site'))} · {candidate['id']}")
    if "last_reached" in report:
        print(f"\nLast reached · {_location(report['last_reached'].get('site'))} · {report['last_reached']['id']}")
    if "destination" in report:
        print(f"Destination · {_location(report['destination'].get('site'))} · {report['destination']['id']}")
    if not summary["findings"]:
        print("The selected query recorded no investigation gaps.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python3 code-graph investigate",
                                     description="Report where a graph trace stops and how to investigate it.")
    parser.add_argument("--graph", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--trace", metavar="HTTP_PATH")
    mode.add_argument("--entrypoint", metavar="ID")
    mode.add_argument("--path", nargs=2, metavar=("FROM", "TO"))
    parser.add_argument("--method", type=str.upper, help="HTTP method for --trace (default: GET)")
    parser.add_argument("--edge-type", action="append", default=[], help="Restrict --path to this relationship type")
    parser.add_argument("--depth", type=int, help="Maximum hops (6 for a trace, 12 for a path)")
    parser.add_argument("--limit", type=int, help="Relationship budget (200 for a trace, 2,000 for a path)")
    parser.add_argument("--at", action="append", type=_source_hint, default=[], metavar="FILE:LINE",
                        help="Add a known source anchor to investigate even when the graph lacks the declaration")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.method and not args.trace:
        parser.error("--method requires --trace")
    if args.edge_type and not args.path:
        parser.error("--edge-type requires --path")
    max_limit = 20_000 if args.path else 2_000
    if args.limit is not None and not 1 <= args.limit <= max_limit:
        parser.error(f"--limit must be between 1 and {max_limit:,}")
    if args.depth is not None and not 0 <= args.depth <= MAX_TRACE_DEPTH:
        parser.error(f"--depth must be between 0 and {MAX_TRACE_DEPTH}")
    request = {
        "graph": str(args.graph.resolve()),
        "mode": "path" if args.path else "entrypoint" if args.entrypoint else "route",
        "depth": args.depth if args.depth is not None else 12 if args.path else DEFAULT_TRACE_DEPTH,
        "limit": args.limit if args.limit is not None else 2_000 if args.path else DEFAULT_TRACE_LIMIT,
        "source_hints": args.at,
    }
    if args.path:
        request.update(source=args.path[0], target=args.path[1], edge_types=args.edge_type)
    elif args.entrypoint:
        request["entrypoint"] = args.entrypoint
    else:
        request.update(path=args.trace, method=args.method or "GET")
    try:
        report = build_report(SnapshotQuery(args.graph), request)
    except (OSError, ValueError) as error:
        print(f"Could not investigate snapshot: {error}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        _print_report(report)
    return int(report["status"] == "trace_failed")
