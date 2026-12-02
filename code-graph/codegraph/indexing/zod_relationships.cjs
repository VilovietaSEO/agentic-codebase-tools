const ts = require('typescript');

const zodPackages = new Set(['zod', 'zod/v3', 'zod/v4']);
const factories = new Set(['any', 'array', 'bigint', 'boolean', 'custom', 'date', 'discriminatedUnion',
  'enum', 'instanceof', 'intersection', 'lazy', 'literal', 'map', 'nativeEnum', 'never', 'null', 'nullable', 'number',
  'object', 'optional', 'preprocess', 'promise', 'record', 'set', 'strictObject', 'string', 'tuple', 'undefined', 'union',
  'unknown', 'void', 'looseObject']);
const modifiers = new Set(['array', 'brand', 'catch', 'default', 'describe', 'extend', 'merge', 'nullable', 'nullish',
  'omit', 'optional', 'partial', 'passthrough', 'pick', 'pipe', 'readonly', 'refine', 'required', 'strict', 'strip',
  'superRefine', 'transform']);
const parseMethods = new Set(['parse', 'parseAsync', 'safeParse', 'safeParseAsync']);
const typeHelpers = new Set(['infer', 'input', 'output']);

function createZodScanner(checker, imported, location) {
  function isZodNamespace(node, typeContext = false) {
    if (!ts.isIdentifier(node)) return false;
    const declaration = checker.getSymbolAtLocation(node)?.declarations?.[0];
    if (declaration && ts.isNamespaceImport(declaration)) {
      const clause = declaration.parent;
      return (typeContext || !clause.isTypeOnly) && zodPackages.has(clause.parent.moduleSpecifier.text);
    }
    if (declaration && ts.isImportSpecifier(declaration)) {
      const clause = declaration.parent.parent;
      return (typeContext || (!clause.isTypeOnly && !declaration.isTypeOnly)) &&
        (declaration.propertyName ?? declaration.name).text === 'z' && zodPackages.has(clause.parent.moduleSpecifier.text);
    }
    return false;
  }

  function isSchemaConstruction(expression, seen) {
    if (!ts.isCallExpression(expression)) return false;
    const callee = expression.expression;
    const binding = imported(callee);
    if (binding && zodPackages.has(binding[0]) && factories.has(binding[1])) return true;
    if (!ts.isPropertyAccessExpression(callee)) return false;
    if (factories.has(callee.name.text) && isZodNamespace(callee.expression)) return true;
    return modifiers.has(callee.name.text) &&
      (isSchemaConstruction(callee.expression, seen) || !!schemaDeclaration(callee.expression, seen));
  }

  function schemaDeclaration(reference, seen = new Set()) {
    if (!ts.isIdentifier(reference) && !ts.isPropertyAccessExpression(reference) && !ts.isQualifiedName(reference)) return;
    let symbol = checker.getSymbolAtLocation(reference);
    if (symbol?.flags & ts.SymbolFlags.Alias) {
      const declaration = symbol.declarations?.[0];
      if (declaration && ts.isImportSpecifier(declaration) &&
          (declaration.isTypeOnly || declaration.parent.parent.isTypeOnly)) return;
      symbol = checker.getAliasedSymbol(symbol);
    }
    const declaration = symbol?.valueDeclaration;
    if (!declaration || !ts.isVariableDeclaration(declaration) || !ts.isIdentifier(declaration.name) ||
        !(declaration.parent.flags & ts.NodeFlags.Const) || !declaration.initializer || seen.has(declaration)) return;
    seen.add(declaration);
    const initializer = declaration.initializer;
    if (isSchemaConstruction(initializer, seen)) return declaration;
    return schemaDeclaration(initializer, seen);
  }

  function schemaLocation(declaration) {
    return { ...location(declaration), name: declaration.name.text };
  }

  return function scanZod(node) {
    if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression) && node.arguments.length) {
      const { name, expression } = node.expression;
      if (!parseMethods.has(name.text)) return;
      const schema = schemaDeclaration(expression);
      if (!schema) return;
      const input = node.arguments[0];
      let result = node;
      while (ts.isParenthesizedExpression(result.parent) || ts.isAwaitExpression(result.parent)) result = result.parent;
      const destination = result.parent;
      const attributes = { method: name.text };
      if (ts.isIdentifier(input)) attributes.input_binding = input.text;
      if (ts.isCallExpression(input)) {
        attributes.input_kind = 'call';
        const callee = input.expression;
        if (ts.isIdentifier(callee)) attributes.input_call = callee.text;
        if (ts.isPropertyAccessExpression(callee) && ts.isIdentifier(callee.expression)) {
          attributes.input_call = `${callee.expression.text}.${callee.name.text}`;
        }
        attributes.input_argument_bindings = input.arguments.filter(ts.isIdentifier).map(arg => arg.text);
      }
      if (ts.isVariableDeclaration(destination) && ts.isIdentifier(destination.name)) {
        attributes.result_binding = destination.name.text;
      } else if (ts.isReturnStatement(destination)) {
        attributes.result = 'return';
      }
      return { type: 'validates_with', target: schemaLocation(schema), attributes };
    }

    if (ts.isTypeAliasDeclaration(node) && ts.isTypeReferenceNode(node.type) &&
        ts.isQualifiedName(node.type.typeName) && isZodNamespace(node.type.typeName.left, true) &&
        typeHelpers.has(node.type.typeName.right.text) && node.type.typeArguments?.length === 1) {
      const argument = node.type.typeArguments[0];
      if (!ts.isTypeQueryNode(argument)) return;
      const schema = schemaDeclaration(argument.exprName);
      if (!schema) return;
      return { type: 'derives_from', target: schemaLocation(schema), sourceName: node.name.text,
        attributes: { method: node.type.typeName.right.text } };
    }
  };
}

module.exports = { createZodScanner };
