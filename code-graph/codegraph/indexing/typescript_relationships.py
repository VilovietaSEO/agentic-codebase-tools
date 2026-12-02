"""Attach source-backed TypeScript and JavaScript relationships to a snapshot."""

import json
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

SCRIPT_SUFFIXES = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"}
SCANNER_COVERAGE_FIELDS = ("parsed_files", "syntax_error_files")
SOURCE_RELATIONSHIPS = {"imports", "imports_type", "calls", "calls_contract", "reads", "writes"}
SPAN_FIELDS = ("line", "column", "endLine", "endColumn")


def _script_language(path: str) -> str:
    return "typescript" if Path(path).suffix in {".ts", ".tsx", ".mts", ".cts"} else "javascript"


def _encoded_id(prefix: str, *parts) -> str:
    return f"{prefix}:" + json.dumps(parts, ensure_ascii=False, separators=(",", ":"))


def _site_key(site: dict) -> tuple:
    return (site["file"], *(site[key] for key in SPAN_FIELDS))


def _scanner_reply(stdout: str, source_files: dict[str, str], *, full_source: bool = False) -> dict:
    def fail(path, expected):
        raise ValueError(f"Scanner reply contract error at {path}: expected {expected}.")

    def require(value, path, value_type):
        if type(value) is not value_type:
            fail(path, {dict: "an object", list: "an array", str: "a string",
                        int: "an integer", bool: "a Boolean"}[value_type])
        return value

    def field(record, path, key, value_type, *, optional=False, minimum=None):
        value = record.get(key)
        if optional and value is None:
            return None
        value = require(value, f"{path}.{key}", value_type)
        if minimum is not None and value < minimum:
            fail(f"{path}.{key}", f"an integer of at least {minimum}")
        return value

    def rows(record, path, key):
        for index, item in enumerate(field(record, path, key, list)):
            item_path = f"{path}.{key}[{index}]"
            yield require(item, item_path, dict), item_path

    def submitted(filename, path):
        if filename not in source_files:
            fail(path, "a submitted source path")

    def location(record, path):
        submitted(field(record, path, "file", str), f"{path}.file")
        field(record, path, "line", int, minimum=1)
        field(record, path, "column", int, minimum=1)

    def span(record, path):
        location(record, path)
        end = (field(record, path, "endLine", int, minimum=1), field(record, path, "endColumn", int, minimum=1))
        if end <= (record["line"], record["column"]):
            fail(path, "end coordinates after the start")

    def owner(record, path):
        if field(record, path, "ownerName", str, optional=True):
            field(record, path, "ownerLine", int, minimum=1)
        if full_source and "ownerSite" in record:
            owner_site = field(record, path, "ownerSite", dict)
            span(owner_site, f"{path}.ownerSite")
            if owner_site["file"] != record["file"]:
                fail(f"{path}.ownerSite.file", "the enclosing source path")

    def target(record, path):
        site = field(record, path, "target", dict)
        site_path = f"{path}.target"
        location(site, site_path)
        return site, site_path

    def flow_anchor(record, path, key, *, require_end=True, optional=False):
        if optional and key not in record:
            return
        anchor = field(record, path, key, dict)
        anchor_path = f"{path}.{key}"
        if require_end or "endLine" in anchor or "endColumn" in anchor:
            span(anchor, anchor_path)
        else:
            location(anchor, anchor_path)
        field(anchor, anchor_path, "name", str, optional=key not in ("schema", "target"))
        field(anchor, anchor_path, "kind", str, optional=True)

    def validation(record, path):
        method = field(record, path, "method", str)
        if method in ("typeof", "guard"):
            field(record, path, "checked_type", str, optional=method == "guard")
            field(record, path, "predicate", str, optional=method == "typeof")
            flow_anchor(record, path, "rejected_branch")
        elif method in ("parse", "parseAsync"):
            flow_anchor(record, path, "schema", require_end=False)
        else:
            fail(f"{path}.method", "'typeof', 'guard', 'parse', or 'parseAsync'")

    def validate_flow_site(record, path, source_file):
        if "via" in record:
            for hop, hop_path in rows(record, path, "via"):
                flow_anchor(hop, hop_path, "site")
                flow_anchor(hop, hop_path, "target", require_end=False)
                if hop["site"]["file"] != source_file:
                    fail(f"{hop_path}.site.file", "the caller source path")
                source_file = hop["target"]["file"]
        flow_anchor(record, path, "site")
        if record["site"]["file"] != source_file:
            fail(f"{path}.site.file", "the enclosing callable source path")

    def validate_value_flow(callback, path, source_file):
        if "valueFlow" not in callback:
            return
        for event, event_path in rows(callback, path, "valueFlow"):
            kind = field(event, event_path, "kind", str)
            if kind not in ("source", "assignment", "property", "check", "consumer", "boundary"):
                fail(f"{event_path}.kind", "a supported value-flow event kind")
            origin = field(event, event_path, "origin", str)
            if origin not in ("request_json", "tool_parameter"):
                fail(f"{event_path}.origin", "a supported value origin")
            field(event, event_path, "flow_id", int, minimum=1)
            field(event, event_path, "binding", str)
            for index, member in enumerate(field(event, event_path, "property_path", list)):
                require(member, f"{event_path}.property_path[{index}]", str)
            validate_flow_site(event, event_path, source_file)
            if kind == "check":
                validation(event, event_path)
            elif kind == "consumer":
                operation = field(event, event_path, "operation", str)
                if operation not in ("call_argument", "return"):
                    fail(f"{event_path}.operation", "'call_argument' or 'return'")
                proof = field(event, event_path, "validation", dict)
                validation(proof, f"{event_path}.validation")
                validate_flow_site(proof, f"{event_path}.validation", source_file)
                flow_anchor(event, event_path, "target", require_end=False, optional=operation == "return")
            elif kind == "boundary":
                field(event, event_path, "reason", str)
                for key in ("operation", "method"):
                    field(event, event_path, key, str, optional=True)

    try:
        reply = json.loads(stdout)
    except json.JSONDecodeError as error:
        raise ValueError(f"Scanner reply contract error at reply: invalid JSON at line {error.lineno}, "
                         f"column {error.colno}.") from error
    require(reply, "reply", dict)
    coverage = field(reply, "reply", "coverage", dict)
    for key in SCANNER_COVERAGE_FIELDS:
        field(coverage, "reply.coverage", key, int, minimum=0)

    for launch, path in rows(reply, "reply", "launches"):
        (span if full_source else location)(launch, path)
        owner(launch, path)
        script = field(launch, path, "script", str)
        if "\0" in script or not Path(script).is_absolute():
            fail(f"{path}.script", "an absolute script path")
        field(launch, path, "interpreter", str)
        field(launch, path, "flow", dict)

    for schema, path in rows(reply, "reply", "schemas"):
        (span if full_source else location)(schema, path)
        schema_type = field(schema, path, "type", str)
        if schema_type == "derives_from":
            field(schema, path, "sourceName", str)
        elif schema_type == "validates_with":
            owner(schema, path)
        else:
            fail(f"{path}.type", "'derives_from' or 'validates_with'")
        site, site_path = target(schema, path)
        field(site, site_path, "name", str)
        field(schema, path, "attributes", dict)

    for registration, path in rows(reply, "reply", "entrypoints"):
        (span if full_source else location)(registration, path)
        owner(registration, path)
        for key in ("kind", "nameResolution"):
            field(registration, path, key, str)
        for key in ("name", "method"):
            field(registration, path, key, str, optional=True)
        field(registration, path, "callbackCount", int, optional=True, minimum=0)
        for callback, callback_path in rows(registration, path, "handlers"):
            role = field(callback, callback_path, "role", str)
            if role not in ("handler", "middleware"):
                fail(f"{callback_path}.role", "'handler' or 'middleware'")
            field(callback, callback_path, "index", int, minimum=0)
            site, site_path = target(callback, callback_path)
            field(site, site_path, "kind", str)
            field(site, site_path, "name", str, optional=True)
            if full_source:
                span(site, site_path)
            validate_value_flow(callback, callback_path, site["file"])
            for call, call_path in rows(callback, callback_path, "calls"):
                line = field(call, call_path, "line", int, minimum=1)
                column = field(call, call_path, "column", int, minimum=1)
                site, site_path = target(call, call_path)
                field(site, site_path, "name", str)
                field(site, site_path, "kind", str)
                field(site, site_path, "declaredContract", bool, optional=True)
                if "endLine" in call or "endColumn" in call:
                    end_line = field(call, call_path, "endLine", int, minimum=1)
                    end_column = field(call, call_path, "endColumn", int, minimum=1)
                    if (end_line, end_column) <= (line, column):
                        fail(call_path, "end coordinates after the call start")
        for schema, schema_path in rows(registration, path, "schemas"):
            field(schema, schema_path, "role", str)
            site, site_path = target(schema, schema_path)
            field(site, site_path, "kind", str)
            for key in ("name", "expressionKind"):
                field(site, site_path, key, str, optional=True)
    if full_source:
        facts_path = "reply.sourceFacts"
        facts = field(reply, "reply", "sourceFacts", dict)
        seen = set()
        for key, coverage_key in (("parsedFiles", "parsed_files"), ("syntaxErrorFiles", "syntax_error_files")):
            paths = field(facts, facts_path, key, list)
            if len(paths) != coverage[coverage_key]:
                fail(f"{facts_path}.{key}", f"{coverage[coverage_key]} source paths")
            for index, filename in enumerate(paths):
                path = f"{facts_path}.{key}[{index}]"
                submitted(require(filename, path, str), path)
                if filename in seen:
                    fail(path, "a source path with exactly one parse disposition")
                seen.add(filename)
        if seen != set(source_files):
            fail(facts_path, "one parse disposition per submitted path")

        parsed_files = set(facts["parsedFiles"])
        declaration_keys = set()
        for declaration, path in rows(facts, facts_path, "declarations"):
            span(declaration, path)
            if declaration["file"] not in parsed_files:
                fail(f"{path}.file", "a parsed source path")
            for key in ("name", "qualifiedName"):
                field(declaration, path, key, str)
            if field(declaration, path, "kind", str) not in ("function", "method"):
                fail(f"{path}.kind", "'function' or 'method'")
            key = _site_key(declaration)
            if key in declaration_keys:
                fail(path, "a declaration with a unique source span")
            declaration_keys.add(key)

        for relationship, path in rows(facts, facts_path, "relationships"):
            span(relationship, path)
            if relationship["file"] not in parsed_files:
                fail(f"{path}.file", "a parsed source path")
            kind = field(relationship, path, "type", str)
            if kind not in SOURCE_RELATIONSHIPS:
                fail(f"{path}.type", "a supported source relationship type")
            source = field(relationship, path, "source", dict, optional=True)
            if source is not None:
                span(source, f"{path}.source")
                if source["file"] != relationship["file"] or _site_key(source) not in declaration_keys:
                    fail(f"{path}.source", "an enclosing callable declaration")
            destination = field(relationship, path, "target", dict, optional=True)
            reason = field(relationship, path, "reason", str, optional=True)
            value = field(relationship, path, "value", str, optional=True)
            if reason and reason.strip() and destination is None:
                continue
            if reason is not None:
                fail(f"{path}.reason", "a nonempty reason for an unresolved destination")
            if kind in {"reads", "writes"} and value is not None and destination is None:
                continue
            if destination is None:
                fail(f"{path}.target", "a resolved destination or an unresolved reason")
            if kind in {"imports", "imports_type"}:
                if field(destination, f"{path}.target", "file", str) not in parsed_files:
                    fail(f"{path}.target.file", "a parsed source path")
            elif kind in {"calls", "calls_contract"}:
                span(destination, f"{path}.target")
                if _site_key(destination) not in declaration_keys:
                    fail(f"{path}.target", "a callable declaration")
            else:
                fail(f"{path}.target", "a literal resource path for this effect")
    return reply


def add_typescript_relationships(graph: dict, root: Path, prefix: str | None, *, full_source: bool = False) -> dict:
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f"Source root does not exist: {root}")
    prefixes = {node.get("repo_prefix") for node in graph["nodes"] if node.get("repo_prefix")}
    if prefix is None:
        if len(prefixes) > 1:
            raise ValueError("Pass --repo-prefix to choose a repository from this export.")
        prefix = next(iter(prefixes), "")
    elif prefixes and prefix not in prefixes:
        raise ValueError(f"Repository prefix is absent from this export: {prefix!r}")

    by_file = defaultdict(list)
    for node in graph["nodes"]:
        filename = node.get("file_path")
        if not isinstance(filename, str) or not filename:
            continue
        if node.get("repo_prefix") and node["repo_prefix"] != prefix:
            continue
        if prefix and not filename.startswith(f"{prefix}/"):
            continue
        by_file[filename.removeprefix(f"{prefix}/") if prefix else filename].append(node)

    source_files = {}
    language_coverage = defaultdict(lambda: dict(parsed_files=0, syntax_error_files=0, skipped_files=0, unresolved_sites=0))
    coverage = dict(indexed_files=0, submitted_files=0, parsed_files=0, syntax_error_files=0,
                    missing_files=0, outside_root_files=0, alias_files=0)
    for relative in by_file:
        if Path(relative).suffix not in SCRIPT_SUFFIXES:
            continue
        coverage["indexed_files"] += 1
        candidate = (root / relative).resolve()
        if not candidate.is_relative_to(root):
            coverage["outside_root_files"] += 1
        elif not candidate.is_file():
            coverage["missing_files"] += 1
        elif str(candidate) in source_files:
            coverage["alias_files"] += 1
        else:
            source_files[str(candidate)] = relative
            continue
        if full_source:
            language_coverage[_script_language(relative)]["skipped_files"] += 1
    coverage["submitted_files"] = len(source_files)

    if not source_files:
        if coverage["indexed_files"] and not full_source:
            raise ValueError("No indexed JavaScript or TypeScript files exist under the supplied source root.")
        return {"source_python_launch_count": 0, "source_zod_relationship_count": 0,
                "source_node_entrypoint_count": 0, "source_enrichment_coverage": coverage,
                **({"source_language_coverage": dict(language_coverage)} if full_source else {})}

    scanner = Path(__file__).with_suffix(".cjs")
    try:
        request = {"files": list(source_files)} if full_source else list(source_files)
        run = subprocess.run(["node", str(scanner)], input=json.dumps(request), text=True,
                             capture_output=True, timeout=120, check=True)
    except FileNotFoundError as error:
        raise ValueError("Source enrichment requires Node.js on PATH.") from error
    except subprocess.TimeoutExpired as error:
        raise ValueError("Source enrichment timed out while scanning the indexed source files.") from error
    except subprocess.CalledProcessError as error:
        if "Cannot find module 'typescript'" in error.stderr:
            raise ValueError("Source enrichment requires TypeScript. Install ADW's npm dependencies.") from error
        raise ValueError(f"Source enrichment failed: {error.stderr.strip()}") from error

    relationships = _scanner_reply(run.stdout, source_files, full_source=full_source)
    coverage.update({key: relationships["coverage"][key] for key in SCANNER_COVERAGE_FIELDS})
    launch_count = 0
    schema_count = 0
    entrypoint_count = 0
    nodes_by_id = {node["id"]: node for node in graph["nodes"]}
    nodes_by_site = {}

    def add_node(node: dict) -> dict:
        existing = nodes_by_id.get(node["id"])
        if existing is not None:
            return existing
        graph["nodes"].append(node)
        nodes_by_id[node["id"]] = node
        return node

    def source_anchor(site: dict) -> dict:
        return {"file_path": source_files[site["file"]], "line": site["line"], "column": site["column"],
                "end_line": site["endLine"], "end_column": site["endColumn"], "column_unit": "utf16_code_units"}

    def file_node(file: str) -> dict | None:
        return next((n for n in by_file[file] if n.get("kind") == "file"), None)

    def unresolved(site: dict, kind: str, reason: str, name: str | None = None) -> dict:
        anchor = source_anchor(site)
        language = _script_language(anchor["file_path"])
        language_coverage[language]["unresolved_sites"] += 1
        identifier = _encoded_id("adw-source-missing", kind, anchor["file_path"], *(site[key] for key in SPAN_FIELDS))
        return add_node({"id": identifier, "kind": "missing_endpoint", "type": "missing_endpoint",
                         "name": name or reason, "metadata": {"resolution_reason": reason}})

    def add_source_edge(kind: str, source: dict, target: dict, site: dict, attributes: dict,
                        *, origin: str = "adw_static_typescript") -> None:
        anchor = source_anchor(site)
        graph["edges"].append({
            "id": _encoded_id("adw-source-edge", kind, source["id"], target["id"],
                              anchor["file_path"], *(site[key] for key in SPAN_FIELDS)),
            "source": source["id"], "target": target["id"], "type": kind, **anchor,
            "origin": origin, "attributes": attributes,
        })

    if full_source:
        facts = relationships["sourceFacts"]
        for key, count in (("parsedFiles", "parsed_files"), ("syntaxErrorFiles", "syntax_error_files")):
            for filename in facts[key]:
                language_coverage[_script_language(source_files[filename])][count] += 1
        for site in facts["declarations"]:
            anchor = source_anchor(site)
            kind = site["kind"]
            filename = anchor["file_path"]
            node = add_node({
                "id": _encoded_id("adw-source-symbol", filename, kind, site["qualifiedName"],
                                  *(site[key] for key in SPAN_FIELDS)),
                "kind": kind, "type": kind, "name": site["name"], "qual_name": site["qualifiedName"],
                "file_path": filename, "start_line": anchor["line"], "start_column": anchor["column"],
                "end_line": anchor["end_line"], "end_column": anchor["end_column"],
                "column_unit": anchor["column_unit"], "language": _script_language(filename),
                "origin": "adw_static_typescript",
            })
            nodes_by_site[_site_key(site)] = node
            add_source_edge("contains", file_node(filename), node, site, {"evidence_kind": "declared"})
        for site in facts["relationships"]:
            kind = site["type"]
            owner = site.get("source")
            source = nodes_by_site[_site_key(owner)] if owner is not None else file_node(source_files[site["file"]])
            attrs = {"evidence_kind": "declared" if kind == "calls_contract" else "static_resolved"}
            if site.get("reason") is not None:
                target = unresolved(site, kind, site["reason"], site.get("value"))
                attrs.update(evidence_kind="static_inferred", resolution_reason=site["reason"])
            elif kind in {"reads", "writes"}:
                literal = site["value"]
                scope = "absolute" if Path(literal).is_absolute() else "runtime_cwd"
                target = add_node({"id": _encoded_id("file-resource", scope, literal), "kind": "file_resource",
                                   "type": "file_resource", "name": literal,
                                   "metadata": {"declared_path": literal, "path_scope": scope}})
                attrs.update(declared_path=literal, path_scope=scope)
            elif kind in {"imports", "imports_type"}:
                target = file_node(source_files[site["target"]["file"]])
            else:
                target = nodes_by_site[_site_key(site["target"])]
            if kind in {"imports", "imports_type"} and "value" in site:
                attrs["module_specifier"] = site["value"]
            add_source_edge(kind, source, target, site, attrs)

    def enclosing_node(site: dict) -> dict | None:
        if full_source:
            if "ownerSite" in site:
                return nodes_by_site.get(_site_key(site["ownerSite"]))
            return file_node(source_files[site["file"]])
        candidates = by_file[source_files[site["file"]]]
        symbol = next((n for n in candidates if site.get("ownerName") and n.get("name") == site["ownerName"]
                       and n.get("start_line") == site["ownerLine"] and n.get("kind") in {"function", "method"}), None)
        return symbol or next((n for n in candidates if n.get("kind") == "file"), None)

    def source_declaration(site: dict, name: str, kind: str, producer: str) -> dict:
        if full_source and "endLine" in site:
            known = nodes_by_site.get(_site_key(site))
            if known is not None and kind in {"function", "method"}:
                return known
        relative = source_files[site["file"]]
        matches = [node for node in by_file[relative] if node.get("kind") == kind and node.get("name") == name
                   and node.get("start_line") == site["line"]
                   and (not full_source or node.get("start_column") == site["column"])]
        if len(matches) == 1:
            return matches[0]
        filename = f"{prefix}/{relative}" if prefix else relative
        node_id = f"adw-{producer}:{filename}:{site['line']}:{site['column']}:{name}"
        has_span = full_source and "endLine" in site
        if has_span:
            node_id = _encoded_id(f"adw-{producer}", filename, kind, name, *(site[key] for key in SPAN_FIELDS))
        node = nodes_by_id.get(node_id)
        if node is None:
            language = _script_language(relative)
            node = {"id": node_id, "kind": kind, "type": kind, "name": name, "file_path": filename,
                    "start_line": site["line"], "start_column": site["column"], "language": language,
                    "origin": f"adw_static_{producer.replace('-', '_')}"}
            if has_span:
                node.update(end_line=site["endLine"], end_column=site["endColumn"], column_unit="utf16_code_units")
            graph["nodes"].append(node)
            by_file[relative].append(node)
            nodes_by_id[node_id] = node
        return node

    for launch in relationships["launches"]:
        caller = enclosing_node(launch)
        if caller is None:
            continue
        script = Path(launch["script"]).resolve()
        attributes = {"kind": "python_subprocess", "interpreter": launch["interpreter"]}
        if launch["flow"]:
            attributes["value_flow"] = launch["flow"]
        if full_source:
            target = file_node(script.relative_to(root).as_posix()) if script.is_relative_to(root) else None
            if target is None:
                reason = "unadmitted_script" if script.is_relative_to(root) else "script_outside_root"
                target = unresolved(launch, "spawns", reason)
                attributes.update(evidence_kind="static_inferred", resolution_reason=reason)
            else:
                attributes["evidence_kind"] = "static_resolved"
                launch_count += 1
            add_source_edge("spawns", caller, target, launch, attributes, origin="adw_static_subprocess")
            continue
        if not script.is_relative_to(root) or not script.is_file():
            continue
        relative = script.relative_to(root).as_posix()
        target_name = f"{prefix}/{relative}" if prefix else relative
        target = next((n for n in by_file[relative] if n.get("kind") == "file"), None)
        if target is None:
            existing = nodes_by_id.get(target_name)
            if existing is not None and existing["type"] != "missing_endpoint":
                continue
            target = existing if existing is not None else {"id": target_name}
            target.update(type="file", kind="file", file_path=target_name, name=script.name,
                          language="python", repo_prefix=prefix, origin="adw_static_subprocess")
            if existing is None:
                graph["nodes"].append(target)
                nodes_by_id[target_name] = target
            by_file[relative].append(target)
        graph["edges"].append({
            "id": f"adw-launch:{caller['id']}:{launch['line']}:{launch['column']}",
            "source": caller["id"], "target": target["id"], "type": "spawns",
            "origin": "adw_static_subprocess", "file_path": caller["file_path"],
            "line": launch["line"], "column": launch["column"],
            "attributes": attributes,
        })
        launch_count += 1

    for site in relationships["schemas"]:
        if site["type"] == "derives_from":
            source = source_declaration(site, site["sourceName"], "type", "zod")
        else:
            source = enclosing_node(site)
        if source is None:
            continue
        declaration = site["target"]
        target = source_declaration(declaration, declaration["name"], "variable", "zod")
        if full_source:
            add_source_edge(site["type"], source, target, site,
                            {**site["attributes"], "evidence_kind": "static_resolved"}, origin="adw_static_zod")
            schema_count += 1
            continue
        graph["edges"].append({
            "id": f"adw-zod-edge:{source['id']}:{site['line']}:{site['column']}",
            "source": source["id"], "target": target["id"], "type": site["type"],
            "origin": "adw_static_zod", "file_path": source["file_path"],
            "line": site["line"], "column": site["column"], "attributes": site["attributes"],
        })
        schema_count += 1

    def normalize_flow_anchor(site: dict) -> dict:
        relative = source_files[site["file"]]
        anchor = {"file_path": f"{prefix}/{relative}" if prefix else relative,
                  "line": site["line"], "column": site["column"], "column_unit": "utf16_code_units"}
        for source_key, target_key in (("endLine", "end_line"), ("endColumn", "end_column"), ("name", "name"),
                                       ("kind", "kind")):
            if source_key in site:
                anchor[target_key] = site[source_key]
        return anchor

    def normalize_flow_check(record: dict) -> dict:
        detail = {"method": record["method"], "site": normalize_flow_anchor(record["site"])}
        if record["method"] in ("typeof", "guard"):
            detail.update({key: record[key] for key in ("checked_type", "predicate") if key in record})
            detail["rejected_branch"] = normalize_flow_anchor(record["rejected_branch"])
        else:
            detail["schema"] = normalize_flow_anchor(record["schema"])
        normalize_flow_via(record, detail)
        return detail

    def normalize_flow_via(record: dict, normalized: dict) -> None:
        if record.get("via"):
            normalized["via"] = [
                {key: normalize_flow_anchor(hop[key]) for key in ("site", "target")}
                for hop in record["via"]
            ]

    def normalize_flow_record(record: dict) -> dict:
        event = {key: record[key] for key in ("kind", "flow_id", "origin", "binding", "property_path")}
        event["site"] = normalize_flow_anchor(record["site"])
        normalize_flow_via(record, event)
        kind = record["kind"]
        if kind == "check":
            event.update(normalize_flow_check(record))
        elif kind == "consumer":
            event["operation"] = record["operation"]
            event["validation"] = normalize_flow_check(record["validation"])
            if record["operation"] == "call_argument":
                event["target"] = normalize_flow_anchor(record["target"])
        elif kind == "boundary":
            event.update({key: record[key] for key in ("reason", "method", "operation") if key in record})
        return event

    for registration in relationships["entrypoints"]:
        registrar = enclosing_node(registration)
        if registrar is None:
            continue
        kind = registration["kind"]
        name = registration.get("name")
        method = registration.get("method")
        if method:
            title = f"{method} {name if name is not None else '[dynamic path]'}"
        else:
            title = name if name is not None else "[dynamic tool name]"
        entry = source_declaration(registration, title, kind, "node-entrypoint")
        entry["metadata"] = {
            "name_resolution": registration["nameResolution"],
            "callback_count": registration.get("callbackCount"),
            "resolved_callback_count": len(registration["handlers"]),
        }
        if method:
            entry["metadata"].update(method=method, path_scope="router_relative", declared_path=name)
        elif kind == "scheduled_job":
            entry["metadata"]["declared_schedule"] = name
        evidence = {"origin": "adw_static_node_entrypoint", "file_path": entry["file_path"],
                    "line": registration["line"], "column": registration["column"]}
        if full_source:
            evidence.update(source_anchor(registration))
        graph["edges"].append({**evidence, "id": f"{entry['id']}:registration", "source": registrar["id"],
                               "target": entry["id"], "type": "registers",
                               **({"attributes": {"evidence_kind": "declared"}} if full_source else {})})
        for callback in registration["handlers"]:
            site = callback["target"]
            target_name = site.get("name") or f"{title} {callback['role']} {callback['index'] + 1}"
            target = source_declaration(site, target_name, site["kind"], "node-entrypoint")
            if callback.get("valueFlow"):
                stored_flow = target.setdefault("metadata", {}).setdefault("value_flow", [])
                if isinstance(stored_flow, list) and not any(
                    isinstance(row, dict) and row.get("entrypoint") == entry["id"] for row in stored_flow
                ):
                    stored_flow.extend({**normalize_flow_record(row), "entrypoint": entry["id"],
                                        "evidence_kind": "static_inferred"}
                                       for row in callback["valueFlow"])
            graph["edges"].append({
                **evidence, "id": f"{entry['id']}:callback:{callback['index']}", "source": entry["id"],
                "target": target["id"], "type": "dispatches_to" if callback["role"] == "handler" else "uses_middleware",
                "attributes": {"callback_index": callback["index"],
                               **({"evidence_kind": "static_resolved"} if full_source else {})},
            })
            calls = callback["calls"]
            calls_by_start = Counter((call["line"], call["column"]) for call in calls)
            for ordinal, call in enumerate(calls, 1):
                callee_site = call["target"]
                callee = source_declaration(callee_site, callee_site["name"], callee_site["kind"], "node-entrypoint")
                line, column = call["line"], call["column"]
                edge = {
                    **evidence, "id": f"{entry['id']}:callback:{callback['index']}:{line}:{column}",
                    "source": target["id"], "target": callee["id"], "line": line, "column": column,
                    "type": "calls_contract" if callee_site.get("declaredContract") else "calls",
                }
                if "endLine" in call:
                    edge.update(end_line=call["endLine"], end_column=call["endColumn"])
                # Chained calls can share a start. Use the end, or reply order for legacy calls without an end.
                if calls_by_start[line, column] > 1:
                    edge["id"] += (f":{call['endLine']}:{call['endColumn']}" if "endLine" in call
                                   else f":legacy:{ordinal}")
                graph["edges"].append(edge)
        for schema in registration["schemas"]:
            site = schema["target"]
            target_name = site.get("name") or f"{title} {schema['role']}"
            target = source_declaration(site, target_name, site["kind"], "node-entrypoint")
            graph["edges"].append({
                **evidence, "id": f"{entry['id']}:{schema['role']}", "source": entry["id"], "target": target["id"],
                "type": "declares_schema", "attributes": {"role": schema["role"], "expression_kind": site.get("expressionKind"),
                                                          **({"evidence_kind": "declared"} if full_source else {})},
            })
        entrypoint_count += 1

    return {"source_python_launch_count": launch_count, "source_zod_relationship_count": schema_count,
            "source_node_entrypoint_count": entrypoint_count, "source_enrichment_coverage": coverage,
            **({"source_language_coverage": dict(language_coverage)} if full_source else {})}
