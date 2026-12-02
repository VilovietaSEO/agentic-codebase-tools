const ts = require('typescript');

const honoMethods = new Set(['get', 'post', 'put', 'patch', 'delete', 'options', 'head', 'all']);
const frameworks = new Map([
  ['hono:Hono', 'hono'],
  ['@hono/zod-openapi:OpenAPIHono', 'hono'],
  ['@modelcontextprotocol/server:McpServer', 'mcp'],
  ['@modelcontextprotocol/sdk/server/mcp.js:McpServer', 'mcp'],
]);

function createNodeEntrypointScanner(checker, location, { importBinding, resolveCallable, collectValueFlow } = {}) {
  function unwrap(node) {
    while (ts.isAsExpression(node) || ts.isParenthesizedExpression(node) || ts.isSatisfiesExpression(node)) {
      node = node.expression;
    }
    return node;
  }

  function declarationOf(node) {
    let symbol = ts.isShorthandPropertyAssignment(node.parent) && node.parent.name === node
      ? checker.getShorthandAssignmentValueSymbol(node.parent) : checker.getSymbolAtLocation(node);
    if (symbol?.flags & ts.SymbolFlags.Alias) symbol = checker.getAliasedSymbol(symbol);
    return symbol?.valueDeclaration;
  }

  function importedFramework(node) {
    const receiver = ts.isPropertyAccessExpression(node) ? node.expression : ts.isQualifiedName(node) ? node.left : node;
    if (!ts.isIdentifier(receiver)) return;
    const declaration = checker.getSymbolAtLocation(receiver)?.declarations?.[0];
    if (declaration && ts.isImportSpecifier(declaration) && receiver === node) {
      const module = declaration.parent.parent.parent.moduleSpecifier.text;
      return frameworks.get(`${module}:${(declaration.propertyName ?? declaration.name).text}`);
    }
    if (declaration && ts.isNamespaceImport(declaration) && receiver !== node) {
      const module = declaration.parent.parent.moduleSpecifier.text;
      return frameworks.get(`${module}:${(node.right ?? node.name).text}`);
    }
  }

  function initializer(declaration) {
    if (declaration && ts.isVariableDeclaration(declaration) && declaration.parent.flags & ts.NodeFlags.Const && declaration.initializer) {
      return unwrap(declaration.initializer);
    }
  }

  function frameworkOf(node, seen = new Set()) {
    node = unwrap(node);
    if (ts.isNewExpression(node)) return importedFramework(node.expression);
    if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression) &&
        (honoMethods.has(node.expression.name.text) || node.expression.name.text === 'basePath')) {
      return frameworkOf(node.expression.expression, seen) === 'hono' ? 'hono' : undefined;
    }
    const declaration = declarationOf(node);
    if (!declaration || seen.has(declaration)) return;
    seen.add(declaration);
    const fromType = declaration.type && ts.isTypeReferenceNode(declaration.type) && importedFramework(declaration.type.typeName);
    if (fromType) return fromType;
    const value = initializer(declaration);
    if (value) return frameworkOf(value, seen);
  }

  function staticValue(node, predicate, seen = new Set()) {
    node = unwrap(node);
    if (predicate(node)) return node;
    const declaration = declarationOf(node);
    if (!declaration || seen.has(declaration)) return;
    const value = initializer(declaration);
    if (value) {
      seen.add(declaration);
      return staticValue(value, predicate, seen);
    }
  }

  function reference(node, role) {
    node = unwrap(node);
    if (role === 'handler' && resolveCallable) {
      const { target, contract } = resolveCallable(node);
      return contract ? undefined : target;
    }
    const declaration = declarationOf(node);
    if (declaration?.name && ts.isIdentifier(declaration.name)) {
      if (ts.isFunctionDeclaration(declaration) || ts.isMethodDeclaration(declaration)) {
        return { ...location(declaration), name: declaration.name.text, kind: ts.isMethodDeclaration(declaration) ? 'method' : 'function' };
      }
      if (role === 'call' && ts.isMethodSignature(declaration)) {
        return { ...location(declaration), name: declaration.name.text, kind: 'method', declaredContract: true };
      }
      if (ts.isVariableDeclaration(declaration)) {
        const value = initializer(declaration);
        if (role === 'schema' || (value && (ts.isArrowFunction(value) || ts.isFunctionExpression(value)))) {
          return { ...location(declaration), name: declaration.name.text, kind: 'variable' };
        }
      }
    }
    if (ts.isArrowFunction(node) || ts.isFunctionExpression(node)) return { ...location(node), kind: 'function' };
    if (role === 'schema') return { ...location(node), kind: 'schema', expressionKind: ts.SyntaxKind[node.kind] };
  }

  function declaredSchemas(config) {
    const object = staticValue(config, ts.isObjectLiteralExpression);
    if (!object) return [];
    const entries = new Map();
    for (const item of object.properties) {
      if (ts.isSpreadAssignment(item) || (item.name && ts.isComputedPropertyName(item.name))) entries.clear();
      if (!item.name || (!ts.isIdentifier(item.name) && !ts.isStringLiteralLike(item.name))) continue;
      if (!['inputSchema', 'outputSchema'].includes(item.name.text)) continue;
      const value = ts.isPropertyAssignment(item) ? item.initializer : ts.isShorthandPropertyAssignment(item) ? item.name : undefined;
      if (value) entries.set(item.name.text, reference(value, 'schema'));
      else entries.delete(item.name.text);
    }
    return Array.from(entries, ([role, target]) => ({ role, target }));
  }

  function registrationKind(expression) {
    const callee = unwrap(expression);
    const binding = importBinding?.(callee);
    if (binding?.[0] === 'node-cron' && binding[1] === 'schedule') return { kind: 'scheduled_job' };
    if (ts.isPropertyAccessExpression(callee)) {
      const method = callee.name.text;
      if (method === 'registerTool' && frameworkOf(callee.expression) === 'mcp') return { kind: 'mcp_tool' };
      if (honoMethods.has(method) && frameworkOf(callee.expression) === 'hono') return { kind: 'http_route', method: method.toUpperCase() };
      return;
    }
    const value = initializer(declarationOf(callee));
    if (!value || !ts.isCallExpression(value) || !ts.isPropertyAccessExpression(value.expression) ||
        value.expression.name.text !== 'bind' || value.arguments.length !== 1) return;
    const original = value.expression.expression;
    if (ts.isPropertyAccessExpression(original) && original.name.text === 'registerTool' &&
        ts.isIdentifier(original.expression) && ts.isIdentifier(value.arguments[0]) &&
        declarationOf(original.expression) === declarationOf(value.arguments[0]) && frameworkOf(original.expression) === 'mcp') {
      return { kind: 'mcp_tool' };
    }
  }

  function callbackImplementation(expression) {
    expression = unwrap(expression);
    if (ts.isArrowFunction(expression) || ts.isFunctionExpression(expression)) return expression;
    const declaration = declarationOf(expression);
    if (declaration?.body && (ts.isFunctionDeclaration(declaration) || ts.isMethodDeclaration(declaration))) {
      return declaration;
    }
    const value = initializer(declaration);
    if (value && (ts.isArrowFunction(value) || ts.isFunctionExpression(value))) return value;
  }

  function resolveValueConsumer(expression) {
    if (resolveCallable) {
      const resolved = resolveCallable(expression);
      return resolved.contract ? undefined : resolved;
    }
    // Without the portable resolver, prove direct lexical calls only.
    if (ts.isIdentifier(expression)) {
      const implementation = callbackImplementation(expression);
      if (implementation) return { target: reference(expression, 'call'), implementation };
    }
  }

  function inlineCalls(handler) {
    const fn = unwrap(handler);
    if (!ts.isArrowFunction(fn) && !ts.isFunctionExpression(fn)) return [];
    const calls = [];
    function visit(node) {
      if (ts.isFunctionLike(node)) return;
      if (ts.isCallExpression(node)) {
        const target = reference(node.expression, 'call');
        if (target?.name) {
          const end = node.getSourceFile().getLineAndCharacterOfPosition(node.getEnd());
          calls.push({ ...location(node), endLine: end.line + 1, endColumn: end.character + 1, target });
        }
      }
      ts.forEachChild(node, visit);
    }
    visit(fn.body);
    return calls;
  }

  return function scanNodeEntrypoint(node) {
    if (!ts.isCallExpression(node) || node.arguments.length < 2) return;
    const registration = registrationKind(node.expression);
    if (!registration || (registration.kind === 'mcp_tool' && node.arguments.length !== 3)) return;
    const name = staticValue(node.arguments[0], ts.isStringLiteralLike)?.text;
    const isTool = registration.kind === 'mcp_tool';
    const isJob = registration.kind === 'scheduled_job';
    if (isJob && name === undefined) return;
    if (!isTool && !isJob && name === undefined && reference(node.arguments[0], 'handler')) return;
    const callbacks = isTool ? [node.arguments[2]] : isJob ? [node.arguments[1]] : [...node.arguments.slice(1)];
    const callbacksOrdered = !callbacks.some(ts.isSpreadElement);
    const handlers = callbacksOrdered ? callbacks.flatMap((argument, index) => {
      const resolved = resolveCallable?.(unwrap(argument));
      const target = resolved ? (resolved.contract ? undefined : resolved.target) : reference(argument, 'handler');
      if (!target) return [];
      const implementation = resolved?.implementation ?? callbackImplementation(argument);
      const valueFlow = implementation && collectValueFlow?.(implementation, registration.kind, resolveValueConsumer);
      return [{ role: index === callbacks.length - 1 ? 'handler' : 'middleware', index, target,
        calls: resolveCallable ? [] : inlineCalls(argument), valueFlow: valueFlow?.length ? valueFlow : undefined }];
    }) : [];
    return { ...registration, name, nameResolution: name === undefined ? 'dynamic' : 'static',
      callbackCount: callbacksOrdered ? callbacks.length : undefined, handlers,
      schemas: isTool ? declaredSchemas(node.arguments[1]) : [] };
  };
}

module.exports = { createNodeEntrypointScanner };
