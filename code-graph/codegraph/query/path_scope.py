"""Select graph nodes by repository-relative evidence paths."""

from pathlib import PurePosixPath


def source_path(node: dict) -> str:
    return node.get("file_path") or node["id"]


def graph_directories(nodes) -> set[str]:
    directories = set()
    for node in nodes:
        path = PurePosixPath(source_path(node))
        if path.is_absolute() or ".." in path.parts:
            continue
        directories.update(str(parent) for parent in path.parents if parent.parts)
    return directories


def resolve_directory(nodes, identifier: str) -> str:
    path = PurePosixPath(identifier)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError(f"Expected a repository-relative directory, received {identifier!r}")
    directories = graph_directories(nodes)
    if str(path) in directories:
        return str(path)
    matches = sorted(item for item in directories if PurePosixPath(item).name == str(path))
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise ValueError(f"Ambiguous directory {identifier!r}: {', '.join(matches)}")
    raise ValueError(f"Feature not found: {identifier}")
