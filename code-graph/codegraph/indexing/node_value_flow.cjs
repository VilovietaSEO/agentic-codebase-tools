const ts = require('typescript');

const primitiveTypes = new Set(['bigint', 'boolean', 'number', 'string', 'symbol', 'undefined']);
const typeofValues = new Set(['bigint', 'boolean', 'function', 'number', 'object', 'string', 'symbol', 'undefined']);
const MAX_HELPER_DEPTH = 5;
const MAX_HELPER_CALLS = 40;
const MAX_VALUE_EVENTS = 384;

function valuesOf(value) {
  if (!value) return [];
  if (value.members) return [...value.members.values()].flatMap(valuesOf);
  return [value];
}

function unparenthesized(node) {
  while (ts.isParenthesizedExpression(node)) node = node.expression;
  return node;
}

function exitStatement(statement) {
  while (ts.isBlock(statement) && statement.statements.length) {
    statement = statement.statements[statement.statements.length - 1];
  }
  if (ts.isReturnStatement(statement) || ts.isThrowStatement(statement)) return statement;
}

function isEmptyRecord(node) {
  node = unparenthesized(node);
  return ts.isObjectLiteralExpression(node) && !node.properties.length;
}

function isLiteral(node) {
  return ts.isLiteralExpression(node) || node.kind === ts.SyntaxKind.TrueKeyword ||
    node.kind === ts.SyntaxKind.FalseKeyword || node.kind === ts.SyntaxKind.NullKeyword;
}

function typePredicate(condition, operator) {
  const node = unparenthesized(condition);
  if (!ts.isBinaryExpression(node) || node.operatorToken.kind !== operator) return;
  const left = unparenthesized(node.left);
  const right = unparenthesized(node.right);
  const type = ts.isTypeOfExpression(left) ? left : right;
  const literal = type === left ? right : left;
  if (ts.isTypeOfExpression(type) && ts.isStringLiteralLike(literal) && typeofValues.has(literal.text)) {
    return { expression: type.expression, checked_type: literal.text };
  }
}

function collectNodeValueFlow(handler, kind, options) {
  if (kind !== 'http_route' && kind !== 'mcp_tool') return [];
  const parameter = handler?.parameters?.[0];
  if (!parameter || parameter.dotDotDotToken || parameter.initializer) return [];
  const input = parameter.name;
  if (!input || !ts.isIdentifier(input) || !handler.body) return [];
  const inputSymbol = options.checker.getSymbolAtLocation(input);
  if (!inputSymbol) return [];

  const analysis = { events: [], nextValue: 0, nextVersion: 0, helperCalls: 0, active: new Set([handler]), input: input.text };
  const state = { bindings: new Map(), context: kind === 'http_route' ? inputSymbol : undefined, checks: new Map() };
  if (kind === 'mcp_tool') {
    const value = { flowId: ++analysis.nextValue, version: 0, origin: 'tool_parameter', binding: input.text, path: [] };
    analysis.events.push({ kind: 'source', flow_id: value.flowId, origin: value.origin, binding: value.binding,
      property_path: [], site: options.span(input) });
    state.bindings.set(inputSymbol, value);
  }
  analyzeCallable(handler, state, [], analysis, options);
  return analysis.events;
}

function analyzeCallable(handler, { bindings, context, checks }, via, analysis, options) {
  const { checker, scanZod, span, resolveCall, parsedFiles, valueHelperWrites } = options;
  let routeContext = context;
  let returned;
  let returnUncertain = false;
  let completedNormally = true;
  let independentEffects = false;
  const captured = new Set();
  const escaped = [];

  function findCaptures(node, nested) {
    if (nested && ts.isIdentifier(node)) captured.add(checker.getSymbolAtLocation(node));
    const insideClosure = nested || ts.isFunctionLike(node);
    ts.forEachChild(node, child => findCaptures(child, insideClosure));
  }
  findCaptures(handler.body, false);

  function stopCaptured(node) {
    const escaping = new Map([...bindings].filter(([symbol]) => captured.has(symbol))
      .flatMap(([, value]) => valuesOf(value)).map(value => [value.flowId, value]));
    for (const value of escaping.values()) stopValue(value, node, 'captured_binding');
    if (captured.has(routeContext)) routeContext = undefined;
  }

  function emit(kind, value, node, extra = {}) {
    if (analysis.events.length > MAX_VALUE_EVENTS) return;
    if (analysis.events.length === MAX_VALUE_EVENTS) {
      kind = 'boundary';
      extra = { reason: 'value_event_limit' };
    }
    analysis.events.push({
      kind, flow_id: value.flowId, origin: value.origin, binding: value.binding,
      property_path: value.path, site: span(node), ...(via.length ? { via } : {}), ...extra,
    });
  }

  function source(origin, node) {
    const value = { flowId: ++analysis.nextValue, version: 0, origin, binding: analysis.input, path: [] };
    emit('source', value, node);
    return value;
  }

  function valueKey(value) {
    return JSON.stringify([value.flowId, value.version, value.path]);
  }

  function isEscaped(value) {
    return escaped.some(unknown => unknown.flowId === value.flowId && value.version <= unknown.throughVersion &&
      unknown.path.length <= value.path.length && unknown.path.every((part, index) => part === value.path[index]));
  }

  function available(value) {
    if (!value) return;
    if (value.members) {
      return { members: new Map([...value.members].map(([key, member]) => [key, available(member)])) };
    }
    if (!isEscaped(value)) return value;
  }

  function stopValue(value, node, reason) {
    emit('boundary', value, node, { reason });
    escaped.push({ flowId: value.flowId, path: [], throughVersion: analysis.nextVersion });
    for (const [binding, candidate] of bindings) {
      if (valuesOf(candidate).some(member => member.flowId === value.flowId)) bindings.delete(binding);
    }
    for (const [key, check] of checks) {
      if (value.flowId === check.flowId) checks.delete(key);
    }
  }

  function stopBranch(node) {
    returnUncertain = true;
    for (const value of new Map([...bindings.values()].flatMap(valuesOf).map(value => [value.flowId, value])).values()) {
      stopValue(value, node, 'unsupported_branch');
    }
    if (routeContext && mentionsBinding(node, routeContext)) routeContext = undefined;
  }

  function recordCheck(value, node, method, details) {
    const prior = checks.get(valueKey(value));
    const check = { flowId: value.flowId, method, site: span(node),
      ...(prior?.checked_type ? { checked_type: prior.checked_type } : {}), ...details,
      ...(via.length ? { via } : {}) };
    checks.set(valueKey(value), check);
    emit('check', value, node, { method, ...details });
  }

  function consume(value, node, operation, target) {
    if (operation === 'call_argument' && !target) {
      stopValue(value, node, 'unresolved_call');
      return;
    }
    const check = checks.get(valueKey(value));
    if (!check) {
      emit('boundary', value, node, { operation, reason: 'unchecked_value' });
      return;
    }
    const { flowId, ...validation } = check;
    emit('consumer', value, node, { operation, validation, ...(target ? { target } : {}) });
  }

  function isRequestJson(call) {
    if (!routeContext || call.questionDotToken || call.arguments.length || !ts.isPropertyAccessExpression(call.expression)) return false;
    const member = call.expression;
    if (member.questionDotToken || member.name.text !== 'json' || !ts.isPropertyAccessExpression(member.expression)) return false;
    const request = member.expression;
    return !request.questionDotToken && request.name.text === 'req' && ts.isIdentifier(request.expression) &&
      checker.getSymbolAtLocation(request.expression) === routeContext;
  }

  function stableHelper(helper) {
    if (!ts.isFunctionDeclaration(helper) || !helper.name) return true;
    const file = helper.getSourceFile();
    let writes = valueHelperWrites.get(file);
    if (!writes) {
      writes = new Set();
      function visit(node) {
        if (ts.isIdentifier(node) && ts.isAssignmentTarget(node)) {
          writes.add(checker.getSymbolAtLocation(node));
        }
        ts.forEachChild(node, visit);
      }
      visit(file);
      valueHelperWrites.set(file, writes);
    }
    return !writes.has(checker.getSymbolAtLocation(helper.name));
  }

  function followHelper(call, resolved, argumentsByIndex, contextArgument, awaited) {
    const helper = resolved?.implementation;
    if (!resolved?.target || !helper?.body || !parsedFiles.has(helper.getSourceFile().fileName) ||
        call.arguments.some(ts.isSpreadElement) || helper.parameters.some(parameter =>
          !ts.isIdentifier(parameter.name) || parameter.dotDotDotToken || parameter.initializer) ||
        (!ts.isFunctionDeclaration(helper) && !ts.isArrowFunction(helper) && !ts.isFunctionExpression(helper))) return;

    if (!stableHelper(helper)) {
      for (const value of argumentsByIndex.flatMap(valuesOf)) {
        emit('boundary', value, call, { reason: 'mutable_helper_binding' });
      }
      return;
    }

    if (analysis.active.has(helper) || via.length >= MAX_HELPER_DEPTH || analysis.helperCalls >= MAX_HELPER_CALLS) {
      for (const value of argumentsByIndex.flatMap(valuesOf)) {
        emit('boundary', value, call, { reason: 'helper_analysis_limit' });
      }
      return;
    }
    const parameters = helper.parameters.map(parameter => checker.getSymbolAtLocation(parameter.name));
    const helperBindings = new Map(parameters.flatMap((symbol, index) =>
      symbol && argumentsByIndex[index] ? [[symbol, argumentsByIndex[index]]] : []));
    const helperContext = parameters[contextArgument];
    if (!helperBindings.size && !helperContext) return;

    analysis.helperCalls++;
    analysis.active.add(helper);
    const helperVia = [...via, { site: span(call), target: resolved.target }];
    const result = analyzeCallable(helper, { bindings: helperBindings, context: helperContext, checks: new Map(checks) },
      helperVia, analysis, options);
    analysis.active.delete(helper);
    const isAsync = helper.modifiers?.some(modifier => modifier.kind === ts.SyntaxKind.AsyncKeyword);
    if (!awaited && isAsync) return;
    return result;
  }

  function evaluateCall(call, awaited) {
    if (isRequestJson(call)) {
      independentEffects = true;
      const value = source('request_json', call);
      if (awaited) return value;
      emit('boundary', value, call, { reason: 'unawaited_request_json' });
      return;
    }
    const schema = scanZod(call);
    if (schema?.type === 'validates_with') {
      const value = evaluate(call.arguments[0]);
      if (!value) return;
      independentEffects = true;
      if (value.members) {
        for (const member of valuesOf(value)) stopValue(member, call, 'unsupported_record_parse');
        return;
      }
      const method = schema.attributes.method;
      if (call.questionDotToken || call.expression.questionDotToken ||
          (method !== 'parse' && !(method === 'parseAsync' && awaited))) {
        emit('boundary', value, call, { reason: 'unsupported_parse_result', method });
        return;
      }
      // A parser can transform its input. Qualify only the result of this call.
      stopCaptured(call);
      const result = { ...value, version: ++analysis.nextVersion };
      recordCheck(result, call, method, { schema: schema.target });
      return result;
    }

    const callee = unparenthesized(call.expression);
    const resolved = ts.isOptionalChain(call) ? undefined : resolveCall(callee);
    const target = resolved?.target;
    const receiver = ts.isPropertyAccessExpression(callee) || ts.isElementAccessExpression(callee)
      ? evaluate(callee.expression) : undefined;
    const argumentsByIndex = [];
    let contextArgument;
    for (const argument of call.arguments) {
      const value = evaluate(argument);
      const reference = unparenthesized(argument);
      if (!value && routeContext && mentionsBinding(argument, routeContext)) {
        if (ts.isIdentifier(reference) && checker.getSymbolAtLocation(reference) === routeContext) {
          contextArgument = argumentsByIndex.length;
        }
        routeContext = undefined;
      }
      argumentsByIndex.push(value);
    }
    const passed = argumentsByIndex.map(available);
    const tracked = passed.flatMap((arg, index) => valuesOf(arg).map(value =>
      ({ argument: call.arguments[index], value, aggregate: !!arg.members })));
    for (const { argument, value } of tracked) consume(value, argument, 'call_argument', target);
    const result = followHelper(call, resolved, passed, contextArgument, awaited);
    if (!result?.pure) independentEffects = true;
    if (target) {
      for (const { argument, value, aggregate } of tracked) {
        if (result?.pure) {
          const proof = result.checks.get(valueKey(value));
          if (proof) checks.set(valueKey(value), proof);
          continue;
        }
        const check = checks.get(valueKey(value));
        if (aggregate || !primitiveTypes.has(value.primitive || check?.checked_type)) {
          emit('boundary', value, argument, { reason: 'callee_effects_unresolved' });
          escaped.push({ flowId: value.flowId, path: value.path, throughVersion: analysis.nextVersion });
        }
      }
    }
    for (const value of valuesOf(receiver)) stopValue(value, call, 'unsupported_receiver_call');
    stopCaptured(call);
    if (result) return receive(result.value, result.checks);
  }

  function receive(value, proofs) {
    if (!value) return;
    if (value.members) {
      return { members: new Map([...value.members].map(([key, member]) => [key, receive(member, proofs)])) };
    }
    const received = { ...value, version: ++analysis.nextVersion };
    const check = proofs.get(valueKey(value));
    if (check) checks.set(valueKey(received), check);
    return received;
  }

  function asBinding(value, name) {
    return value.members ? value : { ...value, binding: name };
  }

  function objectLiteral(node) {
    const members = new Map();
    for (const property of node.properties) {
      const name = property.name;
      if (!name || !(ts.isIdentifier(name) || ts.isStringLiteralLike(name) || ts.isNumericLiteral(name)) ||
          name.text === '__proto__') return undefined;
      if (ts.isPropertyAssignment(property)) members.set(name.text, evaluate(property.initializer));
      else if (ts.isShorthandPropertyAssignment(property)) {
        members.set(name.text, available(bindings.get(checker.getShorthandAssignmentValueSymbol(property))));
      } else return undefined;
    }
    return { members };
  }

  function referenceKey(expression) {
    const node = unparenthesized(expression);
    if (ts.isIdentifier(node)) return [checker.getSymbolAtLocation(node) ?? node];
    if (ts.isPropertyAccessExpression(node) && !node.questionDotToken) {
      const receiver = referenceKey(node.expression);
      if (receiver) return [...receiver, node.name.text];
    }
  }

  function sameReference(left, right) {
    const a = referenceKey(left);
    const b = referenceKey(right);
    return a && b && a.length === b.length && a.every((part, index) => part === b[index]);
  }

  function knownLiteral(expression) {
    const node = unparenthesized(expression);
    return isLiteral(node) || (ts.isIdentifier(node) && node.text === 'undefined' &&
      !checker.getSymbolAtLocation(node)?.declarations?.length);
  }

  function constantBound(node) {
    if (knownLiteral(node)) return true;
    if (!ts.isIdentifier(node)) return false;
    let symbol = checker.getSymbolAtLocation(node);
    if (symbol?.flags & ts.SymbolFlags.Alias) symbol = checker.getAliasedSymbol(symbol);
    const declaration = symbol?.valueDeclaration;
    return declaration && ts.isVariableDeclaration(declaration) && declaration.initializer &&
      (declaration.parent.flags & ts.NodeFlags.Const) !== 0 && knownLiteral(declaration.initializer);
  }

  function conditionalValue(node) {
    let condition = unparenthesized(node.condition);
    let requiredTruthy;
    if (ts.isBinaryExpression(condition) && condition.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken) {
      requiredTruthy = condition.left;
      condition = condition.right;
    }
    const predicate = typePredicate(condition, ts.SyntaxKind.EqualsEqualsEqualsToken);
    if (!predicate || (requiredTruthy && !sameReference(requiredTruthy, predicate.expression))) return;
    const fallback = unparenthesized(node.whenFalse);
    const result = unparenthesized(node.whenTrue);
    const asserted = ts.isAsExpression(result) || ts.isTypeAssertionExpression(result);
    const selected = asserted ? unparenthesized(result.expression) : result;
    const trim = predicate.checked_type === 'string' && ts.isCallExpression(selected) &&
      !ts.isOptionalChain(selected) && !selected.arguments.length && ts.isPropertyAccessExpression(selected.expression) &&
      selected.expression.name.text === 'trim' && sameReference(selected.expression.expression, predicate.expression);
    if ((!trim && !sameReference(selected, predicate.expression)) ||
        (!knownLiteral(fallback) && !isEmptyRecord(fallback))) return;
    const value = evaluate(predicate.expression);
    if (!value || value.members) return;
    if (asserted) emit('boundary', value, result, { reason: 'type_only_expression' });
    // A fallback can replace the value. Preserve lineage, but start fresh proof for the result.
    const primitive = predicate.checked_type === 'string' && ts.isStringLiteralLike(fallback) ? 'string' : undefined;
    return { ...value, version: ++analysis.nextVersion, primitive };
  }

  function evaluate(expression, awaited = false) {
    const node = unparenthesized(expression);
    if (ts.isAwaitExpression(node)) return evaluate(node.expression, true);
    if (ts.isIdentifier(node)) {
      const value = available(bindings.get(checker.getSymbolAtLocation(node)));
      return value && asBinding(value, node.text);
    }
    if (ts.isAsExpression(node) || ts.isTypeAssertionExpression(node) || ts.isNonNullExpression(node) ||
        ts.isSatisfiesExpression(node)) {
      const value = evaluate(node.expression, awaited);
      for (const member of valuesOf(value)) emit('boundary', member, node, { reason: 'type_only_expression' });
      if (value && !value.members) return { ...value, version: ++analysis.nextVersion };
      return;
    }
    if (ts.isObjectLiteralExpression(node) && node.properties.every(property =>
      ts.isPropertyAssignment(property) || ts.isShorthandPropertyAssignment(property))) {
      const object = objectLiteral(node);
      if (object) return object;
    }
    if (ts.isConditionalExpression(node)) {
      const value = conditionalValue(node);
      if (value) return value;
    }
    if (ts.isPropertyAccessExpression(node) || ts.isElementAccessExpression(node)) {
      const value = evaluate(node.expression);
      if (!value) return;
      const key = ts.isPropertyAccessExpression(node) ? node.name :
        node.argumentExpression && unparenthesized(node.argumentExpression);
      if (node.questionDotToken || !key || !(ts.isPropertyAccessExpression(node) ||
            ts.isStringLiteralLike(key) || ts.isNumericLiteral(key))) {
        for (const member of valuesOf(value)) stopValue(member, node, 'dynamic_or_optional_property');
        return;
      }
      if (value.members) {
        return value.members.get(key.text);
      }
      const property = { ...value, path: [...value.path, key.text] };
      if (isEscaped(property)) return;
      emit('property', property, node);
      return property;
    }
    if (ts.isCallExpression(node)) return evaluateCall(node, awaited);
    if (ts.isBinaryExpression(node) &&
        [ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken].includes(node.operatorToken.kind) &&
        (knownLiteral(node.left) || knownLiteral(node.right)) &&
        (referenceKey(node.left) || referenceKey(node.right))) return;
    if (ts.isBinaryExpression(node) && node.operatorToken.kind >= ts.SyntaxKind.FirstAssignment &&
        node.operatorToken.kind <= ts.SyntaxKind.LastAssignment) {
      return assign(node.left, node.right, node, node.operatorToken.kind === ts.SyntaxKind.EqualsToken);
    }
    if (ts.isDeleteExpression(node) ||
        ((ts.isPrefixUnaryExpression(node) || ts.isPostfixUnaryExpression(node)) &&
          (node.operator === ts.SyntaxKind.PlusPlusToken || node.operator === ts.SyntaxKind.MinusMinusToken))) {
      return assign(ts.isDeleteExpression(node) ? node.expression : node.operand, undefined, node, false);
    }
    // Unsupported expressions may hide writes or callbacks. Stop at that source site.
    if (!ts.isLiteralExpression(node) && node.kind !== ts.SyntaxKind.TrueKeyword &&
        node.kind !== ts.SyntaxKind.FalseKeyword && node.kind !== ts.SyntaxKind.NullKeyword) {
      independentEffects = true;
      const used = new Map([...bindings].filter(([symbol]) => mentionsBinding(node, symbol))
        .flatMap(([, value]) => valuesOf(value)).map(value => [value.flowId, value]));
      for (const value of used.values()) stopValue(value, node, 'unsupported_expression');
      if (routeContext && mentionsBinding(node, routeContext)) routeContext = undefined;
    }
  }

  function mentionsBinding(node, symbol) {
    if (ts.isIdentifier(node) && checker.getSymbolAtLocation(node) === symbol) return true;
    return !!ts.forEachChild(node, child => mentionsBinding(child, symbol) || undefined);
  }

  function isLocalBinding(symbol) {
    let owner = symbol?.valueDeclaration?.parent;
    while (owner && !ts.isFunctionLike(owner)) owner = owner.parent;
    return owner === handler;
  }

  function assign(left, right, statement, direct) {
    const target = unparenthesized(left);
    const replacement = right && evaluate(right);
    if (!replacement && right && routeContext && mentionsBinding(right, routeContext)) routeContext = undefined;
    if (!ts.isIdentifier(target)) {
      independentEffects = true;
      const value = evaluate(target);
      const container = (ts.isPropertyAccessExpression(target) || ts.isElementAccessExpression(target)) &&
        ts.isIdentifier(target.expression) && bindings.get(checker.getSymbolAtLocation(target.expression));
      if (value || container) {
        for (const member of valuesOf(container || value)) stopValue(member, statement, 'mutation');
      }
      else if (!ts.isPropertyAccessExpression(target) && !ts.isElementAccessExpression(target)) stopBranch(statement);
      for (const member of valuesOf(replacement)) stopValue(member, statement, 'escaping_assignment');
      if (routeContext && mentionsBinding(target, routeContext)) routeContext = undefined;
      return;
    }
    const symbol = checker.getSymbolAtLocation(target);
    if (!symbol || !isLocalBinding(symbol)) {
      independentEffects = true;
      for (const member of valuesOf(replacement)) stopValue(member, statement, 'escaping_assignment');
      return;
    }
    if (symbol === routeContext) routeContext = undefined;
    const previous = bindings.get(symbol);
    for (const member of valuesOf(previous)) emit('boundary', member, statement, { reason: 'mutation' });
    bindings.delete(symbol);
    if (direct && replacement) {
      const bound = asBinding(replacement, target.text);
      bindings.set(symbol, bound);
      for (const member of valuesOf(bound)) emit('assignment', member, statement);
      return bound;
    }
  }

  function guardTests(condition) {
    const node = unparenthesized(condition);
    const type = typePredicate(node, ts.SyntaxKind.ExclamationEqualsEqualsToken);
    if (type && referenceKey(type.expression)) return [{ ...type, method: 'typeof' }];
    if (ts.isPrefixUnaryExpression(node) && node.operator === ts.SyntaxKind.ExclamationToken) {
      const operand = unparenthesized(node.operand);
      if (referenceKey(operand)) return [{ expression: operand, predicate: 'truthiness' }];
      if (ts.isCallExpression(operand) && !ts.isOptionalChain(operand) && operand.arguments.length === 1 &&
          referenceKey(operand.arguments[0]) && ts.isPropertyAccessExpression(operand.expression)) {
        const { expression, name } = operand.expression;
        if (ts.isIdentifier(expression) && expression.text === 'Number' &&
            !checker.getSymbolAtLocation(expression)?.declarations?.length &&
            ['isFinite', 'isInteger', 'isSafeInteger'].includes(name.text)) {
          return [{ expression: operand.arguments[0], predicate: `Number.${name.text}`, checked_type: 'number' }];
        }
      }
    }
    if (!ts.isBinaryExpression(node)) return;
    const operator = node.operatorToken.kind;
    if (operator === ts.SyntaxKind.BarBarToken || operator === ts.SyntaxKind.AmpersandAmpersandToken) {
      const left = guardTests(node.left);
      const right = guardTests(node.right);
      if (!left || !right) return;
      if (operator === ts.SyntaxKind.BarBarToken) return [...left, ...right];
      const choices = [...left, ...right];
      // Rejection by A && B proves neither predicate by itself.
      if (choices.every(item => item.predicate === 'strict_comparison' &&
          sameReference(item.expression, choices[0].expression))) {
        return [{ expression: choices[0].expression, predicate: 'combined_comparison' }];
      }
      return [];
    }
    const left = unparenthesized(node.left);
    const right = unparenthesized(node.right);
    const expression = knownLiteral(right) ? left : knownLiteral(left) ? right : undefined;
    if ([ts.SyntaxKind.ExclamationEqualsEqualsToken, ts.SyntaxKind.EqualsEqualsEqualsToken].includes(operator) &&
        expression && referenceKey(expression)) return [{ expression, predicate: 'strict_comparison' }];
    if ([ts.SyntaxKind.LessThanToken, ts.SyntaxKind.GreaterThanToken, ts.SyntaxKind.LessThanEqualsToken,
      ts.SyntaxKind.GreaterThanEqualsToken].includes(operator) && referenceKey(left) &&
        constantBound(right)) {
      return [{ expression: left, predicate: 'range_comparison' }];
    }
  }

  function handleGuard(statement) {
    const rejected = exitStatement(statement.thenStatement);
    if (statement.elseStatement || !rejected) return false;
    const tests = guardTests(statement.expression);
    if (!tests) return false;
    if (ts.isReturnStatement(rejected)) returnUncertain = true;
    for (const test of tests) {
      let expression = unparenthesized(test.expression);
      let predicate = test.predicate;
      if (predicate === 'range_comparison' && ts.isPropertyAccessExpression(expression) &&
          expression.name.text === 'length') {
        expression = expression.expression;
        predicate = 'length_comparison';
      }
      const value = evaluate(expression);
      if (!value || value.members) continue;
      const knownType = value.primitive || checks.get(valueKey(value))?.checked_type;
      if ((predicate === 'length_comparison' && knownType !== 'string') ||
          (predicate === 'range_comparison' && !primitiveTypes.has(knownType))) continue;
      recordCheck(value, statement.expression, test.method ?? 'guard', {
        ...(test.checked_type ? { checked_type: test.checked_type } : {}),
        ...(predicate ? { predicate } : {}), rejected_branch: span(statement.thenStatement),
      });
    }
    return true;
  }

  function returnValue(expression) {
    if (!expression) return;
    const value = evaluate(expression);
    if (!value) return;
    const direct = unparenthesized(expression);
    const call = ts.isAwaitExpression(direct) ? unparenthesized(direct.expression) : direct;
    // A resolved helper already records its own check or argument handoff.
    if (!ts.isCallExpression(call) || scanZod(call)) {
      for (const member of valuesOf(value)) {
        const proof = checks.get(valueKey(member));
        if (!via.length || proof?.via === via) consume(member, expression, 'return');
      }
    }
    returned = { value, checks: new Map(checks) };
  }

  function handleTry(statement) {
    if (statement.finallyBlock || !statement.catchClause) return false;
    independentEffects = true;
    const didExit = walk(statement.tryBlock.statements);
    const caught = statement.catchClause.block.statements;
    const emptyFallback = caught.length === 1 && ts.isReturnStatement(caught[0]) &&
      caught[0].expression && isEmptyRecord(caught[0].expression);
    if (didExit && returned && emptyFallback && !returned.value.members && returned.value.origin === 'request_json') {
      // Only unchecked lineage crosses an empty-object recovery branch.
      returned = { value: { ...returned.value, version: ++analysis.nextVersion }, checks: new Map() };
      return true;
    }
    stopBranch(statement);
    return false;
  }

  function walk(statements) {
    const localBindings = [];
    for (const statement of statements) {
      if (analysis.events.length > MAX_VALUE_EVENTS) {
        returnUncertain = true;
        return false;
      }
      if (ts.isVariableStatement(statement)) {
        for (const declaration of statement.declarationList.declarations) {
          if (ts.isIdentifier(declaration.name)) {
            assign(declaration.name, declaration.initializer, declaration, true);
            if (statement.declarationList.flags & ts.NodeFlags.BlockScoped) {
              localBindings.push(checker.getSymbolAtLocation(declaration.name));
            }
          } else if (declaration.initializer) {
            const value = evaluate(declaration.initializer);
            for (const member of valuesOf(value)) stopValue(member, declaration, 'unsupported_binding');
          }
        }
      } else if (ts.isIfStatement(statement)) {
        if (!handleGuard(statement)) stopBranch(statement);
      } else if (ts.isTryStatement(statement)) {
        if (handleTry(statement)) return true;
        if (statement.finallyBlock || !statement.catchClause) stopBranch(statement);
      } else if (ts.isBlock(statement)) {
        if (walk(statement.statements)) return true;
      } else if (ts.isReturnStatement(statement)) {
        returnValue(statement.expression);
        return true;
      } else if (ts.isThrowStatement(statement)) {
        completedNormally = false;
        evaluate(statement.expression);
        return true;
      } else if (ts.isExpressionStatement(statement)) {
        evaluate(statement.expression);
      } else if (!ts.isEmptyStatement(statement) && !ts.isDeclarationStatement(statement)) {
        stopBranch(statement);
      }
    }
    for (const binding of localBindings) bindings.delete(binding);
    return false;
  }

  if (ts.isBlock(handler.body)) walk(handler.body.statements);
  else returnValue(handler.body);
  if (!returnUncertain && completedNormally) {
    return { checks, ...returned, pure: !independentEffects };
  }
}

module.exports = { collectNodeValueFlow };
