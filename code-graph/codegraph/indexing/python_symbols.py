"""Index source-backed Python declarations, calls, and entrypoints."""

import ast
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .python_ast import parse_python_file


CALLABLES = (ast.FunctionDef, ast.AsyncFunctionDef)
DEFINITIONS = (*CALLABLES, ast.ClassDef)
ROUTE_METHODS = {"get", "post", "put", "delete", "patch", "head", "options", "trace"}
FILE_OPERATIONS = {"read_text": "reads", "write_text": "writes"}


def _record_id(namespace: str, *identity: object) -> str:
    digest = hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()
    return f"adw-python-{namespace}:{digest[:32]}"


def _span(node: ast.AST) -> tuple[int, int, int, int]:
    return (node.lineno, node.col_offset + 1, node.end_lineno, node.end_col_offset + 1)


def _string(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _name_parts(node: ast.AST) -> tuple[str, ...]:
    attributes = []
    while isinstance(node, ast.Attribute):
        attributes.append(node.attr)
        node = node.value
    return (node.id, *reversed(attributes)) if isinstance(node, ast.Name) else ()


@dataclass(frozen=True)
class ImportBinding:
    module: tuple[str, ...]
    member: str | None = None
    unaliased: bool = False
    relative: bool = False

    def reference(self, attributes: tuple[str, ...]):
        if self.member is not None:
            return self.module, (self.member, *attributes)
        if self.unaliased:
            module_tail = self.module[1:]
            if attributes[:len(module_tail)] != module_tail:
                return None
            attributes = attributes[len(module_tail):]
        return self.module, attributes


def _imports(node: ast.Import | ast.ImportFrom, package: tuple[str, ...]):
    if isinstance(node, ast.Import):
        for alias in node.names:
            parts = tuple(alias.name.split("."))
            yield alias, alias.asname or parts[0], ImportBinding(parts, unaliased=alias.asname is None)
        return
    module = tuple(node.module.split(".")) if node.module else ()
    if node.level:
        if node.level > len(package):
            return
        module = (*package[:len(package) - node.level + 1], *module)
    for alias in node.names:
        yield alias, alias.asname or alias.name, ImportBinding(module, alias.name, relative=bool(node.level))


@dataclass
class Binding:
    site: ast.AST
    value: ast.AST | ImportBinding


@dataclass
class Scope:
    owner: str
    qualified: str
    file: str
    package: tuple[str, ...]
    parent: "Scope | None"
    syntax: ast.AST
    bindings: dict[str, Binding | None] = field(default_factory=dict)
    definitions: list[ast.AST] = field(default_factory=list)
    imports: list[tuple[ast.alias, ImportBinding]] = field(default_factory=list)
    calls: list[ast.Call] = field(default_factory=list)
    comprehension_calls: list[ast.Call] = field(default_factory=list)
    guards: list[ast.If] = field(default_factory=list)
    wildcard_import: bool = False

    def bind(self, name: str, value: Binding | None = None) -> None:
        self.bindings[name] = None if name in self.bindings else value


class _ScanScope(ast.NodeVisitor):
    """Collect local binding candidates and evidence without walking child scopes."""

    def __init__(self, scope: Scope):
        self.scope = scope
        for statement in scope.syntax.body:
            self.statement = statement
            self.visit(statement)

    def visit_FunctionDef(self, node):
        self._definition(node)
        for item in (*node.decorator_list, *node.args.defaults, *node.args.kw_defaults):
            if item is not None:
                self.visit(item)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        self._definition(node)
        for item in (*node.decorator_list, *node.bases, *node.keywords):
            self.visit(item)

    def _definition(self, node):
        self.scope.definitions.append(node)
        self.scope.bind(node.name, Binding(node, node) if node is self.statement else None)

    def visit_Import(self, node):
        rows = list(_imports(node, self.scope.package))
        if not rows:
            for alias in node.names:
                self.scope.bind(alias.asname or alias.name)
        for alias, name, imported in rows:
            if name == "*":
                self.scope.wildcard_import = True
                continue
            self.scope.bind(name, Binding(node, imported) if node is self.statement else None)
            self.scope.imports.append((alias, imported))

    visit_ImportFrom = visit_Import

    def visit_Assign(self, node):
        if node is self.statement and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            self.scope.bind(node.targets[0].id, Binding(node, node.value))
            self.visit(node.value)
        else:
            self.generic_visit(node)

    def visit_AnnAssign(self, node):
        if node is self.statement and isinstance(node.target, ast.Name) and node.value is not None:
            self.scope.bind(node.target.id, Binding(node, node.value))
            self.visit(node.value)
        else:
            self.generic_visit(node)

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.scope.bind(node.id)

    def visit_Attribute(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            parts = _name_parts(node)
            if parts:
                scope = self.scope
                while scope.parent is not None and parts[0] not in scope.bindings:
                    scope = scope.parent
                scope.bind(parts[0])
        self.generic_visit(node)

    def visit_Global(self, node):
        for name in node.names:
            self.scope.bind(name)
            outer = self.scope.parent
            if outer is not None:
                while outer.parent is not None:
                    outer = outer.parent
                outer.bind(name)

    def visit_Nonlocal(self, node):
        for name in node.names:
            self.scope.bind(name)
            outer = self.scope.parent
            while outer is not None and outer.parent is not None:
                if name in outer.bindings:
                    outer.bind(name)
                    break
                outer = outer.parent

    def visit_ExceptHandler(self, node):
        if node.name is not None:
            self.scope.bind(node.name)
        self.generic_visit(node)

    def visit_MatchAs(self, node):
        if node.name is not None:
            self.scope.bind(node.name)
        self.generic_visit(node)

    visit_MatchStar = visit_MatchAs

    def visit_MatchMapping(self, node):
        if node.rest is not None:
            self.scope.bind(node.rest)
        self.generic_visit(node)

    def visit_If(self, node):
        if node is self.statement and isinstance(self.scope.syntax, ast.Module) and _main_guard(node.test):
            self.scope.guards.append(node)
        self.generic_visit(node)

    def visit_Call(self, node):
        self.scope.calls.append(node)
        self.generic_visit(node)

    def visit_Lambda(self, node):
        # Its body is a separate callable scope. Only defaults run in this scope.
        for item in (*node.args.defaults, *node.args.kw_defaults):
            if item is not None:
                self.visit(item)

    def visit_ListComp(self, node):
        # Comprehensions have another scope. Walk named expressions that may bind
        # an outer name and account for calls without guessing their lexical target.
        for child in ast.walk(node):
            if isinstance(child, ast.NamedExpr) and isinstance(child.target, ast.Name):
                self.scope.bind(child.target.id)
            elif isinstance(child, ast.Call):
                self.scope.comprehension_calls.append(child)

    visit_SetComp = visit_DictComp = visit_GeneratorExp = visit_ListComp


def _main_guard(test: ast.AST) -> bool:
    return (
        isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)
        and ((isinstance(test.left, ast.Name) and test.left.id == "__name__"
              and _string(test.comparators[0]) == "__main__")
             or (_string(test.left) == "__main__" and isinstance(test.comparators[0], ast.Name)
                 and test.comparators[0].id == "__name__"))
    )


def _scope_tree(scope: Scope, scopes: list[Scope], declarations: dict[ast.AST, dict]) -> None:
    if isinstance(scope.syntax, CALLABLES):
        args = scope.syntax.args
        parameters = (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg)
        for parameter in parameters:
            if parameter is not None:
                scope.bind(parameter.arg)
    _ScanScope(scope)
    scopes.append(scope)
    for definition in scope.definitions:
        callable_kind = "method" if isinstance(scope.syntax, ast.ClassDef) else "function"
        kind = "class" if isinstance(definition, ast.ClassDef) else callable_kind
        name = f"{scope.qualified}.{definition.name}"
        declaration = _node(scope.file, definition, kind, definition.name, name)
        declarations[definition] = declaration
        parent = scope
        while isinstance(parent.syntax, ast.ClassDef):
            parent = parent.parent
        child = Scope(declaration["id"], name, scope.file, scope.package, parent, definition)
        _scope_tree(child, scopes, declarations)


def _node(file: str, site: ast.AST, kind: str, name: str, qualified: str, **metadata) -> dict:
    line, column, end_line, end_column = _span(site)
    record = {
        "id": _record_id("node", file, kind, qualified, (line, column, end_line, end_column)),
        "kind": kind, "type": kind, "name": name, "qual_name": qualified, "file_path": file,
        "language": "python", "origin": "adw_static_python",
        "start_line": line, "start_column": column, "end_line": end_line,
        "end_column": end_column, "column_unit": "utf8_bytes",
    }
    if metadata:
        record["metadata"] = metadata
    return record


class _PythonRelationships:
    def __init__(self, module_files, module_scopes, declarations):
        self.module_files = module_files
        self.module_scopes = module_scopes
        self.declarations = declarations
        self.nodes = {node["id"]: node for node in declarations.values()}
        self.edges = []
        self.unresolved_sites = 0

    def add_edge(self, scope: Scope, site: ast.AST, kind: str, source: str, target: str,
                 evidence="declared", **attributes) -> None:
        span = _span(site)
        line, column, end_line, end_column = span
        self.edges.append({
            "id": _record_id("edge", kind, source, target, scope.file, span),
            "type": kind, "source": source, "target": target,
            "origin": "adw_static_python", "file_path": scope.file, "column_unit": "utf8_bytes",
            "line": line, "column": column, "end_line": end_line, "end_column": end_column,
            "attributes": {"evidence_kind": evidence, **attributes},
        })

    def collect_scope(self, scope: Scope) -> None:
        for definition in scope.definitions:
            declaration = self.declarations[definition]
            self.add_edge(scope, definition, "contains", scope.owner, declaration["id"])
        for alias, imported in scope.imports:
            base = self.module_files.get(imported.module, ())
            submodule = self.module_files.get((*imported.module, imported.member), ()) if imported.member else ()
            target_files = submodule or base
            if len(target_files) == 1:
                self.add_edge(scope, alias, "imports", scope.owner, target_files[0], "static_resolved")
            elif target_files or imported.relative:
                reason = "ambiguous_import" if target_files else "unresolved_relative_import"
                name = ".".join((*imported.module, imported.member) if imported.member else imported.module)
                self.unresolved_sites += 1
                target = _node(scope.file, alias, "missing_endpoint", name, f"{scope.qualified}:{name}", reason=reason)
                self.nodes[target["id"]] = target
                self.add_edge(scope, alias, "imports", scope.owner, target["id"], "static_inferred",
                              resolution_reason=reason)

        represented = self._collect_entrypoints(scope)
        for site in scope.calls:
            if site not in represented:
                constructor = self._file_effect(scope, site)
                if constructor is not None:
                    represented.update((site, constructor))
        for site in scope.calls:
            if site in represented:
                continue
            target = self._call_target(site.func, scope, site)
            if target is None:
                self._unresolved_call(scope, site, "unresolved_callable")
            else:
                self.add_edge(scope, site, "calls", scope.owner, target, "static_resolved")
        for site in scope.comprehension_calls:
            self._unresolved_call(scope, site, "unmodeled_comprehension_scope")

    def _unresolved_call(self, scope: Scope, site: ast.Call, reason: str) -> None:
        target = self._unresolved(scope, site, site.func, reason)
        self.add_edge(scope, site, "calls", scope.owner, target, "static_inferred", resolution_reason=reason)

    @staticmethod
    def _lookup(parts: tuple[str, ...], scope: Scope, site: ast.AST | None):
        if not parts:
            return None, None
        name = parts[0]
        current = scope
        while current is not None:
            if current.wildcard_import:
                return None, None
            if name in current.bindings:
                binding = current.bindings[name]
                if binding is not None and current is scope and site is not None:
                    if _span(binding.site)[2:] > _span(site)[:2]:
                        return None, None
                return binding, current
            current = current.parent
        return None, None

    def _call_target(self, expression: ast.AST, scope: Scope, site: ast.AST) -> str | None:
        binding, _ = self._bound_name(expression, scope, site)
        if binding is not None and isinstance(binding.value, CALLABLES) and not binding.value.decorator_list:
            return self.declarations[binding.value]["id"]
        return None

    def _bound_name(self, expression: ast.AST, scope: Scope, site: ast.AST):
        parts = _name_parts(expression)
        binding, owner = self._lookup(parts, scope, site)
        seen = set()
        while binding is not None and isinstance(binding.value, ImportBinding):
            reference = binding.value.reference(parts[1:])
            if reference is None or reference in seen or len(seen) >= 32:
                return None, None
            seen.add(reference)
            imported_scope, parts = self._imported_scope(*reference)
            if imported_scope is None:
                return None, None
            binding, owner = self._lookup(parts, imported_scope, None)
        return (binding, owner) if len(parts) == 1 else (None, None)

    def _imported_scope(self, module, members):
        while members:
            base = self.module_files.get(module, ())
            if len(base) > 1:
                return None, ()
            owner = self.module_scopes.get(base[0]) if base else None
            if base and owner is None:
                return None, ()
            submodule = (*module, members[0])
            if owner is not None and members[0] in owner.bindings:
                if submodule in self.module_files:
                    return None, ()
                return owner, members
            module, members = submodule, members[1:]
        return None, ()

    def _external(self, expression: ast.AST, scope: Scope, site: ast.AST, names: set[tuple]) -> bool:
        parts = _name_parts(expression)
        binding, _ = self._lookup(parts, scope, site)
        if binding is None or not isinstance(binding.value, ImportBinding):
            return False
        reference = binding.value.reference(parts[1:])
        if reference is None:
            return False
        module, members = reference
        return (*module, *members) in names and module not in self.module_files

    def _main_calls(self, scope: Scope, statements: list[ast.stmt]):
        for statement in statements:
            if isinstance(statement, ast.Try):
                # The try body is the normal CLI path. Recovery handlers may
                # run only after failures and stay separate from entry dispatch.
                yield from self._main_calls(scope, statement.body)
                continue
            if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
                call = statement.value
                if not self._external(call.func, scope, call, {("sys", "exit")}):
                    yield call, call
                    continue
            elif (isinstance(statement, ast.Raise) and isinstance(statement.exc, ast.Call)
                  and _name_parts(statement.exc.func) == ("SystemExit",)
                  and "SystemExit" not in scope.bindings):
                call = statement.exc
            else:
                continue
            if len(call.args) == 1 and not call.keywords and isinstance(call.args[0], ast.Call):
                yield call.args[0], call

    def _collect_entrypoints(self, scope: Scope) -> set[ast.Call]:
        represented = set()
        for guard in scope.guards:
            if "__name__" in scope.bindings or scope.wildcard_import:
                continue
            commands = list(self._main_calls(scope, guard.body))
            if not commands:
                continue
            name = f"python -m {scope.qualified}"
            entry = _node(scope.file, guard, "cli_command", name, scope.qualified + ".__main__",
                          name_resolution="literal", callback_count=len(commands), resolved_callback_count=0)
            self.nodes[entry["id"]] = entry
            self.add_edge(scope, guard, "registers", scope.owner, entry["id"])
            count = 0
            for site, wrapper in commands:
                represented.update((site, wrapper))
                target = self._call_target(site.func, scope, site)
                if target is None:
                    target = self._unresolved(scope, site, site.func)
                else:
                    count += 1
                self.add_edge(scope, site, "dispatches_to", entry["id"], target)
            entry["metadata"]["resolved_callback_count"] = count

        for definition in scope.definitions:
            if not isinstance(definition, CALLABLES) or not definition.decorator_list:
                continue
            decorators = definition.decorator_list
            # When another decorator supplies the actual handler, a direct
            # dispatch to the original definition would overstate the evidence.
            for index, decorator in enumerate(decorators):
                route = self._route(scope, decorator)
                if route is None:
                    continue
                represented.add(decorator)
                method, path = route
                title = f"{method} {path}"
                resolved = all(self._route(scope, other) is not None for other in decorators[index + 1:])
                entry = _node(scope.file, decorator, "http_route", title,
                              f"{scope.qualified}.{definition.name}:{title}",
                              method=method, declared_path=path, path_scope="router_relative",
                              name_resolution="literal", callback_count=1, resolved_callback_count=int(resolved))
                self.nodes[entry["id"]] = entry
                self.add_edge(scope, decorator, "registers", scope.owner, entry["id"])
                target = self.declarations[definition]["id"] if resolved else self._unresolved(
                    scope, decorator, decorator.func, "decorated_handler")
                self.add_edge(scope, decorator, "dispatches_to", entry["id"], target)
        return represented

    def _route(self, scope: Scope, decorator: ast.AST) -> tuple[str, str] | None:
        if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
            return None
        method = decorator.func.attr
        receiver = decorator.func.value
        if method not in ROUTE_METHODS:
            return None
        binding, owner = self._bound_name(receiver, scope, decorator)
        if (binding is None or not isinstance(binding.value, ast.Call)
                or not self._external(binding.value.func, owner, binding.value, {
                    ("fastapi", "FastAPI"), ("fastapi", "APIRouter"),
                })):
            return None
        arg = decorator.args[0] if decorator.args else next(
            (keyword.value for keyword in decorator.keywords if keyword.arg == "path"), None)
        path = _string(arg)
        return (method.upper(), path) if path is not None else None

    def _file_effect(self, scope: Scope, site: ast.Call) -> ast.Call | None:
        if not isinstance(site.func, ast.Attribute) or site.func.attr not in FILE_OPERATIONS:
            return None
        constructor = site.func.value
        if (not isinstance(constructor, ast.Call) or len(constructor.args) != 1 or constructor.keywords
                or not self._external(constructor.func, scope, constructor, {("pathlib", "Path")})):
            return None
        path = _string(constructor.args[0])
        if path is None:
            return None
        path_scope = "absolute" if Path(path).is_absolute() else "runtime_cwd"
        target = "file-resource:" + json.dumps([path_scope, path], ensure_ascii=False, separators=(",", ":"))
        self.nodes.setdefault(target, {
            "id": target, "kind": "file_resource", "type": "file_resource", "name": path,
            "metadata": {"declared_path": path, "path_scope": path_scope},
        })
        self.add_edge(
            scope, site, FILE_OPERATIONS[site.func.attr], scope.owner, target, "static_resolved",
            operation=site.func.attr, declared_path=path, path_scope=path_scope,
            effect_scope="callable" if isinstance(scope.syntax, CALLABLES) else "file",
        )
        return constructor

    def _unresolved(self, scope: Scope, site: ast.AST, expression: ast.AST,
                    reason: str = "unresolved_callable") -> str:
        self.unresolved_sites += 1
        name = ".".join(_name_parts(expression)) or "[dynamic call]"
        node = _node(scope.file, site, "missing_endpoint", name, f"{scope.qualified}:{name}", reason=reason)
        self.nodes[node["id"]] = node
        return node["id"]


def _module_name(file: str) -> tuple[str, ...]:
    path = Path(file)
    names = (*path.parts[:-1], path.stem)
    return names[:-1] if names[-1] == "__init__" and len(names) > 1 else names


def python_module_names(files: list[str], python_roots: tuple[str, ...] = ()):
    """Map admitted paths to module names without relying on an installed package."""
    module_files = defaultdict(set)
    canonical = {}
    roots = sorted({Path(name) for name in python_roots}, key=lambda path: (-len(path.parts), path.as_posix()))
    if "src/__init__.py" not in files and Path("src") not in roots:
        roots.append(Path("src"))
    for file in files:
        path = Path(file)
        full_name = _module_name(file)
        module_files[full_name].add(file)
        aliases = []
        for root in roots:
            if path.is_relative_to(root):
                alias = _module_name(path.relative_to(root).as_posix())
                module_files[alias].add(file)
                aliases.append(alias)
        canonical[file] = aliases[0] if aliases else full_name
    return {name: sorted(paths) for name, paths in module_files.items()}, canonical


def collect_python_relationships(root: Path, files: list[str], *, python_roots: tuple[str, ...] = ()) -> dict:
    """Join Python source facts from admitted paths without importing target code."""
    selected = sorted(set(files))
    module_files, canonical_names = python_module_names(selected, python_roots)

    scopes = []
    module_scopes = {}
    declarations = {}
    coverage = {"parsed_files": 0, "syntax_error_files": 0, "skipped_files": 0, "unresolved_sites": 0}
    for file in selected:
        name = canonical_names[file]
        package = name if Path(file).name == "__init__.py" else name[:-1]
        file_scopes = []
        file_declarations = {}
        try:
            tree = parse_python_file(root / file)
            coverage["parsed_files"] += 1
        except (SyntaxError, ValueError):
            coverage["syntax_error_files"] += 1
            continue
        except (OSError, RecursionError):
            coverage["skipped_files"] += 1
            continue
        module = Scope(file, ".".join(name), file, package, None, tree)
        try:
            _scope_tree(module, file_scopes, file_declarations)
        except RecursionError:
            coverage["parsed_files"] -= 1
            coverage["skipped_files"] += 1
            continue
        module_scopes[file] = module
        scopes.extend(file_scopes)
        declarations.update(file_declarations)

    graph = _PythonRelationships(module_files, module_scopes, declarations)
    for scope in scopes:
        graph.collect_scope(scope)
    coverage["unresolved_sites"] = graph.unresolved_sites
    return {"nodes": list(graph.nodes.values()), "edges": graph.edges, "coverage": coverage}
