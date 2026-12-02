"""Reduce runtime trace JSONL to per-file collection operations."""

import json
import sys
from collections import defaultdict
from pathlib import Path

from .python_symbols import python_module_names


def _load_runtime_metadata(path: Path, files: dict[str, str], python_roots: tuple[str, ...]) -> tuple[dict, dict]:
    """Resolve observations only to admitted, unambiguous source files."""
    modules, _ = python_module_names([file for file, language in files.items() if language == "python"],
                                     python_roots)
    operations = defaultdict(lambda: {"db_reads": set(), "db_writes": set()})
    operation_keys = {"read": "db_reads", "write": "db_writes"}
    accepted_rows = 0
    skipped_rows = {
        "malformed_json": 0,
        "invalid_record": 0,
        "unmatched_source": 0,
        "ambiguous_source": 0,
        "no_usable_operations": 0,
    }
    with path.open(encoding="utf-8") as trace_file:
        for line_number, line in enumerate(trace_file, 1):
            if not line.strip():
                continue
            try:
                trace = json.loads(line)
            except json.JSONDecodeError:
                print(f"Warning: skipped malformed trace on line {line_number}", file=sys.stderr)
                skipped_rows["malformed_json"] += 1
                continue
            if not isinstance(trace, dict) or not isinstance(trace.get("db_operations"), list):
                skipped_rows["invalid_record"] += 1
                continue
            module = trace.get("module_name")
            source = trace.get("source_path")
            if source is not None:
                if not isinstance(source, str) or not source.strip():
                    skipped_rows["invalid_record"] += 1
                    continue
                matches = [source] if source in files and files[source] != "json" else []
            elif isinstance(module, str) and module.strip():
                matches = [module] if module in files and files[module] == "python" else modules.get(tuple(module.split(".")), [])
            else:
                skipped_rows["invalid_record"] += 1
                continue
            if len(matches) != 1:
                skipped_rows["ambiguous_source" if matches else "unmatched_source"] += 1
                continue
            source = matches[0]
            db_operations = trace["db_operations"]
            usable_operation = False
            for operation in db_operations:
                if not isinstance(operation, dict):
                    continue
                kind = operation.get("type")
                collection = operation.get("collection")
                if (isinstance(kind, str) and kind in operation_keys
                        and isinstance(collection, str) and collection.strip()):
                    operations[source][operation_keys[kind]].add(collection)
                    usable_operation = True
            if usable_operation:
                accepted_rows += 1
            else:
                skipped_rows["no_usable_operations"] += 1

    metadata = {
        source: {"side_effects": {kind: sorted(names) for kind, names in effects.items()}}
        for source, effects in operations.items()
    }
    coverage = {
        "accepted_rows": accepted_rows,
        "skipped_rows": sum(skipped_rows.values()),
        "skipped_rows_by_reason": skipped_rows,
        "source_files": len(metadata),
        "checkout_revision": "unverified",
    }
    return metadata, coverage


def add_runtime_observations(graph: dict, path: Path, files: dict[str, str], python_roots: tuple[str, ...]) -> None:
    observations, coverage = _load_runtime_metadata(path, files, python_roots)
    graph["metadata"]["runtime_trace"] = coverage
    collection_nodes = {}
    for source, metadata in sorted(observations.items()):
        for key, verb in (("db_reads", "reads"), ("db_writes", "writes")):
            for name in metadata["side_effects"][key]:
                target = f"collection:{name}"
                collection_nodes[target] = {
                    "id": target, "type": "db_collection", "kind": "db_collection",
                    "name": name, "origin": "runtime_trace",
                }
                graph["edges"].append({
                    "source": source, "target": target, "type": verb, "origin": "runtime_trace",
                    "attributes": {"kind": "db", "evidence": ["observed"], "evidence_scope": "file"},
                })
    graph["nodes"].extend(collection_nodes.values())
