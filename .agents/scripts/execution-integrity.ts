import { createHash } from 'crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'fs';
import { join } from 'path';
import { fileHasMarker, loadActivePlansRegistry, normalizePath, parseJsonl, workspacePath } from './runner-helpers';
import { registerExecution, type ExecutionTask } from './tasks';
import { parseUniversalSpec } from './universal-spec';

type Check = {
  id: string;
  phase: number;
  role: string;
  method: string;
  output: string;
  marker: 'jsonl-summary' | 'json-status' | 'status-line' | 'spec-review';
  dependencies: string[];
};

const requestFile = 'runtime-request.json';
const contextFile = 'runtime-context.json';
export const integrityTaskId = (id: string) => 'integrity:' + id;
const digest = (input: string) => createHash('sha256').update(input).digest('hex');

function checkManifest(): Check[] {
  const checks = JSON.parse(readFileSync(join(__dirname, '../contracts/execution-integrity.manifest.json'), 'utf8')) as Check[];
  const ids = new Set<string>();
  const outputs = new Set<string>();
  for (const check of checks) {
    if (ids.has(check.id) || outputs.has(check.output) || check.dependencies.some(dependency => !ids.has(dependency))) {
      throw new Error(`Invalid dependency or duplicate output for runtime task '${check.id}'.`);
    }
    ids.add(check.id);
    outputs.add(check.output);
  }
  return checks;
}

export function startIntegrity(name: string, journey: string, revision: string, architecture?: string, graph?: string) {
  if (loadActivePlansRegistry().plans[name]) throw new Error('Use a distinct name for the runtime audit.');
  if (!journey.trim() || !revision.trim()) throw new Error('Supply the runtime journey and source revision.');
  const root = normalizePath(join('.agents/runs/execution-integrity', name));
  const path = join(root, requestFile);
  const localPath = (value?: string) => value ? workspacePath(normalizePath(value)) : undefined;
  const checks = checkManifest();
  const contextText = JSON.stringify({ journey, revision, architecture: localPath(architecture), graph: localPath(graph) });
  const text = JSON.stringify({ contextHash: digest(contextText), checks });
  if (existsSync(path) && readFileSync(path, 'utf8') !== text) throw new Error('This name already has a different runtime request.');
  const context = workspacePath(join(root, contextFile));
  const output = (check: Check) => workspacePath(join(root, check.output));
  const byId = new Map(checks.map(check => [check.id, check]));
  const jobs: ExecutionTask[] = checks.map(check => {
    const target = output(check);
    const review = check.marker === 'spec-review';
    const reads = check.dependencies.map(id => output(byId.get(id)!));
    const format = check.marker === 'jsonl-summary'
      ? 'End with {"_summary":true,"status":"complete","count":N}. For an inapplicable surface use {"_summary":true,"status":"not_applicable","count":0,"reason":"..."}.'
      : check.marker === 'json-status' ? 'Write a JSON object with "status":"complete".'
        : review ? 'End the passing receipt with Status: PASS and include the Spec SHA256 line.'
          : 'End the Markdown artifact with Status: COMPLETE.';
    return {
      id: integrityTaskId(check.id), subject: check.id, role: check.role, phase: check.phase,
      layer: 'audit', kind: review ? 'review' : 'work', dependencies: check.dependencies.map(integrityTaskId),
      files: review ? [] : [{ path: target, op: 'create', required: true, symbolsRequired: [], symbolsForbidden: [] }],
      reportPath: review ? target : workspacePath(join(root, 'receipts', check.id.replaceAll(':', '-') + '.md')),
      requiredReads: [context, ...reads],
      description: [
        `Journey: ${journey}. Revision: ${revision}.`,
        check.method,
        'Read the assigned dependency outputs and cite exact source or runtime evidence. Keep scope to this journey.',
        `Artifact: ${target}. ${format}`,
        architecture ? `Architecture context: ${localPath(architecture)}. Check scope and revision before reusing findings.` : '',
        graph ? `Code Graph snapshot: ${localPath(graph)}. Use it to locate relationships and verify material claims in source.` : '',
      ].filter(Boolean).join('\n'),
    };
  });
  mkdirSync(root, { recursive: true });
  for (const job of jobs) {
    for (const relative of [job.reportPath, ...job.files.map(file => file.path)]) {
      mkdirSync(join(normalizePath(relative), '..'), { recursive: true });
    }
  }
  const created = registerExecution(name, root, digest(text), jobs);
  writeFileSync(join(root, contextFile), contextText);
  writeFileSync(path, text);
  return { plan: name, root: workspacePath(root), jobs: jobs.length, created };
}

export function readIntegrityRequest(root: string, hash: string): Check[] {
  const text = readFileSync(join(root, requestFile), 'utf8');
  if (digest(text) !== hash) throw new Error('The runtime request changed since dispatch. Use a new plan for revised scope.');
  const request = JSON.parse(text);
  if (digest(readFileSync(join(root, contextFile), 'utf8')) !== request.contextHash) {
    throw new Error('The runtime context changed since dispatch. Restore it before continuing.');
  }
  return request.checks;
}

export function validateIntegrityArtifact(root: string, check: Check, report: string[]) {
  const path = join(root, check.output);
  if (check.marker === 'spec-review') {
    const hash = digest(readFileSync(join(root, 'spec/universal-spec.md'), 'utf8'));
    if (!report.includes(`Spec SHA256: ${hash}`)) throw new Error('Runtime spec review must cite the exact spec hash.');
    return integrityHandoffHash(root);
  }
  if (!fileHasMarker(path, check.marker, true)) throw new Error(`Invalid runtime artifact: ${check.output}`);
  if (check.marker === 'jsonl-summary') {
    const records = parseJsonl(readFileSync(path, 'utf8'), path);
    const summary = records.at(-1)!;
    if (summary.count !== records.length - 1 || (summary.status !== 'complete' && !String(summary.reason ?? '').trim())) {
      throw new Error(`Runtime artifact requires an exact record count and a reason for an empty or non-applicable result: ${check.output}`);
    }
  }
  if (check.id === 'spec:universal-spec') {
    const spec = readFileSync(path, 'utf8');
    if (!spec.startsWith('# No changes required\n')) parseUniversalSpec(spec);
  }
}

export function integrityHandoffHash(root: string) {
  return digest(JSON.stringify(['spec/universal-spec.md', 'design/spec-review.md'].map(path => readFileSync(join(root, path), 'utf8'))));
}
