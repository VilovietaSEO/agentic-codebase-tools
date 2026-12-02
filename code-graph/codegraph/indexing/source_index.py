"""Select source files and publish a portable code graph without running the checkout."""

import argparse
import json
import os
import posixpath
import re
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryFile

from ..snapshot import graph_data, write_snapshot
from .adw_sources import declaration_inputs, scan_adw
from .python_symbols import collect_python_relationships
from .runtime_traces import add_runtime_observations
from .typescript_relationships import SCRIPT_SUFFIXES, add_typescript_relationships

SKIP_DIRECTORIES = {".git", ".hg", ".svn", ".venv", "__pycache__", "node_modules", "venv"}
TS_SUFFIXES = {".ts", ".tsx", ".mts", ".cts"}


@dataclass
class SourceSelection:
    mode: str
    repository: Path | None
    files: dict[str, str]
    languages: dict[str, dict[str, int]]
    manifest_inputs: list[Path]


def _git(root: Path, *args: str, input_data: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    command = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(root), *args]
    if input_data is None:
        return subprocess.run(command, env=env, capture_output=True, check=False)
    # Avoid duplex pipes when Git reads and writes long NUL-delimited path lists.
    with TemporaryFile() as request, TemporaryFile() as reply:
        request.write(input_data)
        request.seek(0)
        result = subprocess.run(command, env=env, stdin=request, stdout=reply, stderr=subprocess.PIPE, check=False)
        reply.seek(0)
        return subprocess.CompletedProcess(command, result.returncode, reply.read(), result.stderr)


def _repository(root: Path) -> Path | None:
    try:
        result = _git(root, "rev-parse", "--show-toplevel")
    except FileNotFoundError:
        return None
    if result.returncode:
        return None
    return Path(os.fsdecode(result.stdout.rstrip(b"\n"))).resolve()


def _revision(repository: Path | None) -> str:
    if repository is None:
        return "unverified"
    filters = _git(repository, "config", "-z", "--name-only", "--get-regexp", r"^filter\..+\.(clean|process|required)$")
    indexed = _git(repository, "ls-files", "--stage", "-z")
    if filters.returncode not in (0, 1) or indexed.returncode:
        return "unverified"
    entries = indexed.stdout.split(b"\0")[:-1]
    if any(entry.startswith(b"160000 ") for entry in entries):
        return "unverified"

    overrides = []
    if filters.returncode == 0:
        # Git status may spawn clean/process filters. A configured filter on
        # any tracked path makes the checkout revision unverified.
        filter_keys = {os.fsdecode(key) for key in filters.stdout.split(b"\0") if key}
        drivers = {key.removeprefix("filter.").rsplit(".", 1)[0] for key in filter_keys}
        paths = b"".join(entry.partition(b"\t")[2] + b"\0" for entry in entries)
        attributes = _git(repository, "check-attr", "-z", "--stdin", "filter", input_data=paths)
        if attributes.returncode or any(os.fsdecode(driver) in drivers for driver in attributes.stdout.split(b"\0")[2::3]):
            return "unverified"
        for key in sorted(filter_keys):
            overrides.extend(("-c", f"{key}={'false' if key.endswith('.required') else ''}"))
    head = _git(repository, "rev-parse", "--verify", "HEAD")
    status = _git(repository, *overrides, "status", "--porcelain=v1", "-z", "--untracked-files=normal", "--ignore-submodules=all")
    if head.returncode or status.returncode or status.stdout:
        return "unverified"
    return head.stdout.decode("ascii").strip()


def _raise_walk_error(error: OSError) -> None:
    raise error


def _walk_paths(root: Path):
    for directory, children, files in os.walk(root, onerror=_raise_walk_error):
        path = Path(directory)
        children[:] = [
            name for name in children
            if name not in SKIP_DIRECTORIES
            and not (path / name).is_symlink()
            and not (path / name / "pyvenv.cfg").is_file()
        ]
        yield from ((path / name).relative_to(root).as_posix() for name in files)


def _manifest_paths(manifest: Path) -> list[str]:
    paths = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(paths, list) or any(not isinstance(name, str) or not name for name in paths):
        raise ValueError("--file-manifest must contain a JSON array of non-empty relative paths.")
    return paths


def _source_language(path: Path) -> str | None:
    if path.name == "package.json":
        return "json"
    suffix = path.suffix
    if suffix in TS_SUFFIXES:
        return "typescript"
    if suffix in SCRIPT_SUFFIXES:
        return "javascript"
    if suffix == ".py":
        return "python"
    return None


def _readable_source(root: Path, relative: Path) -> bool:
    if any((root / parent).is_symlink() for parent in reversed(relative.parents)):
        return False
    path = root / relative
    try:
        target = path.resolve(strict=True)
    except (FileNotFoundError, NotADirectoryError, RuntimeError):
        return False
    return target.is_relative_to(root) and target.is_file()


def select_source_files(root: Path, manifest: Path | None = None) -> SourceSelection:
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f"Source root does not exist or is not a directory: {root}")
    repository = _repository(root)
    if manifest is not None:
        mode, names = "manifest", _manifest_paths(manifest)
    elif repository is not None:
        mode = "git"
        listed = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
        if listed.returncode:
            raise ValueError("Git could not list source paths in the selected checkout.")
        names = [os.fsdecode(name) for name in listed.stdout.split(b"\0") if name]
    else:
        mode, names = "walk", _walk_paths(root)

    files = {}
    languages = {}
    manifest_inputs = []
    candidates = set()
    for name in names:
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts or "\0" in name or not relative.parts:
            raise ValueError(f"Expected a root-relative source path, received {name!r}.")
        candidates.add(relative.as_posix())
    for name in sorted(candidates):
        relative = Path(name)
        language = _source_language(relative)
        if language is None and manifest is None:
            continue
        usable = _readable_source(root, relative)
        if manifest is not None:
            if not usable:
                raise ValueError(f"Manifest path must name a regular source file within the root: {name!r}.")
            manifest_inputs.append(root / relative)
        if language is None:
            continue
        coverage = languages.setdefault(language, {
            "selected_files": 0, "parsed_files": 0, "syntax_error_files": 0,
            "skipped_files": 0, "unresolved_sites": 0,
        })
        coverage["selected_files"] += 1
        if usable:
            files[name] = language
        else:
            coverage["skipped_files"] += 1
    return SourceSelection(mode, repository, files, languages, manifest_inputs)


def _protect_output(output: Path, inputs, *, label="the selected source or manifest") -> None:
    destination = output.resolve()
    try:
        destination_identity = destination.stat()
    except FileNotFoundError:
        destination_identity = None
    for path in inputs:
        if destination == path.resolve() or (
            destination_identity is not None and os.path.samestat(destination_identity, path.stat())
        ):
            raise ValueError(f"--output must differ from {label}: {path}.")


def _source_revision(root: Path, selection: SourceSelection) -> str:
    repository = selection.repository
    if repository is None:
        return "unverified"
    aliases = [name for name in selection.files if (root / name).is_symlink()]
    if selection.mode == "manifest" or aliases:
        indexed = _git(root, "ls-files", "--cached", "-z")
        tracked = set(indexed.stdout.split(b"\0"))
        selected = (os.fsencode(name) for name in selection.files)
        resolved = (os.fsencode((root / name).resolve().relative_to(root)) for name in aliases)
        if indexed.returncode or not tracked.issuperset(selected) or not tracked.issuperset(resolved):
            return "unverified"
    return _revision(repository)


def _json_members(text: str, start: int = 0):
    """Yield direct object members and their source offsets after JSON validation."""
    decoder = json.JSONDecoder()
    whitespace = re.compile(r"\s*")
    cursor = whitespace.match(text, start).end() + 1
    cursor = whitespace.match(text, cursor).end()
    while text[cursor] != "}":
        key_start = cursor
        key, key_end = decoder.raw_decode(text, cursor)
        colon = whitespace.match(text, key_end).end()
        value_start = whitespace.match(text, colon + 1).end()
        _, value_end = decoder.raw_decode(text, value_start)
        yield key, key_start, key_end, value_start
        cursor = whitespace.match(text, value_end).end()
        if text[cursor] == ",":
            cursor = whitespace.match(text, cursor + 1).end()


def _package_commands(document: dict, text: str):
    name = document.get("name")
    bin_map = document.get("bin")
    if not isinstance(bin_map, (str, dict)):
        return
    top_level = {item[0]: item[1:] for item in _json_members(text)}
    start, end, value_start = top_level["bin"]
    if isinstance(bin_map, str):
        if isinstance(name, str) and (command := name.rsplit("/", 1)[-1]):
            yield command, bin_map, start, end
        return
    commands = {item[0]: item[1:] for item in _json_members(text, value_start)}
    for command, target in sorted(bin_map.items()):
        if command:
            start, end, _ = commands[command]
            yield command, target, start, end


def _add_package_commands(graph: dict, root: Path, files: dict[str, str], coverage: dict[str, int]) -> None:
    origin = "adw_static_package_manifest"
    for filename, language in files.items():
        if language != "json":
            continue
        try:
            text = (root / filename).read_text(encoding="utf-8-sig")
            package = json.loads(text)
        except (UnicodeError, json.JSONDecodeError, RecursionError):
            coverage["syntax_error_files"] += 1
            continue
        coverage["parsed_files"] += 1
        if not isinstance(package, dict):
            continue
        parent = Path(filename).parent.as_posix()
        for command, target, start, end in _package_commands(package, text):
            line = text.count("\n", 0, start) + 1
            line_start = text.rfind("\n", 0, start) + 1
            anchor = {"file_path": filename, "line": line, "column": start - line_start + 1,
                      "end_line": line, "end_column": end - line_start + 1, "column_unit": "unicode_code_point"}
            entrypoint = "cli_command:" + json.dumps([filename, command, line, anchor["column"]], separators=(",", ":"))
            entrypoint_node = {
                "id": entrypoint, "kind": "cli_command", "type": "cli_command", "name": command, "origin": origin,
                "file_path": filename, "start_line": line, "start_column": anchor["column"],
                "end_line": line, "end_column": anchor["end_column"], "column_unit": anchor["column_unit"],
                "metadata": {"declared_path": target if isinstance(target, str) else None,
                             "callback_count": 1, "resolved_callback_count": 0},
            }
            graph["nodes"].append(entrypoint_node)
            resolved = None
            if isinstance(target, str) and target and not posixpath.isabs(target):
                candidate = posixpath.normpath(posixpath.join(parent, target))
                if files.get(candidate) in {"javascript", "typescript", "python"} and (
                    parent == "." or candidate.startswith(parent + "/")
                ):
                    resolved = candidate
            if resolved is None:
                coverage["unresolved_sites"] += 1
                resolved = entrypoint + ":target"
                graph["nodes"].append({
                    "id": resolved, "kind": "missing_endpoint", "type": "missing_endpoint", "origin": origin,
                    "metadata": {"reason": "bin_target_not_admitted", "declared_path": target if isinstance(target, str) else None},
                })
            else:
                entrypoint_node["metadata"]["resolved_callback_count"] = 1
            for edge_type, source, destination in (
                ("registers", filename, entrypoint), ("dispatches_to", entrypoint, resolved),
            ):
                graph["edges"].append({
                    "id": f"{entrypoint}:{edge_type}", "source": source, "target": destination,
                    "type": edge_type, "origin": origin, **anchor, "attributes": {"evidence_kind": "declared"},
                })


def _merge_coverage(selection: SourceSelection, language: str, observed: dict[str, int]) -> None:
    coverage = selection.languages[language]
    for key in ("parsed_files", "syntax_error_files", "skipped_files", "unresolved_sites"):
        coverage[key] += observed.get(key, 0)


def build_source_snapshot(
    root: Path, manifest: Path | None = None, *, output: Path | None = None,
    adw: bool = False, runtime_trace: Path | None = None, python_roots: tuple[str, ...] = (),
) -> dict:
    root = root.resolve()
    selection = select_source_files(root, manifest)
    declarations = declaration_inputs(root) if adw else ()
    if not declarations and not any(language != "json" for language in selection.files.values()):
        raise ValueError("No supported source files were selected (TypeScript, JavaScript, and Python).")
    if output is not None:
        if runtime_trace is not None:
            _protect_output(output, (runtime_trace,), label="--runtime-traces")
        _protect_output(output, declarations, label="the selected workflow declaration")
        if manifest is not None:
            inputs = [manifest, *selection.manifest_inputs]
        else:
            inputs = (root / name for name in selection.files)
        _protect_output(output, inputs)
    revision = _source_revision(root, selection)
    nodes = [
        {"id": name, "kind": "file", "type": "file", "name": Path(name).name,
         "file_path": name, "language": language, "origin": "adw_source_index"}
        for name, language in sorted(selection.files.items())
    ]
    graph = {
        "schema_version": "3.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "metadata": {
            "producer": "adw_source_index",
            "source_index_coverage": {
                "selection_mode": selection.mode,
                "checkout_revision": revision,
                "languages": selection.languages,
            },
        },
        "nodes": nodes,
        "edges": [],
    }
    if "json" in selection.languages:
        _add_package_commands(graph, root, selection.files, selection.languages["json"])
    if any(language in {"typescript", "javascript"} for language in selection.files.values()):
        observed = add_typescript_relationships(graph, root, None, full_source=True)
        for language, counts in observed["source_language_coverage"].items():
            _merge_coverage(selection, language, counts)
    python_files = [name for name, language in selection.files.items() if language == "python"]
    if python_files:
        observed = collect_python_relationships(root, python_files, python_roots=python_roots)
        resources = {node["id"]: node for node in graph["nodes"] if node["type"] == "file_resource"}
        graph["nodes"].extend(
            node for node in observed["nodes"]
            if node["type"] != "file_resource" or resources.get(node["id"]) != node
        )
        graph["edges"].extend(observed["edges"])
        _merge_coverage(selection, "python", observed["coverage"])
    if adw:
        declared_nodes, declared_edges = scan_adw(root, declarations)
        nodes_by_id = {node["id"]: node for node in graph["nodes"]}
        for node in declared_nodes:
            node["origin"] = "adw_workflow_declaration"
            target = nodes_by_id.get(node["id"])
            if target is None:
                graph["nodes"].append(node)
            else:
                target.update({"metadata": {**target.get("metadata", {}), **node["metadata"]}})
        graph["edges"].extend({
            **edge, "origin": "adw_workflow_declaration",
            "attributes": {"evidence_kind": "declared"},
        } for edge in declared_edges)
    if runtime_trace is not None:
        add_runtime_observations(graph, runtime_trace, selection.files, python_roots)
    if revision != "unverified" and _source_revision(root, selection) != revision:
        graph["metadata"]["source_index_coverage"]["checkout_revision"] = "unverified"
    return graph_data(graph)


def _import_cycles(graph: dict) -> list[list[str]]:
    """Return cycle witnesses in the file dependency graph."""
    files = {node["id"]: node.get("file_path") for node in graph["nodes"]}
    adjacency = defaultdict(set)
    for edge in graph["edges"]:
        if edge["type"] == "imports" and edge.get("attributes", {}).get("evidence_kind") == "static_resolved":
            source, target = files.get(edge["source"]), files.get(edge["target"])
            if source and target and source != target:
                adjacency[source].add(target)

    visited = set()
    cycles = []
    for file in sorted(adjacency):
        if file in visited:
            continue
        visited.add(file)
        path = [file]
        active = {file: 0}
        pending = [iter(sorted(adjacency[file]))]
        while pending:
            neighbor = next(pending[-1], None)
            if neighbor is None:
                pending.pop()
                del active[path.pop()]
            elif neighbor in active:
                cycles.append(path[active[neighbor]:] + [neighbor])
            elif neighbor not in visited:
                visited.add(neighbor)
                active[neighbor] = len(path)
                path.append(neighbor)
                pending.append(iter(sorted(adjacency.get(neighbor, ()))))
    return cycles


def main(argv=None, *, command="index-source") -> int:
    parser = argparse.ArgumentParser(
        prog=f"python3 code-graph {command}", description="Build a portable snapshot from selected source files.",
    )
    parser.add_argument("--base-path", type=Path, default=Path.cwd(), help="Root of the source tree")
    parser.add_argument("--output", "-o", type=Path, help="Path for the graph snapshot")
    parser.add_argument("--file-manifest", type=Path, help="JSON array of paths relative to the source root")
    parser.add_argument("--python-root", action="append", default=[], metavar="PATH",
                        help="Additional repository-relative Python import root. Repeat for multiple packages.")
    parser.add_argument("--adw-declarations", action="store_true", default=command == "generate",
                        help="Include ADW task, role, and hook declarations")
    parser.add_argument("--runtime-traces", type=Path, help="JSONL with observed database operations")
    parser.add_argument("--validate", action="store_true", help="Check the snapshot and report import cycles without writing")
    parser.add_argument("--format", "-f", choices=["pretty", "compact"], default="compact")
    args = parser.parse_args(argv)
    if args.output is None and not args.validate:
        if command == "generate":
            args.output = Path("code_graph_universal.json")
        else:
            parser.error("provide --output or --validate")

    try:
        python_roots = []
        for name in args.python_root:
            relative = Path(name)
            root = args.base_path.resolve()
            directory = (root / relative).resolve()
            if relative.is_absolute() or ".." in relative.parts or not directory.is_relative_to(root) or not directory.is_dir():
                raise ValueError(f"Python import root must be a directory inside the checkout: {name!r}.")
            python_roots.append(relative.as_posix())
        graph = build_source_snapshot(
            args.base_path, args.file_manifest, output=None if args.validate else args.output,
            adw=args.adw_declarations, runtime_trace=args.runtime_traces, python_roots=tuple(python_roots),
        )
        if args.validate:
            cycles = _import_cycles(graph)
            print(f"Graph Validation Results\nCircular dependencies: {len(cycles)}")
            for cycle in cycles:
                print(" -> ".join(cycle))
        else:
            write_snapshot(args.output, graph, indent=2 if args.format == "pretty" else None)
            print(f"Indexed {len(graph['nodes'])} nodes and {len(graph['edges'])} edges to {args.output}")
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"Could not index source: {error}\n")
    if args.runtime_traces is not None:
        coverage = graph["metadata"]["runtime_trace"]
        print(f"Runtime trace rows: {coverage['accepted_rows']} accepted, {coverage['skipped_rows']} skipped. "
              "Checkout revision is unverified.", file=sys.stderr)
    return 0
