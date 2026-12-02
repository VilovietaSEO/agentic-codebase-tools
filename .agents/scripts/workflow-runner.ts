#!/usr/bin/env tsx
import { execFileSync } from 'child_process';
import { createHash } from 'crypto';
import { mkdirSync, readFileSync, writeFileSync } from 'fs';
import { join } from 'path';
import { Command } from 'commander';
import { fileExists, fileHasMarker, loadActivePlansRegistry, loadJsonFile, normalizePath, projectRoot, resourcePath, upsertActivePlan, workspacePath } from './runner-helpers';
import { acceptArtifactTasks, materializeArtifactTasks, readPlanSummary } from './tasks';

type Stage = {
  name: string;
  taskId: string;
  taskKind: string;
  agentRole: string;
  template: string;
  outputPath: string;
  completionMarker: 'status-line';
  dependsOn?: string[];
  optional?: boolean;
  requiredFor?: string;
};

type AuditRow = { id: number; feature_name: string | null; output_path: string | null; status: string; created_at: string; git_sha: string | null };
type Evidence = { audits: AuditRow[]; critical: unknown[]; major: unknown[]; glossary: unknown[]; decisions: unknown[] };

const manifestPath = '.agents/contracts/workflow.manifest.json';
const specPath = 'spec/universal-spec.md';
const reviewPath = 'design/spec-review.md';
const week = 7 * 24 * 60 * 60 * 1000;

function loadStages(): Stage[] {
  return loadJsonFile<{ stages: Stage[] }>(resourcePath(manifestPath)).stages;
}

function stageTemplate(stage: Stage): string {
  return resourcePath(join('.agents', 'skills', stage.template));
}

function planRoot(name: string, specified?: string): string {
  const saved = savedPlan(name);
  if (saved && specified && normalizePath(specified) !== normalizePath(saved.outputDir)) {
    throw new Error(`Plan '${name}' already uses ${saved.outputDir}.`);
  }
  return normalizePath(specified ?? saved?.outputDir ?? join('.agents', 'runs', name));
}

function savedPlan(name: string) {
  const saved = loadActivePlansRegistry().plans[name];
  if (saved && saved.kind !== 'workflow') throw new Error(`'${name}' is registered as a ${saved.kind} plan.`);
  return saved;
}

function activeStages(stages: Stage[], enabled: Set<string>) {
  const selected = stages.filter(stage => !stage.optional || enabled.has(stage.name));
  return selected.map(stage => ({
    ...stage, dependsOn: [...(stage.dependsOn ?? []), ...selected.filter(optional => optional.requiredFor === stage.name).map(optional => optional.taskId)],
  }));
}

function specHash(root: string): string | null {
  const path = join(root, specPath);
  return fileExists(path) ? createHash('sha256').update(readFileSync(path)).digest('hex') : null;
}

function stageOutput(root: string, stage: Stage, hash: string | null): 'accepted' | 'missing' | 'blocked' | 'needs_revision' {
  const path = join(root, stage.outputPath);
  if (!fileExists(path)) return 'missing';
  const lines = readFileSync(path, 'utf8').trimEnd().split(/\r?\n/);
  const final = lines.at(-1);
  const isReview = stage.name === 'spec-review' || stage.name.startsWith('review-');
  if (!isReview) {
    if (final?.startsWith('Status: NEEDS_MORE_CONTEXT')) return 'blocked';
    if (final !== 'Status: COMPLETE') return 'missing';
    return stage.name === 'preflight' && !lines.includes('Preflight: CONFIRMED') ? 'missing' : 'accepted';
  }
  if (!hash || !lines.includes(`Spec SHA256: ${hash}`)) return 'missing';
  if (final === 'STATUS: FAIL') return 'needs_revision';
  return final === 'STATUS: PASS' ? 'accepted' : 'missing';
}

function report(name: string, root: string, stages: Stage[], enabled: Set<string>, details = false) {
  const summary = readPlanSummary(name, details);
  const savedStates = new Map(summary.tasks.map(task => [task.taskId, task.status]));
  const selected = activeStages(stages, enabled);
  const hash = specHash(root);
  const accepted = new Set<string>();
  const states = selected.map(stage => {
    const output = stageOutput(root, stage, hash);
    const dependenciesReady = stage.dependsOn.every(id => accepted.has(id));
    if (output === 'accepted' && dependenciesReady && savedStates.get(stage.taskId) === 'completed') accepted.add(stage.taskId);
    return {
      name: stage.name, output: stage.outputPath,
      status: accepted.has(stage.taskId) ? 'complete' : !dependenciesReady ? 'waiting'
        : output === 'blocked' || output === 'needs_revision' ? output : 'ready',
      ...(details ? { taskId: stage.taskId, agentRole: stage.agentRole, template: stage.template, templatePath: stageTemplate(stage), output } : {}),
    };
  });
  return {
    planName: name, planRoot: root, status: accepted.size === selected.length ? 'ready_for_handoff' : 'in_progress',
    skippedStages: stages.filter(stage => stage.optional && !enabled.has(stage.name)).map(stage => stage.name),
    stages: states, specSha256: hash, ...(details ? { summary } : {}),
  };
}

const program = new Command().name('workflow-runner');

program.command('validate-manifest').action(() => {
  const stages = loadStages();
  const ids = new Set<string>();
  for (const stage of stages) {
    if (ids.has(stage.taskId) || stage.dependsOn?.some(id => !ids.has(id))) {
      throw new Error(`Duplicate or out-of-order workflow stage '${stage.taskId}'.`);
    }
    if (!fileExists(stageTemplate(stage))) {
      throw new Error(`Missing workflow reference: ${stage.template}`);
    }
    ids.add(stage.taskId);
  }
  console.log(JSON.stringify({ success: true, stages: stages.length }));
});

program.command('probe')
  .requiredOption('--plan-name <name>')
  .option('--plan-root <path>')
  .requiredOption('--codebase <slug>')
  .option('--feature <feature>')
  .option('--git-sha <revision>')
  .action((options: { planName: string; planRoot?: string; codebase: string; feature?: string; gitSha?: string }) => {
    const root = planRoot(options.planName, options.planRoot);
    const design = join(root, 'design');
    mkdirSync(design, { recursive: true });
    const json = execFileSync(process.execPath, [
      require.resolve('tsx/cli'), join(__dirname, 'audit-db.ts'), 'architecture', 'context', '--codebase', options.codebase,
      ...(options.feature ? ['--feature', options.feature] : []),
      ...(options.gitSha ? ['--git-sha', options.gitSha] : []),
    ], { cwd: projectRoot(), encoding: 'utf8', maxBuffer: 32 * 1024 * 1024 });
    const evidence = JSON.parse(json) as Evidence;
    const latest = evidence.audits[0];
    const anchored = latest?.output_path ? normalizePath(latest.output_path) : null;
    const age = latest ? Date.now() - Date.parse(latest.created_at.replace(' ', 'T') + 'Z') : NaN;
    const hasArchitectureContext = Boolean(anchored && fileHasMarker(join(anchored, 'issues', 'issues-enriched.jsonl'), 'jsonl-summary'));
    const context = {
      latest_audit_id: latest?.id ?? null,
      latest_output_path: anchored ? workspacePath(anchored) : null,
      latest_git_sha: latest?.git_sha ?? null,
      latest_feature: latest?.feature_name ?? null,
      requested_feature: options.feature ?? null,
      requested_git_sha: options.gitSha ?? null,
      latest_status: latest?.status ?? null,
      has_architecture_context: hasArchitectureContext,
      freshness: !latest ? 'missing' : !hasArchitectureContext ? 'artifacts_missing' : options.gitSha && latest.git_sha !== options.gitSha ? 'revision_mismatch' : !Number.isFinite(age) || age > week ? 'stale' : 'current',
      files: { audits: 'audits.json', critical: 'findings-critical.json', major: 'findings-major.json', glossary: 'glossary.json', decisions: 'decisions.json' },
    };
    for (const key of Object.keys(context.files) as Array<keyof Evidence>) {
      writeFileSync(join(design, context.files[key]), JSON.stringify(evidence[key], null, 2) + '\n');
    }
    writeFileSync(join(design, 'architecture-context.json'), JSON.stringify(context, null, 2) + '\n');
    console.log(JSON.stringify(context));
  });

program.command('materialize')
  .requiredOption('--plan-name <name>')
  .option('--plan-root <path>')
  .option('--enable-trace')
  .option('--enable-research')
  .option('--review <lane...>', 'Select applicable review lanes: runtime, trust, data, ui')
  .action((options: { planName: string; planRoot?: string; enableTrace?: boolean; enableResearch?: boolean; review?: string[] }) => {
    const root = planRoot(options.planName, options.planRoot);
    const saved = savedPlan(options.planName);
    const reviews = options.review ?? [];
    if (reviews.some(name => !['runtime', 'trust', 'data', 'ui'].includes(name))) throw new Error('Unknown specialist review lane.');
    const requested = ['trace', 'research'].filter(name => name === 'trace' ? options.enableTrace : options.enableResearch)
      .concat(reviews.map(name => `review-${name}`));
    if (saved?.optionalStages && requested.length && requested.some(name => !saved.optionalStages!.includes(name))) {
      throw new Error('The confirmed optional stage selection is already recorded for this plan.');
    }
    const enabled = new Set(saved?.optionalStages ?? requested);
    const stages = loadStages();
    const selected = activeStages(stages, enabled);
    mkdirSync(join(root, 'design'), { recursive: true });
    mkdirSync(join(root, 'spec'), { recursive: true });
    materializeArtifactTasks(options.planName, selected.map(stage => ({
      ...stage, subject: `Workflow ${stage.name}`, outputPath: join(root, stage.outputPath),
    })));
    // Only accept stages with a continuous chain of current evidence, even after a resumed run.
    const eligible = new Set<string>();
    const hash = specHash(root);
    const artifacts = selected.filter(stage => {
      if (!stage.dependsOn.every(id => eligible.has(id)) || stageOutput(root, stage, hash) !== 'accepted') return false;
      eligible.add(stage.taskId);
      return true;
    }).map(stage => ({ ...stage, path: join(root, stage.outputPath) }));
    const reconciled = acceptArtifactTasks(options.planName, artifacts).length;
    const state = report(options.planName, root, stages, enabled);
    upsertActivePlan({
      planName: options.planName, outputDir: root, kind: 'workflow', mode: 'workflow',
      status: state.status === 'ready_for_handoff' ? 'completed' : 'active',
      runner: 'workflow-runner', updatedAt: new Date().toISOString(),
      optionalStages: [...enabled],
    });
    console.log(JSON.stringify({ ...state, tasksCreatedOrVerified: selected.length, reconciledCompletedTasks: reconciled }));
  });

program.command('status')
  .requiredOption('--plan-name <name>')
  .option('--plan-root <path>')
  .option('--details')
  .action((options: { planName: string; planRoot?: string; details?: boolean }) => {
    const root = planRoot(options.planName, options.planRoot);
    console.log(JSON.stringify(report(options.planName, root, loadStages(),
      new Set(savedPlan(options.planName)?.optionalStages ?? []), options.details)));
  });

program.parse();
