"""Extract the Python source facts consumed by the native graph builder."""

import ast
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class Import:
    module: str
    names: list[str]
    line: int
    is_from: bool = False


@dataclass
class Call:
    name: str
    line: int


@dataclass
class CollectionOperation:
    collection: str
    operation: str
    line: int
    function: str | None = None
    function_line: int | None = None


@dataclass
class Route:
    method: str
    path: str
    handler: str
    line: int
    handler_line: int | None = None


@dataclass
class PythonFacts:
    imports: list[Import] = field(default_factory=list)
    function_calls: list[Call] = field(default_factory=list)
    db_operations: list[CollectionOperation] = field(default_factory=list)
    routes: list[Route] = field(default_factory=list)


DB_OPERATIONS = {
    "find",
    "find_one",
    "insert_one",
    "insert_many",
    "update_one",
    "update_many",
    "delete_one",
    "delete_many",
    "aggregate",
    "count_documents",
    "replace_one",
    "bulk_write",
}

class PythonFactVisitor(ast.NodeVisitor):
    def __init__(self):
        self.facts = PythonFacts()
        self.module_functions: set[ast.AST] = set()
        self.function: tuple[str, int] | None = None

    def visit_Module(self, node: ast.Module) -> None:
        functions = [entry for entry in node.body if isinstance(entry, (ast.FunctionDef, ast.AsyncFunctionDef))]
        counts = Counter(entry.name for entry in functions)
        self.module_functions = {entry for entry in functions if counts[entry.name] == 1}
        self.generic_visit(node)

    def _get_call_chain(self, node: ast.AST) -> str:
        """
        Extract the full call chain from a Call node.

        Examples:
            db.users.find_one() -> "db.users.find_one"
            cache.get() -> "cache.get"
            client.chat.completions.create() -> "client.chat.completions.create"

        Args:
            node: AST node to extract call chain from

        Returns:
            Dotted string representation of the call chain
        """
        parts = []

        def extract(n: ast.AST) -> None:
            if isinstance(n, ast.Name):
                parts.append(n.id)
            elif isinstance(n, ast.Attribute):
                extract(n.value)
                parts.append(n.attr)
            elif isinstance(n, ast.Call):
                extract(n.func)
            elif isinstance(n, ast.Subscript):
                extract(n.value)
                # Handle subscript like obj["key"]
                if isinstance(n.slice, ast.Constant):
                    parts.append(f"[{n.slice.value!r}]")

        if isinstance(node, ast.Call):
            extract(node.func)
        else:
            extract(node)

        return ".".join(parts)

    def _extract_string_value(self, node: ast.AST) -> tuple[str, bool]:
        """
        Extract string value from an AST node.

        Args:
            node: AST node that might contain a string

        Returns:
            Tuple of (string_value, is_dynamic)
            is_dynamic is True for f-strings, concatenations, or variables
        """
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value, False
        elif isinstance(node, ast.JoinedStr):
            # f-string - extract literal parts
            parts = []
            for value in node.values:
                if isinstance(value, ast.Constant):
                    parts.append(str(value.value))
                elif isinstance(value, ast.FormattedValue):
                    parts.append("{...}")  # Placeholder for dynamic part
            return "".join(parts), True
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            # String concatenation
            left_val, left_dyn = self._extract_string_value(node.left)
            right_val, right_dyn = self._extract_string_value(node.right)
            return left_val + right_val, left_dyn or right_dyn
        elif isinstance(node, ast.Name):
            return f"${{{node.id}}}", True  # Variable reference
        return "", True

    def _extract_arg_value(self, node: ast.AST) -> str:
        """
        Extract a string representation of an argument value.

        Args:
            node: AST node representing an argument

        Returns:
            String representation of the argument
        """
        if isinstance(node, ast.Constant):
            return repr(node.value)
        elif isinstance(node, ast.Name):
            return f"${{{node.id}}}"
        elif isinstance(node, ast.JoinedStr):
            val, _ = self._extract_string_value(node)
            return f'f"{val}"'
        elif isinstance(node, ast.Dict):
            return "{...}"
        elif isinstance(node, ast.List):
            return "[...]"
        elif isinstance(node, ast.Call):
            return f"{self._get_call_chain(node)}(...)"
        else:
            return "<expr>"

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.facts.imports.append(Import(alias.name, [alias.name.split(".")[-1]], node.lineno))

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = "." * node.level + (node.module or "")
        self.facts.imports.append(Import(module, [alias.name for alias in node.names], node.lineno, is_from=True))

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not decorator.args:
                continue
            name = self._get_call_chain(decorator.func)
            route = re.fullmatch(r"(router|app)\.(get|post|put|delete|patch)", name, re.I)
            if route:
                path = self._extract_arg_value(decorator.args[0]).strip("'\"")
                handler_line = node.lineno if node in self.module_functions else None
                self.facts.routes.append(Route(route[2].upper(), path, node.name, decorator.lineno, handler_line))
        previous = self.function
        for field, value in ast.iter_fields(node):
            if field == "body":
                self.function = (node.name, node.lineno) if node in self.module_functions else None
                for statement in value:
                    self.visit(statement)
                self.function = previous
            elif isinstance(value, ast.AST):
                self.visit(value)
            elif isinstance(value, list):
                for entry in value:
                    if isinstance(entry, ast.AST):
                        self.visit(entry)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node: ast.Lambda) -> None:
        previous, self.function = self.function, None
        self.generic_visit(node)
        self.function = previous

    def visit_Call(self, node: ast.Call) -> None:
        name = self._get_call_chain(node)
        self.facts.function_calls.append(Call(name, node.lineno))
        parts = name.split(".")
        if len(parts) >= 2 and parts[-1] in DB_OPERATIONS:
            collection = "unknown"
            if len(parts) >= 3 and parts[0] in ("db", "database", "mongo"):
                collection = parts[1]
            elif len(parts) == 2:
                collection = parts[0]
            if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Subscript):
                subscript = node.func.value.slice
                if isinstance(subscript, ast.Constant):
                    collection = str(subscript.value)
            function, function_line = self.function or (None, None)
            self.facts.db_operations.append(CollectionOperation(collection, parts[-1], node.lineno, function, function_line))
        self.generic_visit(node)


def parse_python_file(file_path: Path, *, encoding: str | None = None) -> ast.Module:
    source = file_path.read_bytes() if encoding is None else file_path.read_text(encoding=encoding)
    return ast.parse(source, filename=str(file_path))


def analyze_file(file_path: Path) -> PythonFacts:
    visitor = PythonFactVisitor()
    try:
        visitor.visit(parse_python_file(file_path, encoding="utf-8"))
    except (UnicodeError, SyntaxError, RecursionError) as error:
        logger.warning("Could not fully analyze %s: %s", file_path, error)
    return visitor.facts
