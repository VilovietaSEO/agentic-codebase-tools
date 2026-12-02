const ts = require('typescript');

function createProcessFlowScanner(checker, scanZod, location, enclosingFunction) {
  const writesByOwner = new WeakMap();
  const site = node => {
    const { line, column } = location(node);
    return { line, column };
  };

  function binding(identifier) {
    return ts.isShorthandPropertyAssignment(identifier.parent) && identifier.parent.name === identifier
      ? checker.getShorthandAssignmentValueSymbol(identifier.parent)
      : checker.getSymbolAtLocation(identifier);
  }

  function writesIn(owner) {
    if (writesByOwner.has(owner)) return writesByOwner.get(owner);
    const bySymbol = new Map();
    function visit(node) {
      if (ts.isIdentifier(node) && ts.isAssignmentTarget(node)) {
        const symbol = binding(node);
        if (symbol) {
          if (!bySymbol.has(symbol)) bySymbol.set(symbol, []);
          bySymbol.get(symbol).push(node);
        }
      }
      ts.forEachChild(node, visit);
    }
    visit(owner);
    writesByOwner.set(owner, bySymbol);
    return bySymbol;
  }

  function isGlobalJSON(node, method) {
    if (!ts.isCallExpression(node) || node.arguments.length !== 1 || !ts.isPropertyAccessExpression(node.expression)) return false;
    const receiver = node.expression.expression;
    return ts.isIdentifier(receiver) && receiver.text === 'JSON' && node.expression.name.text === method && !binding(receiver);
  }

  function isBlockStatement(statement) {
    return ts.isBlock(statement.parent) || ts.isSourceFile(statement.parent);
  }

  function isAfterInBlock(node, statement) {
    const block = statement.parent;
    while (node && node.parent !== block) node = node.parent;
    return node && node.getStart() > statement.getStart();
  }

  function argumentOrigin(expression, owner, writes, seen = new Set(), awaited = false) {
    if (ts.isParenthesizedExpression(expression)) return argumentOrigin(expression.expression, owner, writes, seen, awaited);
    if (ts.isAwaitExpression(expression)) return argumentOrigin(expression.expression, owner, writes, seen, true);
    if (isGlobalJSON(expression, 'stringify')) {
      const value = argumentOrigin(expression.arguments[0], owner, writes, seen);
      if (value) value.steps.push({ kind: 'json_stringify', ...site(expression) });
      return value;
    }
    if (ts.isCallExpression(expression) && ts.isPropertyAccessExpression(expression.expression)) {
      const method = expression.expression.name.text;
      if ((method === 'parse' || (method === 'parseAsync' && awaited)) && scanZod(expression)?.type === 'validates_with') {
        return { origin: 'zod_parse_result', validation: site(expression), steps: [] };
      }
    }
    if (!ts.isIdentifier(expression)) return;
    const symbol = binding(expression);
    const declaration = symbol?.valueDeclaration;
    if (!declaration || seen.has(symbol) || writes.has(symbol) || enclosingFunction(declaration) !== owner) return;
    if (ts.isParameter(declaration)) {
      return { origin: 'parameter', parameter: expression.text, defined_at: site(declaration), steps: [] };
    }
    if (ts.isVariableDeclaration(declaration) && declaration.parent.flags & ts.NodeFlags.Const && declaration.initializer) {
      seen.add(symbol);
      const value = argumentOrigin(declaration.initializer, owner, writes, seen);
      if (value) value.steps.push({ kind: 'const_binding', name: expression.text, ...site(declaration) });
      return value;
    }
  }

  function stdoutBinding(launch, owner, writes) {
    let result = launch;
    let awaited = false;
    while (ts.isAwaitExpression(result.parent) || ts.isParenthesizedExpression(result.parent)) {
      result = result.parent;
      if (ts.isAwaitExpression(result)) awaited = true;
    }
    if (!awaited) return;
    const parent = result.parent;
    if (ts.isVariableDeclaration(parent) && parent.initializer === result && ts.isObjectBindingPattern(parent.name)) {
      const statement = parent.parent.parent;
      if (!ts.isVariableStatement(statement) || !isBlockStatement(statement)) return;
      const element = parent.name.elements.find(item => (item.propertyName ?? item.name).getText() === 'stdout');
      if (element && !element.initializer && !element.dotDotDotToken && ts.isIdentifier(element.name)) {
        const symbol = binding(element.name);
        if (symbol && !writes.has(symbol)) return { symbol, statement };
      }
    }
    if (!ts.isBinaryExpression(parent) || parent.right !== result || parent.operatorToken.kind !== ts.SyntaxKind.EqualsToken ||
        !ts.isObjectLiteralExpression(parent.left)) return;
    let expression = parent;
    while (ts.isParenthesizedExpression(expression.parent)) expression = expression.parent;
    const statement = expression.parent;
    if (!ts.isExpressionStatement(statement) || !isBlockStatement(statement)) return;
    for (const property of parent.left.properties) {
      let target;
      if (ts.isShorthandPropertyAssignment(property) && property.name.text === 'stdout' && !property.objectAssignmentInitializer) {
        target = property.name;
      } else if (ts.isPropertyAssignment(property) && property.name.getText() === 'stdout' && ts.isIdentifier(property.initializer)) {
        target = property.initializer;
      }
      if (!target) continue;
      const symbol = binding(target);
      const declaration = symbol?.valueDeclaration;
      const assignments = writes.get(symbol);
      if (declaration && ts.isVariableDeclaration(declaration) && !declaration.initializer && enclosingFunction(declaration) === owner &&
          assignments?.length === 1 && assignments[0] === target) return { symbol, statement };
    }
  }

  return function scanProcessFlow(launch, validationSites, capturesStdout) {
    const owner = enclosingFunction(launch);
    const writes = writesIn(owner);
    const argumentsFromSource = [];
    // Spreads change the runtime argument indices from that point onward.
    for (const [index, arg] of launch.arguments[1].elements.entries()) {
      if (ts.isSpreadElement(arg)) break;
      if (index === 0) continue;
      const origin = argumentOrigin(arg, owner, writes);
      if (origin) argumentsFromSource.push({ index, ...origin });
    }

    const stdout = capturesStdout && stdoutBinding(launch, owner, writes);
    const stdoutToValidation = [];
    if (stdout) {
      for (const { node, schema } of validationSites) {
        if (enclosingFunction(node) !== owner || !isAfterInBlock(node, stdout.statement)) continue;
        const decoded = node.arguments[0];
        if (isGlobalJSON(decoded, 'parse') && ts.isIdentifier(decoded.arguments[0]) && binding(decoded.arguments[0]) === stdout.symbol) {
          stdoutToValidation.push({ binding: decoded.arguments[0].text, decoded_at: site(decoded),
            validation: site(node), method: schema.attributes.method, returned: schema.attributes.result === 'return' });
        }
      }
    }
    const flows = {};
    if (argumentsFromSource.length) flows.arguments = argumentsFromSource;
    if (stdoutToValidation.length) flows.stdout = stdoutToValidation;
    return flows;
  };
}

module.exports = { createProcessFlowScanner };
