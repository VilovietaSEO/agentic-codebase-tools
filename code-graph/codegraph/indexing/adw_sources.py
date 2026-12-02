"""Index declared relationships in an ADW checkout."""

import json
import re
from pathlib import Path

def _optional_string(record: dict, field: str, location: str) -> str | None:
    value = record.get(field)
    if value is not None and not isinstance(value, str):
        raise ValueError(f"{location}.{field} must be a string or null")
    return value


def _manifest_tasks(payload: object, path: str) -> list[tuple[str, str | None, list[str]]]:
    tasks = []

    def read_tasks(rows: object, location: str, phase_role: str | None = None) -> None:
        if not isinstance(rows, list):
            raise ValueError(f"{location} must be an array")
        for index, row in enumerate(rows):
            row_location = f"{location}[{index}]"
            if not isinstance(row, dict):
                raise ValueError(f"{row_location} must be an object")
            task_id = _optional_string(row, "taskId", row_location)
            alternate_id = _optional_string(row, "id", row_location)
            identifier = task_id or alternate_id
            if identifier:
                row_location = f"{row_location} (task {identifier!r})"
            primary_role = _optional_string(row, "agentRole", row_location) if "agentRole" in row else phase_role
            alternate_role = _optional_string(row, "role", row_location)
            dependencies = {}
            for field in ("dependsOn", "dependencies"):
                value = row.get(field)
                if value is not None and (
                    not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value)
                ):
                    raise ValueError(f"{row_location}.{field} must be an array of non-empty strings or null")
                dependencies[field] = value
            if identifier:
                tasks.append((identifier, primary_role or alternate_role,
                              dependencies["dependsOn"] or dependencies["dependencies"] or []))

    if isinstance(payload, list):
        read_tasks(payload, f"{path}: tasks")
    elif isinstance(payload, dict):
        read_tasks(payload.get("stages", []), f"{path}: stages")
        phases = payload.get("phases", [])
        if not isinstance(phases, list):
            raise ValueError(f"{path}: phases must be an array")
        for index, phase in enumerate(phases):
            location = f"{path}: phases[{index}]"
            if not isinstance(phase, dict):
                raise ValueError(f"{location} must be an object")
            phase_role = _optional_string(phase, "agentRole", location)
            read_tasks(phase.get("tasks", []), f"{location}.tasks", phase_role)
    else:
        raise ValueError(f"Unsupported ADW manifest shape: {path}")
    return tasks


def declaration_inputs(root: Path) -> tuple[Path, ...]:
    contracts = root / ".agents/contracts"
    if not contracts.is_dir():
        return ()
    files = [*contracts.glob("*.manifest.json"), *root.glob(".codex/agents/*.toml"),
             root / ".codex/hooks.json", root / ".codex/config.toml", root / "package.json"]
    return tuple(sorted(path for path in files if path.is_file() and path.resolve().is_relative_to(root)))


def scan_adw(root: Path, inputs: tuple[Path, ...]) -> tuple[list[dict], list[dict]]:
    nodes = {}
    edges = []

    def add(path, kind="file", **metadata):
        candidate = root / path
        if '..' in Path(path).parts or not candidate.is_file() or not candidate.resolve().is_relative_to(root):
            return None
        nodes.setdefault(path, {"id": path, "kind": kind, "type": kind, "file_path": path, "metadata": metadata})
        return path

    def link(source, target, kind, relationship):
        if source and target:
            edges.append({"source": source, "target": target, "type": kind, "context": relationship})

    if not inputs:
        return [], []

    roles = {}
    for file in inputs:
        if file.parent != root / ".codex/agents":
            continue
        content = file.read_text(encoding="utf-8")
        name = re.search(r'^name\s*=\s*"([^"\r\n]+)"', content, re.MULTILINE)
        if not name:
            continue
        registration = add(file.relative_to(root).as_posix(), "agent", name=name[1])
        roles[name[1]] = registration
        for resource in re.findall(r"\.agents/skills/[\w/.-]+\.md", content):
            link(registration, add(resource), "depends_on", "worker_directions")

    for config in filter(None, [add(".codex/hooks.json"), add(".codex/config.toml")]):
        content = (root / config).read_text(encoding="utf-8")
        for hook in dict.fromkeys(re.findall(r"\.codex/hooks/[\w.-]+\.ts", content)):
            link(config, add(hook, "hook"), "triggers", "configured_hook")

    package = add("package.json")
    if package:
        payload = json.loads((root / package).read_text(encoding="utf-8"))
        scripts = payload.get("scripts") if isinstance(payload, dict) else None
        for name, command in scripts.items() if isinstance(scripts, dict) else ():
            if not isinstance(command, str):
                continue
            for script in dict.fromkeys(re.findall(r"\.agents/scripts/[\w.-]+\.ts", command)):
                link(package, add(script, "script"), "calls", "npm_script:" + name)

    for file in inputs:
        if file.parent != root / ".agents/contracts":
            continue
        path = file.relative_to(root).as_posix()
        try:
            payload = json.loads(file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise ValueError(f"{path}: {error}") from error
        tasks = _manifest_tasks(payload, path)
        manifest = add(path)
        if not manifest:
            continue
        name = file.name.removesuffix(".manifest.json")
        skill = add(f".agents/skills/{name}/SKILL.md", "skill", name=name)
        link(skill, manifest, "depends_on", "workflow_manifest")
        identifiers = {}
        for identifier, role, _ in tasks:
            node_id = f"adw:{name}:{identifier}"
            identifiers[identifier] = node_id
            nodes[node_id] = {
                "id": node_id, "kind": "task", "type": "task", "file_path": path,
                "metadata": {"name": identifier, "role": role},
            }
            link(manifest, node_id, "contains", "manifest_task")
            link(node_id, roles.get(role), "depends_on", "assigned_role")
        for identifier, _, dependencies in tasks:
            source = identifiers[identifier]
            for dependency in dependencies:
                link(source, identifiers.get(dependency), "depends_on", "declared_prerequisite")

    return list(nodes.values()), edges
