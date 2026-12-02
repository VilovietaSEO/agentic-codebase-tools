"""Compare source-verified Code Graph and Gortex cases in isolated checkouts."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import signal
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from urllib.request import ProxyHandler, Request, build_opener

ADW = Path(__file__).resolve().parents[2]
CLI = (sys.executable, str(ADW / "code-graph"))
LANGUAGE_SUFFIXES = {".py", ".js", ".jsx", ".cjs", ".mjs", ".ts", ".tsx", ".cts", ".mts"}
NODE_SUFFIXES = LANGUAGE_SUFFIXES - {".py"}
KINDS = {"symbol", "calls", "callers", "imports", "path", "dispatches_to", "spawns",
         "registers", "validates_with", "value_flow", "writes", "reads"}
ENTRYPOINT_TYPES = {"http_route", "mcp_tool", "cli_command", "scheduled_job"}
DEPTH = 6
LIMIT = 200
TIME = Path("/usr/bin/time")
DARWIN = sys.platform == "darwin"
HTTP = build_opener(ProxyHandler({}))


def json_file(path):
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def read_manifest(path):
    document = json_file(path)
    workloads = document.get("workloads") if isinstance(document, dict) else None
    if not isinstance(workloads, list) or not workloads:
        raise ValueError("case manifest requires a nonempty workloads array")
    names = set()
    for workload in workloads:
        if not isinstance(workload, dict):
            raise ValueError("each workload must be an object")
        name = workload.get("id")
        if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", name) or name in names:
            raise ValueError(f"invalid or duplicate workload id {name!r}")
        names.add(name)
        for field in ("root", "revision", "files"):
            if not isinstance(workload.get(field), str) or not workload[field]:
                raise ValueError(f"{name}: {field} must be a nonempty string")
        for field in ("root", "files"):
            workload[field] = (path.parent / workload[field]).resolve()
        cases = workload.get("cases")
        if not isinstance(cases, list) or not cases:
            raise ValueError(f"{name}: cases must be nonempty")
        seen_cases = set()
        for case in cases:
            if not isinstance(case, dict) or not isinstance(case.get("id"), str) or not case["id"]:
                raise ValueError(f"{name}: each case needs an id")
            key = case["id"]
            if key in seen_cases or case.get("kind") not in KINDS or case.get("expected") not in {
                "present", "absent", "unresolved",
            }:
                raise ValueError(f"{name}/{key}: duplicate id or invalid kind or expected observation")
            seen_cases.add(key)
            for role in ("source", "target", "site"):
                if role == "site" and role not in case:
                    continue
                if role == "target" and role not in case and case.get("resource"):
                    continue
                anchor = case.get(role)
                if (not isinstance(anchor, dict) or not isinstance(anchor.get("file_path"), str)
                        or type(anchor.get("line")) is not int or anchor["line"] < 1
                        or ("column" in anchor and (type(anchor["column"]) is not int or anchor["column"] < 1))):
                    raise ValueError(f"{name}/{key}: invalid {role} anchor")
            if case["kind"] == "symbol" and not case["source"].get("name"):
                raise ValueError(f"{name}/{key}: symbol source requires a name")
            overrides = case.get("gortex_ids", {})
            if (not isinstance(overrides, dict) or overrides.keys() - {"source", "target"}
                    or any(not isinstance(value, str) or not value for value in overrides.values())):
                raise ValueError(f"{name}/{key}: gortex_ids must contain source and/or target string IDs")
        yield workload


def git(root, *args, env=None):
    clean = {key: value for key, value in os.environ.items() if key in {"PATH", "TMPDIR"}}
    clean.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    if env is not None:
        clean.update(env)
    return subprocess.check_output(
        ["git", "--no-optional-locks", "-c", f"core.hooksPath={os.devnull}",
         "-c", "core.fsmonitor=false", "-C", str(root), *args],
        env=clean, stderr=subprocess.PIPE, text=True, timeout=60,
    )


def prepare_checkout(workload, staging, manifest):
    root = workload["root"]
    if Path(git(root, "rev-parse", "--show-toplevel").strip()).resolve() != root:
        raise ValueError(f"{workload['id']}: root must name the checkout root")
    expected_revision = workload["revision"]
    actual_revision = git(root, "rev-parse", "HEAD").strip()
    if actual_revision != expected_revision:
        raise ValueError(f"{workload['id']}: expected revision {expected_revision}, found {actual_revision}")
    selected = json_file(workload["files"])
    tracked = {}
    for entry in git(root, "ls-tree", "-rz", actual_revision).split("\0"):
        if not entry:
            continue
        attributes, relative = entry.split("\t", 1)
        mode, kind, object_id = attributes.split()
        if mode in {"100644", "100755"} and kind == "blob":
            tracked[relative] = object_id
    blob_hash = hashlib.sha256 if len(actual_revision) == 64 else hashlib.sha1
    if not isinstance(selected, list) or not selected or any(type(item) is not str for item in selected):
        raise ValueError(f"{workload['id']}: files must select one or more tracked paths")
    if len(set(selected)) != len(selected):
        raise ValueError(f"{workload['id']}: repeated selected paths")
    staging.mkdir()
    digest = hashlib.sha256()
    for relative in sorted(selected):
        path = Path(relative)
        source = root / path
        if (path.is_absolute() or any(part in {".git", ".."} for part in path.parts)
                or relative not in tracked or source.resolve() != source
                or not source.is_file()):
            raise ValueError(f"{workload['id']}: cannot stage selected path {relative!r}")
        source_bytes = source.read_bytes()
        git_header = f"blob {len(source_bytes)}".encode("ascii") + b"\0"
        if blob_hash(git_header + source_bytes).hexdigest() != tracked[relative]:
            raise ValueError(f"{workload['id']}: selected path differs from its pinned blob: {relative!r}")
        destination = staging / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source_bytes)
        digest.update(relative.encode() + b"\0" + hashlib.sha256(source_bytes).digest())
    tracked_bytes = hashlib.sha256(workload["files"].read_bytes()).hexdigest()
    for case in workload["cases"]:
        for role in ("source", "target", "site"):
            if role not in case:
                continue
            anchor = case[role]
            if anchor["file_path"] not in selected:
                raise ValueError(f"{workload['id']}/{case['id']}: {role} outside selected source")
            source = staging / anchor["file_path"]
            lines = max(1 if anchor.get("node_type") == "file" else 0, len(source.read_bytes().splitlines()))
            if anchor["line"] > lines:
                raise ValueError(f"{workload['id']}/{case['id']}: {role} line outside selected file")
    git(staging, "init", "-q", "--template=")
    git(staging, "add", "-f", "--", ".")
    identity = {"GIT_AUTHOR_NAME": "Code Graph benchmark", "GIT_COMMITTER_NAME": "Code Graph benchmark",
                "GIT_AUTHOR_EMAIL": "benchmark@localhost", "GIT_COMMITTER_EMAIL": "benchmark@localhost"}
    git(staging, "commit", "-qm", "Staged selected files", env=identity)
    manifest.write_text(json.dumps(sorted(selected)), encoding="utf-8")
    return selected, {
        "input_revision": actual_revision, "input_selection_manifest_sha256": tracked_bytes,
        "selected_content_sha256": digest.hexdigest(), "selected_files": len(selected),
        "comparison_scope": "Identical staged file manifest on both engines, with per-engine parser coverage below.",
    }


def stop_process_group(process, sig):
    try:
        os.killpg(process.pid, sig)
    except ProcessLookupError:
        pass


def measure(command, *, env=None, cwd=None):
    command = list(map(str, command))
    if TIME.is_file() and DARWIN:
        prefix = [str(TIME), "-l"]
        rss_pattern, multiplier = r"^\s*(\d+)\s+maximum resident set size$", 1
    elif TIME.is_file() and sys.platform.startswith("linux"):
        prefix = [str(TIME), "-f", "__ADW_BENCH_PEAK_RSS_KIB__=%M"]
        rss_pattern, multiplier = r"^__ADW_BENCH_PEAK_RSS_KIB__=(\d+)$", 1024
    else:
        prefix, rss_pattern, multiplier = [], r"$^", 1
    start = time.perf_counter()
    with subprocess.Popen(prefix + command, env=env, cwd=cwd, start_new_session=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        try:
            stdout, stderr_bytes = process.communicate(timeout=180)
        except subprocess.TimeoutExpired:
            stop_process_group(process, signal.SIGKILL)
            process.communicate()
            return {"command": command, "seconds": time.perf_counter() - start, "exit": None,
                    "error": "command timed out"}, b""
    elapsed = time.perf_counter() - start
    stderr = stderr_bytes.decode(errors="replace")
    match = re.search(rss_pattern, stderr, re.MULTILINE)
    result = {"command": command, "seconds": elapsed, "exit": process.returncode,
              "peak_rss_bytes": int(match[1]) * multiplier if match else None,
              "stdout_bytes": len(stdout)}
    if process.returncode:
        result["error"] = stderr[:1000].strip()
    return result, stdout


def json_result(data):
    if not data:
        return {}
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError("expected graph or query JSON object")
    return value


def sample_summary(samples):
    elapsed = [sample["seconds"] for sample in samples if sample.get("exit") == 0]
    if not elapsed:
        return {"samples": samples}
    peaks = [sample.get("peak_rss_bytes") for sample in samples]
    return {"samples": samples, "median_seconds": statistics.median(elapsed),
            "min_seconds": min(elapsed), "max_seconds": max(elapsed),
            "max_process_rss_bytes": max((value for value in peaks if value is not None), default=None)}


@contextmanager
def gortex_daemon(binary, scratch):
    for entry in ("config", "cache", "data", "tmp"):
        (scratch / entry).mkdir()
    short_socket = scratch / "g.sock"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as port:
        port.bind(("127.0.0.1", 0))
        listener = f"127.0.0.1:{port.getsockname()[1]}"
    token = secrets.token_urlsafe(24)
    base_url = f"http://{listener}"
    env = {"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C",
           "TMPDIR": str(scratch / "tmp"),
           "XDG_CONFIG_HOME": str(scratch / "config"), "XDG_DATA_HOME": str(scratch / "data"),
           "XDG_CACHE_HOME": str(scratch / "cache"), "GORTEX_DAEMON_SOCKET": str(short_socket),
           "GORTEX_DAEMON_PIDFILE": str(scratch / "g.pid"), "GORTEX_DAEMON_STATEFILE": str(scratch / "state"),
           "GORTEX_TELEMETRY": "0", "GORTEX_DAEMON_HTTP_TOKEN": token,
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GOPROXY": "off", "GOSUMDB": "off", "GOTOOLCHAIN": "local"}
    command = [binary, "daemon", "start", "--http-addr", listener, "--backend-path",
               str(scratch / "store.sqlite"), "--tools", "readonly"]
    with (scratch / "daemon.log").open("w+", encoding="utf-8") as log:
        started = time.perf_counter()
        daemon = subprocess.Popen(command, env=env, cwd=scratch, stdout=log, stderr=log,
                                  start_new_session=True)
        try:
            while True:
                if daemon.poll() is not None or time.perf_counter() - started >= 10:
                    log.seek(0)
                    raise RuntimeError(f"Gortex did not become ready: {log.read()[-800:]}")
                try:
                    with HTTP.open(Request(base_url + "/v1/graph", headers={"Authorization": f"Bearer {token}"}),
                                   timeout=0.5):
                        break
                except OSError:
                    time.sleep(0.05)
            info = {"command": command, "seconds": time.perf_counter() - started, "exit": 0}
            yield env, base_url, token, info
        finally:
            if daemon.poll() is None:
                stop_process_group(daemon, signal.SIGTERM)
                try:
                    daemon.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    stop_process_group(daemon, signal.SIGKILL)
                    daemon.wait(timeout=5)


def export_graph(base_url, token, path):
    # A daemon is scoped to one staged checkout. The unfiltered endpoint includes totals.
    url = base_url + "/v1/graph"
    started = time.perf_counter()
    request = Request(url, headers={"Authorization": f"Bearer {token}"})
    with HTTP.open(request, timeout=90) as response, path.open("wb") as output:
        shutil.copyfileobj(response, output)
    return {"command": ["GET", url], "seconds": time.perf_counter() - started, "exit": 0,
            "output_bytes": path.stat().st_size}


def check_export(graph):
    nodes, edges = graph.get("nodes"), graph.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise ValueError("Gortex did not return a complete-format JSON graph")
    stats = graph.get("stats") or {}
    known_counts = {key: graph.get(f"total_{key}", stats.get(f"total_{key}")) for key in ("nodes", "edges")}
    returned = {"nodes": len(nodes), "edges": len(edges)}
    truncated = graph.get("truncated") is True or any(
        count is not None and returned[key] < count for key, count in known_counts.items()
    )
    return {"returned": returned, "declared_totals": known_counts, "truncated": truncated,
            "count_proof": all(known_counts[key] == returned[key] for key in returned)}


def node_type(node):
    return node.get("type", node.get("kind"))


def relative_path(record, prefix):
    filename = record.get("file_path", "")
    return filename.removeprefix(f"{prefix}/") if prefix and isinstance(filename, str) else filename


def matches_site(record, anchor, prefix, *, declaration=False):
    line = record.get("start_line" if declaration else "line")
    column = record.get("start_column" if declaration else "column")
    if declaration and node_type(record) == "file" and not line:
        line = 1
    return (
        relative_path(record, prefix) == anchor["file_path"]
        and line == anchor["line"]
        and ("column" not in anchor or column == anchor["column"])
        and ("node_type" not in anchor or node_type(record) == anchor["node_type"])
        and ("name" not in anchor or record.get("name") == anchor["name"])
    )


class Projection:
    def __init__(self, graph, prefix=""):
        nodes = graph.get("nodes", graph.get("results", [])) or []
        if isinstance(nodes, dict):
            nodes = [{**record, "id": key} for key, record in nodes.items()]
        self.nodes = {node["id"]: node for node in nodes}
        self.edges = graph.get("edges") or []
        self.prefix = prefix
        self.graph = graph

    def anchor_ids(self, anchor):
        return {key for key, node in self.nodes.items() if matches_site(node, anchor, self.prefix, declaration=True)}

    def coverage(self, selected):
        actual = {relative_path(node, self.prefix) for node in self.nodes.values() if node_type(node) == "file"}
        return {"indexed_files": len(actual), "selected_paths_without_file_nodes": sorted(set(selected) - actual),
                "file_nodes_outside_selected_paths": sorted(actual - set(selected), key=str),
                "nodes": len(self.nodes), "edges": len(self.edges)}


def outcome(case, observed, evidence=(), *, reason=None):
    expected = case["expected"]
    if observed == "unsupported":
        verdict = "unsupported"
    elif observed == "unavailable":
        verdict = "unavailable"
    elif expected == observed or observed == "other_target" and expected == "absent":
        verdict = "correct"
    elif observed == "absent" and expected == "present":
        verdict = "missing"
    else:
        verdict = "incorrect"
    result = {"verdict": verdict, "observed": observed, "evidence": list(evidence)[:20]}
    if reason:
        result["reason"] = reason
    return result


def edge_from(edge):
    return edge.get("source", edge.get("from"))


def edge_to(edge):
    return edge.get("target", edge.get("to"))


def edge_kind(edge):
    return edge.get("type", edge.get("kind"))


def important_edge(edge):
    return {key: edge[key] for key in ("id", "source", "target", "from", "to", "type", "kind", "file_path",
                                       "line", "column", "origin", "tier", "attributes") if key in edge}


def resource_name(node):
    return node.get("name") or (node.get("metadata") or {}).get("declared_path")


def assess_graph(case, projection, engine, *, truncated=False):
    kind = case["kind"]
    source_ids = projection.anchor_ids(case["source"])
    if kind == "symbol":
        matches = [projection.nodes[node_id] for node_id in sorted(source_ids)]
        if not matches and truncated:
            return outcome(case, "unavailable", reason="truncated symbol results")
        return outcome(case, "present" if matches else "absent", matches)
    if kind == "path":
        return outcome(case, "unsupported", reason="path proof requires the engine's trace query")
    if kind == "value_flow":
        return outcome(case, "unsupported", reason="value-flow proof requires a populated entrypoint trace")
    relation = "calls" if kind == "callers" else kind
    supplemental = {"dispatches_to", "registers", "validates_with", "writes", "reads"}
    if engine == "gortex" and relation in supplemental and (
        case.get("resource") or not any(edge_kind(edge) == relation for edge in projection.edges)
    ):
        return outcome(case, "unsupported", reason="no comparable exported relationship in this representation")
    if not source_ids:
        return outcome(case, "unavailable", reason="source declaration anchor is absent from this result")
    target_ids = projection.anchor_ids(case.get("target", {})) if "target" in case else set()
    candidate_edges = [edge for edge in projection.edges if edge_from(edge) in source_ids
                       and edge_kind(edge) == relation]
    same_site_edges = [edge for edge in candidate_edges if "site" not in case
                       or matches_site(edge, case["site"], projection.prefix)]
    if case.get("resource"):
        matches = [edge for edge in same_site_edges if (
            resource_name(projection.nodes.get(edge_to(edge), {})) == case["resource"]
            or (edge.get("attributes") or {}).get("declared_path") == case["resource"]
        )]
    else:
        matches = [edge for edge in same_site_edges if edge_to(edge) in target_ids]
    resolved_matches = [edge for edge in matches if edge.get("origin") != "text_matched" and
                        (edge.get("attributes") or {}).get("evidence_kind") != "static_inferred"]
    if resolved_matches:
        return outcome(case, "present", map(important_edge, resolved_matches))
    unresolved = [edge for edge in same_site_edges if edge.get("origin") == "text_matched" or
                  node_type(projection.nodes.get(edge_to(edge), {})) == "missing_endpoint" or
                  (edge_to(edge) or "").startswith("unresolved::")]
    if unresolved:
        return outcome(case, "unresolved", map(important_edge, unresolved))
    if same_site_edges and "site" in case:
        return outcome(case, "other_target", map(important_edge, same_site_edges))
    if truncated:
        return outcome(case, "unavailable", reason="truncated query or export could omit the relationship")
    if not same_site_edges and "site" in case and any(
        not edge.get("file_path") or not edge.get("line")
        or "column" in case["site"] and not edge.get("column") for edge in candidate_edges
    ):
        return outcome(case, "unavailable", reason="candidate source coordinates are incomplete")
    if not target_ids and not case.get("resource") and case["expected"] != "absent":
        return outcome(case, "unavailable", reason="target declaration anchor is absent from this result")
    return outcome(case, "absent")


def query_command(case, projection, *, binary=None, checkout=None, snapshot=None):
    kind = case["kind"]
    if kind == "symbol":
        name = case["source"]["name"]
        if binary:
            return [binary, "query", "symbol", name, "--index", checkout, "--format", "json", "--limit", LIMIT]
        return [*CLI, "query", "--graph", snapshot, "--json", "--symbol", name, "--limit", LIMIT]
    ids = {}
    for role in ("source", "target"):
        if role not in case:
            continue
        override = case.get("gortex_ids", {}).get(role) if binary else None
        if override:
            ids[role] = override
            continue
        candidates = projection.anchor_ids(case[role])
        if kind == "value_flow" and role == "source" or kind in {"registers", "dispatches_to"}:
            entries = {node_id for node_id in candidates if node_type(projection.nodes[node_id]) in ENTRYPOINT_TYPES}
            if role == "source" and kind in {"value_flow", "dispatches_to"} or role == "target" and kind == "registers":
                candidates = entries
            elif role == "target" and kind == "dispatches_to":
                candidates -= entries
        if len(candidates) == 1:
            ids[role] = next(iter(candidates))
    source, target = ids.get("source"), ids.get("target")
    if binary:
        tail = ["--index", checkout, "--format", "json"]
        if kind in {"calls", "callers"} and target and case["expected"] != "unresolved":
            return [binary, "query", "callers", target, *tail, "--depth", 1, "--limit", LIMIT]
        if kind in {"calls", "callers"} and source:
            return [binary, "query", "calls", source, *tail, "--depth", 1, "--limit", LIMIT]
        if kind == "path" and source and target:
            return [binary, "trace", source, target, *tail, "--depth", DEPTH, "--include-references=false"]
        return None
    command = [*CLI, "query", "--graph", snapshot, "--json"]
    if kind == "path" and source and target:
        return [*command, "--path", source, target, "--depth", DEPTH, "--edge-type", "calls"]
    if kind == "value_flow" and source:
        return [*command, "--entrypoint", source, "--depth", DEPTH, "--limit", LIMIT]
    if kind in {"calls", "callers"} and target and case["expected"] != "unresolved":
        return [*command, "--neighborhood", target, "--direction", "incoming", "--depth", 1, "--edge-type", "calls"]
    if kind != "path" and kind != "value_flow" and source:
        relation = "calls" if kind == "callers" else kind
        return [*command, "--neighborhood", source, "--direction", "outgoing", "--depth", 1, "--edge-type", relation]
    return None


def assess_query(case, result, baseline, engine):
    metadata = result.get("metadata", {})
    if case["kind"] == "path":
        found = result.get("found", metadata.get("found"))
        if not isinstance(found, bool):
            return outcome(case, "unavailable", reason="missing path result flag")
        routes = result.get("paths", [])
        if found:
            edges = result.get("edges", []) or [edge for route in routes for edge in route.get("edges", [])]
            if not edges or any(edge_kind(edge) != "calls" for edge in edges):
                return outcome(case, "unavailable", reason="route does not consist of comparable call edges")
            if any(edge.get("origin") == "text_matched" for edge in edges):
                return outcome(case, "unresolved", map(important_edge, edges))
            return outcome(case, "present", map(important_edge, edges))
        gap = result.get("gap") or {}
        traversal = metadata.get("traversal") or {}
        frontier = traversal.get("frontier", [])
        boundaries = gap.get("boundary_hits", [])
        if boundaries or any(item.get("reason") == "unresolved" for item in frontier):
            return outcome(case, "unresolved", boundaries or frontier)
        return outcome(case, "absent", reason="bounded miss within the requested call depth")
    if case["kind"] == "value_flow":
        flows = metadata.get("value_flow", [])
        matches = []
        for flow in flows:
            if flow.get("kind") != "consumer" or not flow.get("validation"):
                continue
            property_path = flow.get("property_path", [])
            if matches_site(flow.get("site", {}), case["target"], baseline.prefix) and (
                "property" not in case or ".".join(property_path) == case["property"]
            ):
                matches.append(flow)
        return outcome(case, "present" if matches else "absent", matches)
    truncated = bool(metadata.get("truncated") or result.get("truncated"))
    projection = Projection(result, baseline.prefix)
    if case["kind"] != "symbol":
        # Neighborhoods omit nodes outside the surviving edges. Retain declaration IDs from
        # the source-readback graph so a genuine empty result remains distinguishable.
        for role in ("source", "target"):
            if role not in case:
                continue
            for node_id in baseline.anchor_ids(case[role]):
                projection.nodes.setdefault(node_id, baseline.nodes[node_id])
    return assess_graph(case, projection, engine, truncated=truncated)


def measure_case(case, projection, runs, label, *, binary=None, checkout=None, snapshot=None, env=None, cwd=None):
    command = query_command(case, projection, binary=binary, checkout=checkout, snapshot=snapshot)
    if command is None:
        return {"outcome": outcome(case, "unsupported", reason="no comparable query for these anchors")}
    records = []
    observed = []
    result_counts = []
    for _ in range(runs):
        sample, output = measure(command, env=env, cwd=cwd)
        records.append(sample)
        successful_miss = not binary and case["kind"] == "symbol" and sample["exit"] == 1 and output.startswith(b"{")
        if sample["exit"] == 0 or successful_miss:
            result = json_result(output)
            observed.append(assess_query(case, result, projection, label))
            result_counts.append({
                "nodes": len(result.get("nodes", result.get("results")) or []),
                "edges": len(result.get("edges") or []),
                "paths": len(result.get("paths") or []),
            })
        else:
            observed.append(outcome(case, "unavailable", reason=sample.get("error", "query failed")))
    result = observed[-1]
    if any(item["observed"] != result["observed"] for item in observed):
        result = outcome(case, "unavailable", reason="repeated runs disagreed on the observation")
    return {"outcome": result, "timing": sample_summary(records), "result_counts": result_counts}


def mark_comparable(case):
    answers = case["results"]
    native_query = answers.get("adw_native_query", {})
    gortex_query = answers.get("gortex_live_query", {})
    commands = []
    for query in (native_query, gortex_query):
        if query.get("outcome", {}).get("verdict") != "correct" or not query.get("result_counts"):
            return "insufficient matching direct query evidence"
        commands.append(query["timing"]["samples"][0]["command"])
    if case["kind"] in {"calls", "callers"} and (
        "callers" not in commands[1] or "incoming" not in commands[0]
    ):
        return "different traversal direction"
    if native_query["result_counts"] != gortex_query["result_counts"]:
        return "different returned counts"
    return "same anchored question and returned counts; resident index and saved load remain separate"


def run_workload(workload, binary, repetitions, scratch):
    name = workload["id"]
    checkout = scratch / "checkout"
    manifest = scratch / "files.json"
    selected, scope = prepare_checkout(workload, checkout, manifest)
    suffixes = {Path(path).suffix for path in selected}
    reports = [{**case, "results": {}} for case in workload["cases"]]
    stages = defaultdict(list)
    raw = imported = enriched = native = None
    export_coverage = {}
    for occurrence in range(repetitions):
        final = occurrence == repetitions - 1
        with tempfile.TemporaryDirectory(prefix="da-", dir=scratch) as temporary:
            working = Path(temporary)
            native_path = working / "native.json"
            if suffixes & LANGUAGE_SUFFIXES:
                sample, _ = measure([*CLI, "index-source", "--base-path", checkout, "--file-manifest", manifest,
                                     "--output", native_path])
                stages["adw_native_index"].append(sample)
                if sample["exit"] == 0 and native_path.is_file():
                    sample["output_bytes"] = native_path.stat().st_size
                if final and sample["exit"] == 0:
                    native = Projection(json_file(native_path))
            with gortex_daemon(binary, working) as (env, url, token, startup):
                stages["gortex_cold_daemon_ready"].append(startup)
                track, _ = measure([binary, "track", checkout, "--name", name, "--wait", "--wait-timeout", "60s"],
                                   env=env, cwd=working)
                stages["gortex_cold_track"].append(track)
                if track["exit"] != 0:
                    raise RuntimeError(f"{name}: Gortex track failed: {track['error']}")
                raw_path = working / "gortex.json"
                exported = export_graph(url, token, raw_path)
                stages["gortex_json_export"].append(exported)
                snapshot = working / "imported.json"
                enriched_path = working / "enriched.json"
                for mode, target, extra in (
                    ("adw_plain_import", snapshot, []),
                    ("adw_enriched_import", enriched_path,
                     ["--source-root", checkout, "--repo-prefix", name] if suffixes & NODE_SUFFIXES else None),
                ):
                    if extra is None:
                        continue
                    sample, _ = measure([*CLI, "import-gortex", raw_path, "--output", target, *extra])
                    stages[mode].append(sample)
                    if sample["exit"] == 0 and target.is_file():
                        sample["output_bytes"] = target.stat().st_size
                if not final:
                    continue
                export = json_file(raw_path)
                export_coverage = check_export(export)
                raw = Projection(export, name)
                if snapshot.is_file():
                    imported = Projection(json_file(snapshot), name)
                if enriched_path.is_file():
                    enriched = Projection(json_file(enriched_path), name)
                snapshots = [
                    ("adw_native", native, native_path), ("adw_imported", imported, snapshot),
                    ("adw_enriched", enriched, enriched_path),
                ]
                for case in reports:
                    answers = case["results"]
                    answers["gortex_export"] = assess_graph(
                        case, raw, "gortex", truncated=export_coverage["truncated"],
                    )
                    answers["gortex_live_query"] = measure_case(
                        case, raw, repetitions, "gortex", binary=binary, checkout=checkout, env=env, cwd=working,
                    )
                    for engine, graph, path in snapshots:
                        if graph is None:
                            unsupported = engine == "adw_native" and not suffixes & LANGUAGE_SUFFIXES or (
                                engine == "adw_enriched" and not suffixes & NODE_SUFFIXES
                            )
                            answers[engine] = outcome(
                                case, "unsupported" if unsupported else "unavailable",
                                reason="workload has no supported native files" if unsupported else "snapshot creation failed",
                            )
                            continue
                        capability = "gortex" if engine == "adw_imported" else engine
                        asked = measure_case(case, graph, repetitions, capability, snapshot=path)
                        if case["kind"] in {"path", "value_flow"}:
                            answers[engine] = asked["outcome"]
                        else:
                            answers[engine] = assess_graph(case, graph, capability, truncated=(
                                engine != "adw_native" and export_coverage["truncated"]
                            ))
                        answers[f"{engine}_query"] = asked
                    case["native_vs_gortex_query_scope"] = mark_comparable(case)
    coverage = {"gortex_export": export_coverage}
    for label, graph in [("gortex", raw), ("adw_native", native), ("adw_imported", imported), ("adw_enriched", enriched)]:
        if graph is not None:
            coverage[label] = graph.coverage(selected)
            if graph.graph.get("metadata"):
                coverage[label]["snapshot_metadata"] = graph.graph["metadata"]
    totals = defaultdict(Counter)
    for case in reports:
        for engine, result in case["results"].items():
            verdict = result.get("verdict", result.get("outcome", {}).get("verdict"))
            totals[engine][verdict] += 1
    failures = {key: sum(sample.get("exit") != 0 for sample in values) for key, values in stages.items()}
    return {"id": name, **scope, "coverage": coverage,
            "timings": {key: sample_summary(value) for key, value in stages.items()},
            "correctness_counts": totals, "failed_stage_samples": {k: v for k, v in failures.items() if v},
            "cases": reports}


def write_report(path, report):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False, dir=path.parent) as output:
            temporary = Path(output.name)
            json.dump(report, output, indent=2)
            output.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def aliases(left, right):
    return left.resolve() == right.resolve() or (left.exists() and right.exists() and left.samefile(right))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gortex", required=True, type=Path, help="Pinned Gortex executable")
    parser.add_argument("--cases", required=True, type=Path, help="Source-verified JSON case manifest")
    parser.add_argument("--output", required=True, type=Path, help="Benchmark JSON report")
    parser.add_argument("--repetitions", type=int, default=5)
    args = parser.parse_args(argv)
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    try:
        cases_path = args.cases.resolve()
        output = args.output.absolute()
        binary = str(args.gortex.resolve(strict=True))
        if aliases(output, cases_path) or aliases(output, Path(binary)):
            raise ValueError("benchmark output aliases an input")
        workloads = list(read_manifest(cases_path))
        for workload in workloads:
            if output.resolve().is_relative_to(workload["root"]) or aliases(output, workload["files"]):
                raise ValueError("benchmark output must be outside target checkouts and separate from input manifests")
        gortex_version = subprocess.check_output([binary, "version"], text=True, timeout=15,
                                                 env={"PATH": os.environ.get("PATH", os.defpath)}).strip()
        node = shutil.which("node")
        node_version = subprocess.check_output([node, "--version"], text=True, timeout=15).strip() if node else None
        report = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "case_manifest_sha256": hashlib.sha256(cases_path.read_bytes()).hexdigest(),
            "environment": {"platform": platform.platform(), "machine": platform.machine(),
                            "python": platform.python_version(), "node": node_version, "gortex": gortex_version},
            "repetitions": args.repetitions, "depth": DEPTH, "limit": LIMIT,
            "timing_boundaries": {
                "adw_native_index": "CLI startup, admitted-file index, validation and snapshot write",
                "gortex_cold_daemon_ready": "daemon start to first authenticated loopback response",
                "gortex_cold_track": "track startup, index in a fresh daemon store and wait for settled result",
                "gortex_json_export": "HTTP request through streamed graph export written to scratch disk",
                "adw_plain_import": "CLI startup, saved Gortex JSON import and atomic write",
                "adw_enriched_import": "plain import plus targeted Node source analysis and validation",
                "adw_*_query": "cold CLI invocation including saved snapshot load and response",
                "gortex_live_query": "new CLI request against a settled running index",
                "rss": "peak measured command RSS where available, excludes resident Gortex daemon",
                "coverage": "Public export totals come from a single-workload daemon. Difference lists retain parser scope.",
                "qualification": "Staged source preparation is excluded. Graph scopes and result counts differ.",
            },
            "workloads": [],
        }
        for workload in workloads:
            with tempfile.TemporaryDirectory(prefix="adw-graph-", dir="/tmp" if DARWIN else None) as directory:
                result = run_workload(workload, binary, args.repetitions, Path(directory).resolve())
            report["workloads"].append(result)
            print(f"{workload['id']}: measured {len(result['cases'])} cases", file=sys.stderr, flush=True)
        write_report(output, report)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Benchmark failed: {error}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
