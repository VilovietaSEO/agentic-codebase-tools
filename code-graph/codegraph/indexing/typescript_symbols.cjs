const ts = require('typescript');

const filesystemOperations = new Map([
  ['readFile', 'reads'], ['writeFile', 'writes'], ['appendFile', 'writes'],
]);

function unwrap(node) {
  while (ts.isParenthesizedExpression(node) || ts.isAsExpression(node) || ts.isNonNullExpression(node) ||
      ts.isSatisfiesExpression(node) || ts.isTypeAssertionExpression(node)) node = node.expression;
  return node;
}

function typeOnlyDeclaration(declaration) {
  if (ts.isImportSpecifier(declaration) || ts.isExportSpecifier(declaration)) {
    return declaration.isTypeOnly || declaration.parent.parent.isTypeOnly;
  }
  if (ts.isNamespaceImport(declaration)) return declaration.parent.isTypeOnly;
  return ts.isImportClause(declaration) && declaration.isTypeOnly;
}

function callableName(node) {
  if (ts.isConstructorDeclaration(node)) return 'constructor';
  if (node.name && (ts.isIdentifier(node.name) || ts.isStringLiteralLike(node.name))) return node.name.text;
}

function canonicalCallable(node) {
  if (!ts.isArrowFunction(node) && !ts.isFunctionExpression(node)) return node;
  let value = node;
  while (ts.isParenthesizedExpression(value.parent) || ts.isSatisfiesExpression(value.parent)) value = value.parent;
  const parent = value.parent;
  if (ts.isVariableDeclaration(parent) && ts.isIdentifier(parent.name) && parent.initializer === value) return parent;
  return node;
}

function callableKind(node) {
  if (ts.isMethodDeclaration(node) || ts.isMethodSignature(node) || ts.isConstructorDeclaration(node)) return 'method';
  if (ts.isFunctionDeclaration(node) || ts.isFunctionExpression(node) || ts.isArrowFunction(node)) return 'function';
  if (ts.isVariableDeclaration(node) && node.initializer && ts.isIdentifier(node.name) &&
      (ts.isArrowFunction(unwrap(node.initializer)) || ts.isFunctionExpression(unwrap(node.initializer)))) return 'function';
}

function collectTypeScriptRelationships(program, { span, resolveModule, importBinding, parsedFiles }) {
  const checker = program.getTypeChecker();
  const declarations = [];
  const relationships = [];

  function describe(node) {
    const anchor = canonicalCallable(node);
    const name = callableName(anchor) ?? '<anonymous>';
    const ancestry = [name];
    for (let parent = anchor.parent; !ts.isSourceFile(parent); parent = parent.parent) {
      if (ts.isClassLike(parent) || ts.isInterfaceDeclaration(parent) || ts.isFunctionLike(parent)) {
        const container = callableName(canonicalCallable(parent));
        if (container) ancestry.push(container);
      }
    }
    return { ...span(anchor), name, qualifiedName: ancestry.reverse().join('.'), kind: callableKind(anchor) };
  }

  function owner(node) {
    for (let parent = node.parent; parent && !ts.isSourceFile(parent); parent = parent.parent) {
      if (ts.isFunctionLike(parent) && callableKind(parent)) return span(canonicalCallable(parent));
    }
  }

  function followAliases(symbol) {
    const seen = new Set();
    while (symbol) {
      if (symbol.declarations?.some(typeOnlyDeclaration)) return { reason: 'type_only_binding' };
      if (!(symbol.flags & ts.SymbolFlags.Alias)) return { symbol };
      if (seen.has(symbol)) return { reason: 'ambiguous_target' };
      seen.add(symbol);
      symbol = checker.getImmediateAliasedSymbol(symbol);
    }
    return { reason: 'unresolved_binding' };
  }

  function requireCall(node) {
    if (!ts.isCallExpression(node) || !ts.isIdentifier(node.expression) || node.expression.text !== 'require') return false;
    return !checker.getSymbolAtLocation(node.expression)?.declarations?.length;
  }

  function permittedMethod(expression, method) {
    if (!ts.isPropertyAccessExpression(expression)) return false;
    const receiver = unwrap(expression.expression);
    if (receiver.kind === ts.SyntaxKind.ThisKeyword && ts.isObjectLiteralExpression(method.parent)) return false;
    if (ts.getCombinedModifierFlags(method) & ts.ModifierFlags.Static) {
      return followAliases(checker.getSymbolAtLocation(receiver)).symbol?.valueDeclaration === method.parent;
    }
    const variable = checker.getSymbolAtLocation(receiver)?.valueDeclaration;
    const direct = ts.isNewExpression(receiver) ? receiver : variable && ts.isVariableDeclaration(variable) &&
      variable.parent.flags & ts.NodeFlags.Const && variable.initializer && unwrap(variable.initializer);
    if (direct && ts.isNewExpression(direct)) {
      return followAliases(checker.getSymbolAtLocation(direct.expression)).symbol?.valueDeclaration === method.parent;
    }
    return !!(variable && ts.isVariableDeclaration(variable) && variable.parent.flags & ts.NodeFlags.Const &&
      !variable.type && variable.initializer && ts.isObjectLiteralExpression(unwrap(variable.initializer)) &&
      unwrap(variable.initializer) === method.parent);
  }

  function resolveCallable(expression, seen = new Set()) {
    expression = unwrap(expression);
    if (ts.isArrowFunction(expression) || ts.isFunctionExpression(expression)) {
      return { target: describe(expression), implementation: expression };
    }
    if (ts.isPropertyAccessExpression(expression)) {
      const receiver = followAliases(checker.getSymbolAtLocation(unwrap(expression.expression)));
      if (receiver.reason === 'type_only_binding') return receiver;
    }
    const binding = followAliases(checker.getSymbolAtLocation(expression));
    if (!binding.symbol) return binding;
    const implementations = (binding.symbol.declarations ?? []).filter(node =>
      callableKind(node) && node.body && parsedFiles.has(node.getSourceFile().fileName));
    if (implementations.length > 1) return { reason: 'ambiguous_target' };
    const declaration = implementations[0] ?? binding.symbol.valueDeclaration ??
      (binding.symbol.declarations?.length === 1 ? binding.symbol.declarations[0] : undefined);
    if (!declaration) return { reason: 'unresolved_binding' };
    if (!parsedFiles.has(declaration.getSourceFile().fileName)) return { reason: 'unparsed_target' };
    if (seen.has(declaration)) return { reason: 'ambiguous_target' };
    seen.add(declaration);
    if (ts.isMethodSignature(declaration)) return { target: describe(declaration), contract: true };
    if (ts.isMethodDeclaration(declaration) && !permittedMethod(expression, declaration)) return { reason: 'dynamic_dispatch' };
    if (ts.isFunctionDeclaration(declaration) && declaration.getSourceFile() !== expression.getSourceFile() &&
        !ts.isExternalModule(declaration.getSourceFile()) && !declaration.getSourceFile().commonJsModuleIndicator) {
      return { reason: 'unresolved_binding' };
    }
    if (ts.isVariableDeclaration(declaration)) {
      if (!(declaration.parent.flags & ts.NodeFlags.Const) || !declaration.initializer) return { reason: 'dynamic_dispatch' };
      return resolveCallable(declaration.initializer, seen);
    }
    if (callableKind(declaration)) {
      return { target: describe(declaration), contract: !declaration.body, implementation: declaration };
    }
    return { reason: 'dynamic_dispatch' };
  }

  function record(node, type, fields) {
    relationships.push({ ...span(node), type, source: owner(node), ...fields });
  }

  function importedModule(node, specifier, type) {
    if (!specifier || !ts.isStringLiteralLike(specifier)) {
      record(node, type, { reason: 'dynamic_module' });
      return;
    }
    const resolved = resolveModule(specifier.text, node.getSourceFile().fileName);
    const fields = { value: specifier.text };
    if (resolved) {
      if (parsedFiles.has(resolved.resolvedFileName)) fields.target = { file: resolved.resolvedFileName };
      else fields.reason = 'unparsed_target';
    } else if (specifier.text.startsWith('.')) fields.reason = 'unresolved_relative_import';
    else fields.reason = 'external_module_or_unsupported_alias';
    record(node, type, fields);
  }

  function visit(node) {
    if (ts.isFunctionLike(node) && callableKind(node)) declarations.push(describe(node));
    if (ts.isImportDeclaration(node)) {
      const clause = node.importClause;
      const named = clause?.namedBindings;
      const typeOnly = clause?.isTypeOnly || (!clause?.name && named && ts.isNamedImports(named) &&
        named.elements.length > 0 && named.elements.every(element => element.isTypeOnly));
      importedModule(node, node.moduleSpecifier, typeOnly ? 'imports_type' : 'imports');
    } else if (ts.isExportDeclaration(node) && node.moduleSpecifier) {
      const named = node.exportClause;
      const typeOnly = node.isTypeOnly || (named && ts.isNamedExports(named) && named.elements.length > 0 &&
        named.elements.every(element => element.isTypeOnly));
      importedModule(node, node.moduleSpecifier, typeOnly ? 'imports_type' : 'imports');
    } else if (ts.isCallExpression(node)) {
      if (requireCall(node) || node.expression.kind === ts.SyntaxKind.ImportKeyword) {
        importedModule(node, node.arguments.length ? node.arguments[0] : undefined, 'imports');
      } else {
        const binding = importBinding(unwrap(node.expression));
        const operation = binding && ['node:fs', 'node:fs/promises'].includes(binding[0]) && filesystemOperations.get(binding[1]);
        if (operation) {
          const argument = node.arguments[0] && unwrap(node.arguments[0]);
          if (argument && ts.isStringLiteralLike(argument)) record(node, operation, { value: argument.text });
          else record(node, operation, { reason: 'dynamic_path' });
        } else {
          const { target, contract, reason } = resolveCallable(node.expression);
          record(node, contract ? 'calls_contract' : 'calls', { target, reason });
        }
      }
    }
    ts.forEachChild(node, visit);
  }

  for (const file of program.getSourceFiles()) {
    if (parsedFiles.has(file.fileName)) visit(file);
  }
  return { declarations, relationships, owner, resolveCallable };
}

module.exports = { collectTypeScriptRelationships };
