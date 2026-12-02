"""Validate workflow declarations embedded in saved snapshots."""

from dataclasses import dataclass, field, fields


@dataclass
class WorkflowChain:
    description: str
    frontend_file: str = ""
    frontend_function: str = ""
    backend_endpoint: str = ""
    backend_file: str = ""
    backend_handler: str = ""
    command_file: str = ""
    agents_spawned: list[str] = field(default_factory=list)
    skills_used: list[str] = field(default_factory=list)
    scripts_referenced: list[str] = field(default_factory=list)
    hook_scripts: list[str] = field(default_factory=list)
    collections_read: list[str] = field(default_factory=list)
    collections_written: list[str] = field(default_factory=list)
    expected_duration_mins: int = 10

    @classmethod
    def parse(cls, workflow_id: str, record: object, *, source: str) -> "WorkflowChain":
        context = f"{source}: workflow {workflow_id!r}"
        if not isinstance(workflow_id, str) or not workflow_id.strip():
            raise ValueError(f"{context}: workflow name must be a non-empty string")
        if not isinstance(record, dict):
            raise ValueError(f"{context}: expected a workflow record object")
        if "description" not in record:
            raise ValueError(f"{context}: description is required")

        values = {}
        for item in fields(cls):
            if item.name not in record:
                continue
            value = record[item.name]
            if item.type is str and not isinstance(value, str):
                raise ValueError(f"{context}: {item.name} must be a string")
            if item.type is int and type(value) is not int:
                raise ValueError(f"{context}: {item.name} must be an integer")
            if item.type == list[str]:
                if not isinstance(value, (list, tuple)) or any(not isinstance(entry, str) for entry in value):
                    raise ValueError(f"{context}: {item.name} must be a list or tuple of strings")
                value = list(value)
            values[item.name] = value
        return cls(**values)
