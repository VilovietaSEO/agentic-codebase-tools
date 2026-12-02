import { execFileSync } from 'child_process';
import { existsSync, mkdirSync, readFileSync, realpathSync, writeFileSync } from 'fs';
import { basename, dirname, isAbsolute, join, relative, resolve, sep } from 'path';

export interface FileExpected {
  path: string;
  op: 'create' | 'modify' | 'delete';
  required: boolean;
  symbolsRequired?: string[];
  symbolsForbidden?: string[];
}

export interface ManifestTaskRecord {
  taskId: string;
  taskKind: string;
  agentRole: string;
  template: string;
  outputPath?: string;
  artifacts?: FileExpected[];
  completionMarker?: 'jsonl-summary' | 'json-status' | 'status-line' | 'exists';
  dependsOn?: string[];
  optional?: boolean;
  wave?: string;
  parentTaskId?: string;
}

export interface SummaryTaskRecord {
  taskId: string;
  status: string;
  assignedTo?: string;
  taskKind?: string;
  blockedBy?: string[];
  parentTaskId?: string | null;
  subject?: string;
  heartbeatAt?: string | null;
}

export type ManagedPlanKind = 'architecture' | 'workflow' | 'task-orchestration';

export interface ActivePlanRecord {
  planName: string;
  outputDir: string;
  kind: ManagedPlanKind;
  mode: string;
  updatedAt: string;
  status?: 'active' | 'paused' | 'completed';
  runner?: string;
  optionalStages?: string[];
}

export interface ActivePlansRegistry {
  plans: Record<string, ActivePlanRecord>;
}

const ACTIVE_PLANS_REGISTRY = join('.agents', 'active-plans.json');

export function projectRoot(): string {
  return resolve(process.env.CODEX_AGENT_ROOT || process.cwd());
}

export function normalizePath(path: string): string {
  return isAbsolute(path) ? resolve(path) : resolve(projectRoot(), path);
}

export function resourcePath(path: string): string {
  const projectPath = normalizePath(path);
  return existsSync(projectPath) ? projectPath : resolve(__dirname, '../..', path);
}

export function physicalPath(path: string): string {
  let anchor = normalizePath(path);
  const tail: string[] = [];
  while (!existsSync(anchor) && dirname(anchor) !== anchor) {
    tail.unshift(basename(anchor));
    anchor = dirname(anchor);
  }
  return join(realpathSync(anchor), ...tail);
}

export function workspacePath(path: string, root = projectRoot()): string {
  if (!isAbsolute(path)) return path;
  const local = relative(root, path);
  if (!local) return '.';
  return local === '..' || local.startsWith(`..${sep}`) || isAbsolute(local) ? path : local;
}

export function runLocalJson(args: string[]): unknown {
  const stdout = execFileSync(process.execPath, [require.resolve('tsx/cli'), join(__dirname, 'tasks.ts'), ...args], {
    cwd: projectRoot(),
    env: { ...process.env, CODEX_AGENT_ROOT: projectRoot() },
    stdio: ['ignore', 'pipe', 'pipe'],
  }).toString();
  return JSON.parse(stdout);
}

export function writeActiveMarker(markerPath: string, payload: object): void {
  mkdirSync(dirname(markerPath), { recursive: true });
  writeFileSync(markerPath, JSON.stringify(payload, null, 2));
}

export function activePlansRegistryPath(): string {
  return join(projectRoot(), ACTIVE_PLANS_REGISTRY);
}

export function loadActivePlansRegistry(): ActivePlansRegistry {
  const path = activePlansRegistryPath();
  if (!existsSync(path)) return { plans: {} };
  try {
    const parsed = JSON.parse(readFileSync(path, 'utf8')) as Partial<ActivePlansRegistry>;
    return { plans: parsed.plans ?? {} };
  } catch {
    return { plans: {} };
  }
}

export function writeActivePlansRegistry(registry: ActivePlansRegistry): void {
  const path = activePlansRegistryPath();
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, JSON.stringify(registry, null, 2));
}

export function upsertActivePlan(record: ActivePlanRecord): void {
  const registry = loadActivePlansRegistry();
  registry.plans[record.planName] = { ...record, outputDir: workspacePath(record.outputDir) };
  writeActivePlansRegistry(registry);
}

export function removeActivePlan(planName: string): void {
  const registry = loadActivePlansRegistry();
  if (!(planName in registry.plans)) return;
  delete registry.plans[planName];
  writeActivePlansRegistry(registry);
}

export function listActivePlans(kind?: ManagedPlanKind): ActivePlanRecord[] {
  const plans = Object.values(loadActivePlansRegistry().plans);
  return kind ? plans.filter((plan) => plan.kind === kind) : plans;
}

export function resolveActivePlan(kind: ManagedPlanKind, requestedPlanName?: string): ActivePlanRecord | null {
  const plans = listActivePlans(kind);
  if (requestedPlanName) return plans.find((plan) => plan.planName === requestedPlanName) ?? null;
  if (plans.length === 1) return plans[0]!;
  return null;
}

export function loadJsonFile<T>(path: string): T {
  return JSON.parse(readFileSync(path, 'utf8')) as T;
}

export function fileExists(path: string): boolean {
  return existsSync(path) && readFileSync(path, 'utf8').trim().length > 0;
}

export function parseJsonl(content: string, path: string): Record<string, unknown>[] {
  const lines = content.trimEnd().split(/\r?\n/);
  if (lines.at(-1)?.trim() === 'Status: COMPLETE') lines.pop();
  return lines.flatMap((line, index) => {
    if (!line.trim()) return [];
    try {
      const record: unknown = JSON.parse(line);
      if (!record || typeof record !== 'object' || Array.isArray(record)) throw new Error('expected a JSON object');
      return [record as Record<string, unknown>];
    } catch {
      throw new Error(`${path}:${index + 1}: expected one valid JSON object`);
    }
  });
}

export function fileHasMarker(path: string, marker: ManifestTaskRecord['completionMarker'] = 'exists', allowNotApplicable = false): boolean {
  if (!existsSync(path)) return false;
  if (marker === 'exists') return fileExists(path);
  const content = readFileSync(path, 'utf8').trimEnd();
  if (!content) return false;
  if (marker === 'json-status') {
    const legacy = /\r?\nStatus: COMPLETE$/.test(content);
    try {
      const payload = JSON.parse(legacy ? content.replace(/\r?\nStatus: COMPLETE$/, '') : content);
      return payload !== null && typeof payload === 'object' && !Array.isArray(payload)
        && (payload.status === 'complete' || legacy);
    } catch {
      return false;
    }
  }
  const lines = content.split(/\r?\n/).filter(Boolean);
  if (marker === 'status-line') {
    return (lines.at(-1) ?? '').trim() === 'Status: COMPLETE';
  }
  try {
    const parsed = parseJsonl(content, path).at(-1);
    return parsed?._summary === true && (parsed.status === 'complete'
      || allowNotApplicable && (parsed.status === 'not_applicable' || parsed.status === 'empty'));
  } catch {
    return false;
  }
}

export function summaryTasks(planName: string): SummaryTaskRecord[] {
  try {
    const summary = runLocalJson(['summary', '--plan', planName]) as { tasks?: SummaryTaskRecord[] };
    return summary.tasks ?? [];
  } catch {
    return [];
  }
}
