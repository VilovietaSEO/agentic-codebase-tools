#!/usr/bin/env tsx
import { Command } from 'commander';
import Database from 'better-sqlite3';
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'fs';
import { basename, dirname, join } from 'path';
import { fileHasMarker, listActivePlans, loadJsonFile, normalizePath, projectRoot, resourcePath, workspacePath, resolveActivePlan, upsertActivePlan, type ManifestTaskRecord } from './runner-helpers';

import { readFindingVerdicts } from './finding-verification';
import { acceptArtifactTasks, materializeArtifactTasks, readPlanSummary, taskDatabasePath } from './tasks';

type PhaseName = 'inventory' | 'diagnose' | 'plan' | 'issues' | 'spec';
type Mode = 'inventory' | 'audit' | 'spec' | 'expert';
type CompletionMarker = NonNullable<ManifestTaskRecord['completionMarker']>;

type ManifestTask = {
  taskId: string;
  template: string;
  outputPath: string;
  wave: string;
  dependsOn?: string[];
  completionMarker?: CompletionMarker;
  agentRole?: string;
};

type ManifestPhase = {
  name: PhaseName;
  taskKind: string;
  agentRole: string;
  completionMarker?: CompletionMarker;
  tasks: ManifestTask[];
};

type ArchitectureManifest = {
  kind: 'architecture';
  phases: ManifestPhase[];
};

type WaveLedgerEntry = {
  taskId: string;
  phase: PhaseName;
  wave: string;
  agentRole: string;
  template: string;
  outputPath: string;
  briefHash: string | null;
  threadId: string | null;
  attempt: number;
  status: 'pending' | 'dispatched' | 'completed' | 'failed';
  artifactStatus: 'missing' | 'complete' | 'incomplete';
  spawnedAt: string | null;
  completedAt: string | null;
  closureStatus?: 'pending' | 'closed';
};

type ResolvedTask = ManifestTask & {
  phase: PhaseName;
  taskKind: string;
  agentRole: string;
  completionMarker: CompletionMarker;
  dependsOn: string[];
};

const DEFAULT_ARCHITECTURE_ROOT = join('.agents', 'runs', 'architecture');
const MANIFEST_PATH = join('.agents', 'contracts', 'architecture.manifest.json');

function loadManifest(): ArchitectureManifest {
  return loadJsonFile<ArchitectureManifest>(resourcePath(MANIFEST_PATH));
}

function architectureRoot(root = projectRoot()): string {
  return join(root, DEFAULT_ARCHITECTURE_ROOT);
}

function latestRun(root = projectRoot()): string | null {
  const runsDir = architectureRoot(root);
  if (!existsSync(runsDir)) return null;
  const runs = readdirSync(runsDir, { withFileTypes: true }).filter((entry) => entry.isDirectory()).map((entry) => entry.name).sort();
  return runs.length ? join(runsDir, runs[runs.length - 1]!) : null;
}

function ensureRunDirectories(outputDir: string): void {
  for (const phase of ['inventory', 'diagnose', 'plan', 'issues', 'spec'] as PhaseName[]) {
    mkdirSync(join(outputDir, phase), { recursive: true });
  }
}

function defaultPlanName(outputDir: string): string {
  return `architecture-${basename(outputDir)}`;
}

function withLedger<T>(outputDir: string, change: (entries: WaveLedgerEntry[]) => T, write = false): T {
  const path = taskDatabasePath();
  mkdirSync(dirname(path), { recursive: true });
  const db = new Database(path, { timeout: 5000 });
  try {
    db.exec('CREATE TABLE IF NOT EXISTS architecture_ledgers (run_path TEXT PRIMARY KEY, entries TEXT NOT NULL)');
    const key = process.env.CODEX_TASK_DB ? outputDir : workspacePath(outputDir);
    const load = () => {
      const row = db.prepare('SELECT entries FROM architecture_ledgers WHERE run_path=?').get(key) as { entries: string } | undefined;
      if (row) return JSON.parse(row.entries) as WaveLedgerEntry[];
      const legacy = join(outputDir, 'architecture-wave-ledger.json');
      return existsSync(legacy) ? loadJsonFile<WaveLedgerEntry[]>(legacy) : [];
    };
    if (!write) return change(load());
    return db.transaction(() => {
      const entries = load();
      const result = change(entries);
      db.prepare(`INSERT INTO architecture_ledgers VALUES (?, ?)
        ON CONFLICT(run_path) DO UPDATE SET entries=excluded.entries`).run(key, JSON.stringify(entries));
      return result;
    }).immediate();
  } finally {
    db.close();
  }
}

function readLedger(outputDir: string): WaveLedgerEntry[] {
  return withLedger(outputDir, entries => entries);
}

function orchestratorDir(outputDir: string): string {
  return join(outputDir, 'orchestrator');
}

function writeOrchestratorJson(outputDir: string, name: string, payload: object): void {
  const targetDir = orchestratorDir(outputDir);
  mkdirSync(targetDir, { recursive: true });
  writeFileSync(join(targetDir, name), `${JSON.stringify(payload, null, 2)}\n`);
}

function resolveOutputDir(options: { outputDir?: string; latest?: boolean }): string {
  const outputDir = options.outputDir ? normalizePath(options.outputDir) : options.latest ? latestRun() : null;
  if (!outputDir) {
    console.error('No architecture output directory provided and no latest run found.');
    process.exit(1);
  }
  return outputDir;
}

function manifestTasksForMode(manifest: ArchitectureManifest, mode: Mode): ResolvedTask[] {
  const phases = manifest.phases.filter((phase) => mode !== 'inventory' || phase.name === 'inventory').filter((phase) => mode === 'spec' || phase.name !== 'spec' || mode === 'spec');
  const byPhase = new Map<PhaseName, ResolvedTask[]>();
  for (const phase of phases) {
    const resolved = phase.tasks.map((task) => ({
      ...task,
      phase: phase.name,
      taskKind: phase.taskKind,
      agentRole: task.agentRole ?? phase.agentRole,
      completionMarker: task.completionMarker ?? phase.completionMarker ?? 'exists',
      dependsOn: [...(task.dependsOn ?? [])],
    }));
    byPhase.set(phase.name, resolved);
  }
  const ordered = ['inventory', 'diagnose', 'plan', 'issues', 'spec'] as PhaseName[];
  for (let index = 0; index < ordered.length; index += 1) {
    const phase = ordered[index]!;
    const current = byPhase.get(phase);
    if (!current) continue;
    const priorTaskIds = ordered.slice(0, index).flatMap((prior) => byPhase.get(prior)?.map((task) => task.taskId) ?? []);
    for (const task of current) {
      task.dependsOn = [...new Set([...priorTaskIds, ...task.dependsOn])];
    }
  }
  return ordered.flatMap((phase) => byPhase.get(phase) ?? []);
}

function artifactComplete(outputDir: string, task: ResolvedTask, requireActionableScope = false): boolean {
  const path = join(outputDir, task.outputPath);
  if (!fileHasMarker(path, task.completionMarker, task.phase === 'inventory' || task.phase === 'diagnose')) return false;
  if (task.taskId !== 'issues:finding-verification') return true;
  try {
    const { coversMinor } = readFindingVerdicts(join(outputDir, 'issues/issues.jsonl'), path);
    return !requireActionableScope || coversMinor;
  } catch {
    return false;
  }
}

function artifactState(outputDir: string, task: ResolvedTask): WaveLedgerEntry['artifactStatus'] {
  if (artifactComplete(outputDir, task)) return 'complete';
  return existsSync(join(outputDir, task.outputPath)) ? 'incomplete' : 'missing';
}

function reconcileTasks(planName: string, outputDir: string, tasks: ResolvedTask[]): string[] {
  return acceptArtifactTasks(planName, tasks.filter(task => artifactComplete(outputDir, task, true)).map(task => ({
    taskId: task.taskId, path: join(outputDir, task.outputPath), dependsOn: task.dependsOn,
  })));
}

function taskById(tasks: ResolvedTask[], taskId: string): ResolvedTask | undefined {
  return tasks.find((task) => task.taskId === taskId);
}

function nextWaveState(summary: ReturnType<typeof readPlanSummary>, outputDir: string, tasks: ResolvedTask[]): {
  nextPhase: PhaseName | 'complete';
  runnableTaskIds: string[];
  waves: string[];
} {
  const runnable = new Set(summary.runnableTaskIds ?? []);
  const completedIds = new Set((summary.tasks ?? [])
    .filter((task) => task.status === 'completed').map((task) => task.taskId));
  const openWorkers = openWorkerTaskIds(outputDir);
  for (const phase of ['inventory', 'diagnose', 'plan', 'issues', 'spec'] as PhaseName[]) {
    const phaseTasks = tasks.filter((task) => task.phase === phase);
    if (!phaseTasks.length) continue;
    const completed = phaseTasks.every((task) => completedIds.has(task.taskId) && artifactComplete(outputDir, task));
    if (completed) continue;
    return {
      nextPhase: phase,
      runnableTaskIds: phaseTasks.filter((task) => runnable.has(task.taskId) && !openWorkers.has(task.taskId)).map((task) => task.taskId),
      waves: [...new Set(phaseTasks.map((task) => task.wave))],
    };
  }
  return { nextPhase: 'complete', runnableTaskIds: [], waves: [] };
}

function openWorkerTaskIds(outputDir: string): Set<string> {
  return new Set(readLedger(outputDir)
    .filter((entry) => entry.threadId && entry.closureStatus !== 'closed')
    .map((entry) => entry.taskId));
}

function phaseCompletionSummary(outputDir: string, tasks: ResolvedTask[]) {
  const phases = ['inventory', 'diagnose', 'plan', 'issues', 'spec'] as PhaseName[];
  return Object.fromEntries(phases.map((phase) => [phase, phaseStatus(outputDir, tasks, phase)]));
}

function cleanupCandidates(entries: WaveLedgerEntry[]): Array<{ taskId: string; threadId: string; phase: PhaseName; wave: string }> {
  return entries
    .filter((entry) => entry.status === 'completed')
    .filter((entry) => entry.closureStatus !== 'closed')
    .filter((entry): entry is WaveLedgerEntry & { threadId: string } => typeof entry.threadId === 'string' && entry.threadId.length > 0)
    .map((entry) => ({
      taskId: entry.taskId,
      threadId: entry.threadId,
      phase: entry.phase,
      wave: entry.wave,
    }));
}

function markPlanCompleted(planName: string, outputDir: string, mode: Mode): void {
  upsertActivePlan({
    planName,
    outputDir,
    kind: 'architecture',
    mode,
    status: 'completed',
    runner: 'architecture-runner',
    updatedAt: new Date().toISOString(),
  });
}

function seedLedger(outputDir: string, tasks: ResolvedTask[]): WaveLedgerEntry[] {
  return withLedger(outputDir, entries => {
    const current = new Map(entries.map(entry => [entry.taskId, entry]));
    const next = tasks.map((task) => current.get(task.taskId) ?? ({
      taskId: task.taskId, phase: task.phase, wave: task.wave, agentRole: task.agentRole,
      template: task.template, outputPath: task.outputPath, briefHash: null, threadId: null,
      attempt: 0, status: 'pending', artifactStatus: 'missing', spawnedAt: null, completedAt: null,
      closureStatus: 'closed',
    } satisfies WaveLedgerEntry));
    entries.splice(0, entries.length, ...next);
    return next;
  }, true);
}

function updateLedger(outputDir: string, taskId: string, mutate: (entry: WaveLedgerEntry) => void): WaveLedgerEntry[] {
  return withLedger(outputDir, entries => {
    const entry = entries.find(candidate => candidate.taskId === taskId);
    if (!entry) throw new Error(`Ledger entry missing for ${taskId}`);
    mutate(entry);
    return entries;
  }, true);
}

function checkWorker(entry: WaveLedgerEntry, threadId?: string): void {
  if (threadId && entry.threadId !== threadId) {
    throw new Error(`Stale worker result for ${entry.taskId}: ${threadId} is not the current thread.`);
  }
}

function phaseStatus(outputDir: string, tasks: ResolvedTask[], phase: PhaseName) {
  const phaseTasks = tasks.filter((task) => task.phase === phase);
  const missing = phaseTasks.filter((task) => !existsSync(join(outputDir, task.outputPath))).map((task) => task.outputPath);
  const incomplete = phaseTasks.filter((task) => existsSync(join(outputDir, task.outputPath)) && !artifactComplete(outputDir, task)).map((task) => task.outputPath);
  return {
    expected: phaseTasks.length,
    present: phaseTasks.length - missing.length,
    complete: phaseTasks.length - missing.length - incomplete.length,
    missing,
    incomplete,
  };
}

function validateManifest(manifest: ArchitectureManifest): string[] {
  const taskIds = new Set<string>();
  const errors: string[] = [];
  const tasks = manifest.phases.flatMap((phase) => phase.tasks.map((task) => ({ phase: phase.name, task })));
  for (const { task } of tasks) {
    if (taskIds.has(task.taskId)) errors.push(`Duplicate taskId: ${task.taskId}`);
    taskIds.add(task.taskId);
  }
  for (const { task } of tasks) {
    for (const dependency of task.dependsOn ?? []) {
      if (!taskIds.has(dependency)) errors.push(`Unknown dependency '${dependency}' in ${task.taskId}`);
    }
  }
  return errors;
}

function writeMarkers(planName: string, outputDir: string, mode: Mode): void {
  upsertActivePlan({
    planName,
    outputDir,
    kind: 'architecture',
    mode,
    status: 'active',
    runner: 'architecture-runner',
    updatedAt: new Date().toISOString(),
  });
}

function registeredOutputDir(path: string): string {
  const resolved = normalizePath(path);
  if (existsSync(resolved)) return resolved;
  // Older registrations stored an absolute path for this conventional run directory.
  const local = join(DEFAULT_ARCHITECTURE_ROOT, basename(path));
  return path.endsWith(local) && existsSync(normalizePath(local)) ? normalizePath(local) : resolved;
}

function resolveRegistryPlan(options: { outputDir?: string; latest?: boolean; planName?: string }) {
  const selected = options.outputDir || options.latest
    ? listActivePlans('architecture').find((plan) => registeredOutputDir(plan.outputDir) === resolveOutputDir(options)
      && (!options.planName || plan.planName === options.planName))
    : resolveActivePlan('architecture', options.planName);
  return selected ? { ...selected, outputDir: registeredOutputDir(selected.outputDir) } : null;
}

const program = new Command();
program.name('architecture-runner');

program
  .command('init')
  .requiredOption('--date <yyyy-mm-dd>')
  .requiredOption('--feature-slug <slug>')
  .option('--root <path>')
  .action((options: { date: string; featureSlug: string; root?: string }) => {
    const root = normalizePath(options.root ?? architectureRoot());
    const outputDir = join(root, `${options.date}-${options.featureSlug}`);
    ensureRunDirectories(outputDir);
    console.log(JSON.stringify({ created: true, outputDir }, null, 2));
  });

program
  .command('validate-manifest')
  .action(() => {
    const manifest = loadManifest();
    const errors = validateManifest(manifest);
    console.log(JSON.stringify({ success: errors.length === 0, errors }, null, 2));
    if (errors.length) process.exit(1);
  });

program
  .command('materialize')
  .requiredOption('--output-dir <path>')
  .option('--plan-name <name>')
  .option('--mode <mode>', 'inventory|audit|spec|expert', 'audit')
  .action((options: { outputDir: string; planName?: string; mode: Mode }) => {
    const outputDir = normalizePath(options.outputDir);
    const planName = options.planName ?? defaultPlanName(outputDir);
    ensureRunDirectories(outputDir);
    const tasks = manifestTasksForMode(loadManifest(), options.mode);
    materializeArtifactTasks(planName, tasks.map(task => ({
      ...task, subject: `Architecture ${task.phase}: ${task.taskId.split(':')[1]}`,
      template: `architecture/${task.template}`, outputPath: join(outputDir, task.outputPath),
    })));
    const reconciled = reconcileTasks(planName, outputDir, tasks).length;
    seedLedger(outputDir, tasks);
    writeMarkers(planName, outputDir, options.mode);
    console.log(JSON.stringify({ success: true, planName, mode: options.mode, outputDir, tasksCreatedOrVerified: tasks.length, reconciledCompletedTasks: reconciled }, null, 2));
  });

program
  .command('reconcile')
  .requiredOption('--output-dir <path>')
  .requiredOption('--plan-name <name>')
  .option('--mode <mode>', 'inventory|audit|spec|expert', 'audit')
  .action((options: { outputDir: string; planName: string; mode: Mode }) => {
    const outputDir = normalizePath(options.outputDir);
    const tasks = manifestTasksForMode(loadManifest(), options.mode);
    const reconciled = reconcileTasks(options.planName, outputDir, tasks).length;
    console.log(JSON.stringify({ success: true, planName: options.planName, outputDir, reconciledCompletedTasks: reconciled }, null, 2));
  });

program
  .command('dispatch-plan')
  .option('--details', 'Include dependency IDs in each job')
  .requiredOption('--plan-name <name>')
  .requiredOption('--output-dir <path>')
  .requiredOption('--phase <phase>')
  .option('--mode <mode>', 'inventory|audit|spec|expert', 'audit')
  .action((options: { planName: string; outputDir: string; phase: PhaseName; mode: Mode; details?: boolean }) => {
    const outputDir = normalizePath(options.outputDir);
    const tasks = manifestTasksForMode(loadManifest(), options.mode).filter((task) => task.phase === options.phase);
    const summary = readPlanSummary(options.planName);
    const runnable = new Set(summary.runnableTaskIds ?? []);
    const openWorkers = openWorkerTaskIds(outputDir);
    const jobs = tasks
      .filter((task) => runnable.has(task.taskId))
      .filter((task) => !openWorkers.has(task.taskId))
      .map((task) => ({
        taskId: task.taskId,
        agentType: task.agentRole,
        briefPath: resourcePath(join('.agents', 'skills', 'architecture', 'templates', task.template)),
        expectedOutput: join(outputDir, task.outputPath),
        ...(options.details ? { dependsOn: task.dependsOn } : {}),
        retryable: true,
        wave: task.wave,
      }));
    console.log(JSON.stringify({ success: true, planName: options.planName, phase: options.phase, jobs }, null, 2));
  });

program
  .command('record-dispatch')
  .requiredOption('--output-dir <path>')
  .requiredOption('--task-id <id>')
  .requiredOption('--thread-id <id>')
  .option('--brief-hash <hash>')
  .action((options: { outputDir: string; taskId: string; threadId: string; briefHash?: string }) => {
    const outputDir = normalizePath(options.outputDir);
    const entries = updateLedger(outputDir, options.taskId, (entry) => {
      if (entry.status === 'completed') throw new Error(`Task '${entry.taskId}' is already complete.`);
      if (entry.threadId && entry.closureStatus !== 'closed') {
        if (entry.threadId === options.threadId) return;
        throw new Error(`Task '${entry.taskId}' already has an open worker.`);
      }
      entry.threadId = options.threadId;
      entry.briefHash = options.briefHash ?? entry.briefHash;
      entry.attempt += 1;
      entry.status = 'dispatched';
      entry.spawnedAt = new Date().toISOString();
      entry.closureStatus = 'pending';
    });
    console.log(JSON.stringify({ success: true, entry: entries.find((entry) => entry.taskId === options.taskId) }, null, 2));
  });

program
  .command('record-result')
  .requiredOption('--output-dir <path>')
  .requiredOption('--task-id <id>')
  .requiredOption('--status <status>')
  .action((options: { outputDir: string; taskId: string; status: 'completed' | 'failed' | 'pending' }) => {
    const outputDir = normalizePath(options.outputDir);
    const entries = updateLedger(outputDir, options.taskId, (entry) => {
      entry.status = options.status === 'pending' ? 'pending' : options.status;
      if (options.status === 'completed') entry.completedAt = new Date().toISOString();
      if (options.status === 'pending') entry.closureStatus = entry.threadId ? 'pending' : 'closed';
    });
    console.log(JSON.stringify({ success: true, entry: entries.find((entry) => entry.taskId === options.taskId) }, null, 2));
  });

program
  .command('mark-closed')
  .requiredOption('--output-dir <path>')
  .requiredOption('--task-id <id>')
  .option('--thread-id <id>')
  .action((options: { outputDir: string; taskId: string; threadId?: string }) => {
    const outputDir = normalizePath(options.outputDir);
    const entries = updateLedger(outputDir, options.taskId, (entry) => {
      checkWorker(entry, options.threadId);
      entry.closureStatus = 'closed';
    });
    console.log(JSON.stringify({ success: true, entry: entries.find((entry) => entry.taskId === options.taskId) }, null, 2));
  });

program
  .command('reconcile-wave')
  .requiredOption('--plan-name <name>')
  .requiredOption('--output-dir <path>')
  .requiredOption('--phase <phase>')
  .option('--mode <mode>', 'inventory|audit|spec|expert', 'audit')
  .action((options: { planName: string; outputDir: string; phase: PhaseName; mode: Mode }) => {
    const outputDir = normalizePath(options.outputDir);
    const tasks = manifestTasksForMode(loadManifest(), options.mode).filter((task) => task.phase === options.phase);
    const reconciled = reconcileTasks(options.planName, outputDir, tasks).length;
    const completedTaskIds = new Set(readPlanSummary(options.planName).tasks.filter(row => row.status === 'completed').map(row => row.taskId));
    const artifactStates = new Map(tasks.map(task => [task.taskId, artifactState(outputDir, task)]));
    withLedger(outputDir, entries => {
      for (const entry of entries) {
        const artifact = artifactStates.get(entry.taskId);
        if (!artifact) continue;
        entry.artifactStatus = artifact;
        if (entry.artifactStatus === 'complete' && completedTaskIds.has(entry.taskId)) {
          entry.status = 'completed';
          entry.completedAt ??= new Date().toISOString();
        }
      }
    }, true);
    console.log(JSON.stringify({ success: true, planName: options.planName, phase: options.phase, reconciledCompletedTasks: reconciled, ledgerStore: workspacePath(taskDatabasePath()) }, null, 2));
  });

program
  .command('next-wave')
  .requiredOption('--plan-name <name>')
  .requiredOption('--output-dir <path>')
  .option('--mode <mode>', 'inventory|audit|spec|expert', 'audit')
  .action((options: { planName: string; outputDir: string; mode: Mode }) => {
    const outputDir = normalizePath(options.outputDir);
    const tasks = manifestTasksForMode(loadManifest(), options.mode);
    const next = nextWaveState(readPlanSummary(options.planName), outputDir, tasks);
    console.log(JSON.stringify({ success: true, ...next }, null, 2));
  });

program
  .command('consume-completion')
  .requiredOption('--plan-name <name>')
  .requiredOption('--output-dir <path>')
  .requiredOption('--task-id <id>')
  .option('--thread-id <id>')
  .option('--mode <mode>', 'inventory|audit|spec|expert', 'audit')
  .action((options: { planName: string; outputDir: string; taskId: string; threadId?: string; mode: Mode }) => {
    const outputDir = normalizePath(options.outputDir);
    const tasks = manifestTasksForMode(loadManifest(), options.mode);
    const task = taskById(tasks, options.taskId);
    if (!task) {
      console.error(JSON.stringify({ success: false, error: `Unknown task '${options.taskId}' for architecture manifest.` }, null, 2));
      process.exit(1);
    }

    const current = readLedger(outputDir).find(entry => entry.taskId === task.taskId);
    if (!current) throw new Error(`Ledger entry missing for ${task.taskId}`);
    checkWorker(current, options.threadId);
    if (current.threadId && !options.threadId) throw new Error(`Supply the recorded worker thread for '${task.taskId}'.`);
    if (current.threadId && current.closureStatus === 'closed' && current.status !== 'completed') {
      throw new Error(`Worker '${current.threadId}' has already closed without an accepted result.`);
    }
    const reconciled = reconcileTasks(options.planName, outputDir, [task]).length > 0;
    const summary = readPlanSummary(options.planName);
    const accepted = summary.tasks.some(row => row.taskId === task.taskId && row.status === 'completed');
    const artifactStatus = artifactState(outputDir, task);
    const entries = updateLedger(outputDir, task.taskId, (entry) => {
      checkWorker(entry, options.threadId);
      entry.artifactStatus = artifactStatus;
      if (artifactStatus === 'complete' && accepted) {
        entry.status = 'completed';
        entry.completedAt = entry.completedAt ?? new Date().toISOString();
      }
    });

    const next = nextWaveState(summary, outputDir, tasks);
    const phases = phaseCompletionSummary(outputDir, tasks);
    const cleanup = cleanupCandidates(entries);
    const state = {
      success: true,
      planName: options.planName,
      outputDir,
      taskId: task.taskId,
      taskPhase: task.phase,
      reconciledCompletedTask: reconciled,
      ledgerEntry: entries.find((entry) => entry.taskId === task.taskId) ?? null,
      nextAction: next.nextPhase === 'complete'
        ? { type: 'plan_complete' as const, phase: 'complete', runnableTaskIds: [], waves: [] }
        : { type: 'dispatch_next_wave' as const, phase: next.nextPhase, runnableTaskIds: next.runnableTaskIds, waves: next.waves },
      cleanupAction: cleanup.length
        ? { type: 'close_completed_agents' as const, candidates: cleanup }
        : { type: 'none' as const, candidates: [] },
      phases,
      summary: { counts: summary.counts },
      generatedAt: new Date().toISOString(),
    };

    writeOrchestratorJson(outputDir, 'next-action.json', state);
    if (next.nextPhase === 'complete') {
      markPlanCompleted(options.planName, outputDir, options.mode);
      writeOrchestratorJson(outputDir, 'plan-complete.json', state);
    }

    console.log(JSON.stringify(state, null, 2));
  });

program
  .command('status')
  .option('--details', 'Include full task records')
  .option('--output-dir <path>')
  .option('--plan-name <name>')
  .option('--latest', 'Use the latest architecture run under .agents/runs/architecture')
  .option('--mode <mode>', 'inventory|audit|spec|expert')
  .action((options: { outputDir?: string; planName?: string; latest?: boolean; mode?: Mode; details?: boolean }) => {
    const active = resolveRegistryPlan(options);
    const outputDir = active?.outputDir ?? resolveOutputDir(options);
    const planName = options.planName ?? active?.planName;
    const tasks = manifestTasksForMode(loadManifest(), options.mode ?? (active?.mode as Mode | undefined) ?? 'audit');
    const phases = ['inventory', 'diagnose', 'plan', 'issues', 'spec'] as PhaseName[];
    console.log(JSON.stringify({
      outputDir,
      planName,
      status: Object.fromEntries(phases.map((phase) => [phase, phaseStatus(outputDir, tasks, phase)])),
      summary: planName ? readPlanSummary(planName, options.details) : null,
      ledgerStore: workspacePath(taskDatabasePath()),
    }, null, 2));
  });

program
  .command('resume-plan')
  .option('--details', 'Include full task records and completed worker history')
  .option('--output-dir <path>')
  .option('--plan-name <name>')
  .option('--latest', 'Use the latest architecture run under .agents/runs/architecture')
  .option('--mode <mode>', 'inventory|audit|spec|expert')
  .action((options: { outputDir?: string; planName?: string; latest?: boolean; mode?: Mode; details?: boolean }) => {
    const active = resolveRegistryPlan(options);
    const outputDir = active?.outputDir ?? resolveOutputDir(options);
    const planName = options.planName ?? active?.planName ?? defaultPlanName(outputDir);
    const mode = options.mode ?? (active?.mode as Mode | undefined) ?? 'audit';
    const tasks = manifestTasksForMode(loadManifest(), mode);
    const phaseSummaries = (['inventory', 'diagnose', 'plan', 'issues', 'spec'] as PhaseName[]).map((phase) => ({ phase, ...phaseStatus(outputDir, tasks, phase) }));
    const summary = readPlanSummary(planName, options.details);
    const completedIds = new Set((summary.tasks ?? [])
      .filter((task) => task.status === 'completed').map((task) => task.taskId));
    const firstIncompletePhase = phaseSummaries.find((phase) => phase.complete < phase.expected
      || tasks.some((task) => task.phase === phase.phase && !completedIds.has(task.taskId)))?.phase ?? 'complete';
    console.log(JSON.stringify({
      outputDir,
      planName,
      mode,
      firstIncompletePhase,
      summary,
      ledger: readLedger(outputDir).filter(entry => options.details || entry.threadId && entry.closureStatus !== 'closed'),
      phases: phaseSummaries,
    }, null, 2));
  });

program
  .command('list-runs')
  .option('--root <path>')
  .action((options: { root?: string }) => {
    const root = normalizePath(options.root ?? architectureRoot());
    if (!existsSync(root)) {
      console.log(JSON.stringify({ runs: [] }, null, 2));
      return;
    }
    const runs = readdirSync(root, { withFileTypes: true }).filter((entry) => entry.isDirectory()).map((entry) => ({ name: entry.name, path: join(root, entry.name) })).sort((a, b) => a.name.localeCompare(b.name));
    console.log(JSON.stringify({ runs }, null, 2));
  });

program.parse(process.argv);
