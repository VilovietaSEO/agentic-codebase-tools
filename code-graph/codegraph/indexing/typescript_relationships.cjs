const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const { createZodScanner } = require('./zod_relationships.cjs');
const { createProcessFlowScanner } = require('./python_process_flow.cjs');
const { createNodeEntrypointScanner } = require('./node_entrypoints.cjs');
const { collectNodeValueFlow } = require('./node_value_flow.cjs');
const { collectTypeScriptRelationships } = require('./typescript_symbols.cjs');

const files = new Map();
const directories = new Set();
const request = JSON.parse(fs.readFileSync(0, 'utf8'));
const fullSource = !Array.isArray(request);
for (const name of fullSource ? request.files : request) {
  files.set(name, fs.readFileSync(name, 'utf8'));
  for (let dir = path.dirname(name); !directories.has(dir); dir = path.dirname(dir)) directories.add(dir);
}

const options = { allowJs: true, noResolve: !fullSource, noLib: true, types: [], target: ts.ScriptTarget.Latest,
  module: ts.ModuleKind.ESNext, moduleResolution: ts.ModuleResolutionKind.Bundler };
const host = ts.createCompilerHost(options);
host.readFile = name => files.get(name);
host.fileExists = name => files.has(name);
host.directoryExists = name => directories.has(name);
host.realpath = name => name;
host.getSourceFile = (name, target) => files.has(name) ? ts.createSourceFile(name, files.get(name), target, true) : undefined;
host.readDirectory = () => [];
const resolutionCache = ts.createModuleResolutionCache(host.getCurrentDirectory(), name => name, options);
function resolveModule(specifier, containingFile) {
  if (specifier.startsWith('./') || specifier.startsWith('../')) {
    return ts.resolveModuleName(specifier, containingFile, options, host, resolutionCache).resolvedModule;
  }
}
if (fullSource) host.resolveModuleNames = (names, containingFile) => names.map(name => resolveModule(name, containingFile));
const program = ts.createProgram([...files.keys()], options, host);
const checker = program.getTypeChecker();

function imported(expression) {
  const receiver = ts.isPropertyAccessExpression(expression) ? expression.expression : expression;
  if (!ts.isIdentifier(receiver)) return;
  const declaration = checker.getSymbolAtLocation(receiver)?.declarations?.[0];
  if (!declaration) return;
  if (ts.isPropertyAccessExpression(expression)) {
    const clause = ts.isNamespaceImport(declaration) ? declaration.parent : declaration;
    if (ts.isImportClause(clause) && !clause.isTypeOnly) return [clause.parent.moduleSpecifier.text, expression.name.text];
  } else if (ts.isImportSpecifier(declaration)) {
    const clause = declaration.parent.parent;
    if (!clause.isTypeOnly && !declaration.isTypeOnly) {
      return [clause.parent.moduleSpecifier.text, (declaration.propertyName ?? declaration.name).text];
    }
  } else if (ts.isImportClause(declaration) && !declaration.isTypeOnly) {
    return [declaration.parent.moduleSpecifier.text, 'default'];
  }
}

function fromModule(expression, module, name) {
  const binding = imported(expression);
  return binding?.[0]?.replace(/^node:/, '') === module && binding[1] === name;
}

function constantInitializer(expression) {
  if (!ts.isIdentifier(expression)) return;
  const declaration = checker.getSymbolAtLocation(expression)?.valueDeclaration;
  if (declaration && ts.isVariableDeclaration(declaration) && declaration.parent.flags & ts.NodeFlags.Const) {
    return declaration.initializer;
  }
}

function launcherKind(expression) {
  const binding = imported(expression);
  if (binding?.[0]?.replace(/^node:/, '') === 'child_process') {
    if (['execFile', 'execFileSync', 'spawn', 'spawnSync'].includes(binding[1])) return binding[1];
  }
  const value = constantInitializer(expression);
  if (value && ts.isCallExpression(value) && fromModule(value.expression, 'util', 'promisify') &&
      value.arguments.length === 1 && fromModule(value.arguments[0], 'child_process', 'execFile')) return 'promisifiedExecFile';
}

function readonlyInitializer(expression) {
  if (!ts.isPropertyAccessExpression(expression) || expression.expression.kind !== ts.SyntaxKind.ThisKeyword) return;
  const symbol = checker.getSymbolAtLocation(expression.name);
  const declaration = symbol?.valueDeclaration;
  if (!declaration || !ts.isPropertyDeclaration(declaration) ||
      !declaration.modifiers?.some(modifier => modifier.kind === ts.SyntaxKind.ReadonlyKeyword)) return;
  const assignments = [];
  function collect(node) {
    if (ts.isBinaryExpression(node) && node.operatorToken.kind >= ts.SyntaxKind.FirstAssignment &&
        node.operatorToken.kind <= ts.SyntaxKind.LastAssignment) {
      const left = node.left;
      if (ts.isPropertyAccessExpression(left) && left.expression.kind === ts.SyntaxKind.ThisKeyword &&
          checker.getSymbolAtLocation(left.name) === symbol) assignments.push(node);
      if (ts.isElementAccessExpression(left) && left.expression.kind === ts.SyntaxKind.ThisKeyword &&
          (!ts.isStringLiteralLike(left.argumentExpression) || left.argumentExpression.text === symbol.name)) assignments.push(node);
    }
    ts.forEachChild(node, collect);
  }
  collect(declaration.parent);
  if (declaration.initializer) return assignments.length === 0 ? declaration.initializer : undefined;
  if (assignments.length !== 1) return;
  const assignment = assignments[0];
  const statement = assignment.parent;
  if (!ts.isExpressionStatement(statement) || !ts.isBlock(statement.parent) ||
      !ts.isConstructorDeclaration(statement.parent.parent) || !ts.isPropertyAccessExpression(assignment.left) ||
      assignment.operatorToken.kind !== ts.SyntaxKind.EqualsToken) return;
  return assignment.right;
}

function isModuleURL(expression) {
  return ts.isPropertyAccessExpression(expression) && expression.name.text === 'url' &&
    ts.isMetaProperty(expression.expression) && expression.expression.keywordToken === ts.SyntaxKind.ImportKeyword;
}

function staticPath(expression, file, seen = new Set()) {
  if (seen.has(expression)) return;
  seen.add(expression);
  if (ts.isStringLiteralLike(expression)) return expression.text;
  const value = constantInitializer(expression) ?? readonlyInitializer(expression);
  if (value) return staticPath(value, file, seen);
  if (!ts.isCallExpression(expression)) return;

  const args = expression.arguments;
  const first = args[0];
  if (fromModule(expression.expression, 'path', 'dirname') && args.length === 1 && ts.isCallExpression(first) &&
      fromModule(first.expression, 'url', 'fileURLToPath') && first.arguments.length === 1 && isModuleURL(first.arguments[0])) {
    return path.dirname(file.fileName);
  }
  if (fromModule(expression.expression, 'path', 'join')) {
    const parts = args.map(arg => staticPath(arg, file, new Set(seen)));
    if (parts.every(part => typeof part === 'string')) return path.join(...parts);
  }
}

function location(node) {
  const file = node.getSourceFile();
  const position = file.getLineAndCharacterOfPosition(node.getStart(file));
  return { file: file.fileName, line: position.line + 1, column: position.character + 1 };
}

function span(node) {
  const end = node.getSourceFile().getLineAndCharacterOfPosition(node.getEnd());
  return { ...location(node), endLine: end.line + 1, endColumn: end.character + 1 };
}

function enclosingFunction(node) {
  const file = node.getSourceFile();
  let owner = node.parent;
  while (owner !== file && !ts.isFunctionLike(owner)) owner = owner.parent;
  return owner;
}

function enclosingSymbol(node, file) {
  const owner = enclosingFunction(node);
  return { ownerLine: location(owner).line,
    ownerName: ts.isConstructorDeclaration(owner) ? 'constructor' : owner.name?.getText(file),
    ownerSite: portable?.owner(node) };
}

const parsedFiles = new Set();
const syntaxErrorFiles = [];
for (const file of program.getSourceFiles()) {
  if (program.getSyntacticDiagnostics(file).length) syntaxErrorFiles.push(file.fileName);
  else parsedFiles.add(file.fileName);
}
const portable = fullSource ? collectTypeScriptRelationships(program, { span, resolveModule, importBinding: imported, parsedFiles }) : undefined;
const scanZod = createZodScanner(checker, imported, location);
const scanProcessFlow = createProcessFlowScanner(checker, scanZod, location, enclosingFunction);
const valueFlows = new WeakMap();
const valueHelperWrites = new WeakMap();
function scanValueSchema(node) {
  const schema = scanZod(node);
  return parsedFiles.has(schema?.target.file) ? schema : undefined;
}
const scanNodeEntrypoint = createNodeEntrypointScanner(checker, location, {
  importBinding: fullSource ? imported : undefined, resolveCallable: portable?.resolveCallable, span,
  collectValueFlow: (handler, kind, resolveCall) => {
    let flows = valueFlows.get(handler);
    if (!flows) {
      flows = new Map();
      valueFlows.set(handler, flows);
    }
    if (!flows.has(kind)) {
      flows.set(kind, collectNodeValueFlow(handler, kind, {
        checker, scanZod: scanValueSchema, span, resolveCall, parsedFiles, valueHelperWrites,
      }));
    }
    return flows.get(kind);
  },
});
const launches = [];
const schemas = [];
const entrypoints = [];
const coverage = { parsed_files: parsedFiles.size, syntax_error_files: syntaxErrorFiles.length };
for (const file of program.getSourceFiles()) {
  if (!parsedFiles.has(file.fileName)) continue;
  const mayRegister = /registerTool|\.\s*(?:get|post|put|patch|delete|options|head|all)\s*\(/.test(file.text) ||
    (fullSource && file.text.includes('node-cron'));
  if (!mayRegister && !/child_process|\.(?:parse|safeParse)(?:Async)?\b|\.\s*(?:infer|input|output)\s*</.test(file.text)) continue;
  const localLaunches = [];
  const validationSites = [];
  function visit(node) {
    if (mayRegister) {
      const entrypoint = scanNodeEntrypoint(node);
      if (entrypoint) entrypoints.push({ ...(fullSource ? span(node) : location(node)), ...enclosingSymbol(node, file), ...entrypoint });
    }
    const schema = scanZod(node);
    if (schema) {
      schemas.push({ ...(fullSource ? span(node) : location(node)), ...enclosingSymbol(node, file), ...schema });
      if (schema.type === 'validates_with') validationSites.push({ node, schema });
    }
    const launcher = ts.isCallExpression(node) && launcherKind(node.expression);
    if (launcher) {
      const [executable, argv] = node.arguments;
      if (executable && ts.isStringLiteralLike(executable) && /^python(?:3(?:\.\d+)?)?$/.test(executable.text) &&
          argv && ts.isArrayLiteralExpression(argv) && argv.elements.length) {
        const script = staticPath(argv.elements[0], file);
        if (script && path.isAbsolute(script) && script.endsWith('.py')) {
          localLaunches.push({ node, script, interpreter: executable.text, launcher });
        }
      }
    }
    ts.forEachChild(node, visit);
  }
  visit(file);
  for (const { node, script, interpreter, launcher } of localLaunches) {
    const flow = scanProcessFlow(node, validationSites, launcher === 'promisifiedExecFile');
    launches.push({ ...(fullSource ? span(node) : location(node)), ...enclosingSymbol(node, file), script, interpreter, flow });
  }
}

const sourceFacts = portable && { declarations: portable.declarations, relationships: portable.relationships,
  parsedFiles: [...parsedFiles], syntaxErrorFiles };
process.stdout.write(JSON.stringify({ launches, schemas, entrypoints, coverage, sourceFacts }));
