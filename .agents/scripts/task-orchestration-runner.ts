#!/usr/bin/env tsx
import { execFileSync } from 'child_process';
import { createHash } from 'crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'fs';
import { basename, dirname, isAbsolute, join, relative, resolve, sep } from 'path';
import { Command } from 'commander';
import { loadActivePlansRegistry, normalizePath, physicalPath, projectRoot, workspacePath } from './runner-helpers';
import { attachExecutionFollowUp, bindExecutionWorker, claimExecution, executionBrief, executionState, finishExecution, recordExecutionEvidence, registerExecution, retryExecution, settleExecution, type ExecutionTask } from './tasks';
import { integrityHandoffHash, integrityTaskId, readIntegrityRequest, startIntegrity, validateIntegrityArtifact } from './execution-integrity';
import { parseUniversalSpec, type SpecSection } from './universal-spec';

const finalId = 'exec:final-triage';
const specFile = 'spec/universal-spec.md';
const specReview = 'design/spec-review.md';
const workerLimit = 20;

function reviewMatches(planRoot: string, hash: string) {
  const lines = readFileSync(join(planRoot, specReview), 'utf8').trimEnd().split(/\r?\n/);
  return /^status: pass$/i.test(lines.at(-1) ?? '') && lines.includes(`Spec SHA256: ${hash}`);
}

function readSpec(root: string) {
  const text = readFileSync(join(root, specFile), 'utf8');
  return { text, hash: createHash('sha256').update(text).digest('hex') };
}

function trustedPlanRoot(name: string, specified?: string) {
  const saved = loadActivePlansRegistry().plans[name];
  if (saved && saved.kind !== 'workflow' && saved.kind !== 'task-orchestration') {
    throw new Error(`Plan '${name}' is already owned by ${saved.kind}.`);
  }
  const root = normalizePath(specified ?? saved?.outputDir ?? join('.agents/runs', name));
  if (saved && normalizePath(saved.outputDir) !== root) throw new Error('The plan root differs from the saved handoff.');
  return { root, saved };
}

function validatePlanName(name: string): void {
  if (!/^[a-z0-9][a-z0-9_-]*$/i.test(name)) throw new Error('Use one project-local plan name with letters, numbers, dashes, or underscores.');
}

function assertPlanningHandoff(name: string, root: string, hash: string, managedPlanning: boolean): void {
  if (!reviewMatches(root, hash)) throw new Error('A passing review of the exact spec SHA-256 is required.');
  if (!managedPlanning) return;
  const result = JSON.parse(execFileSync(process.execPath, [require.resolve('tsx/cli'), join(__dirname, 'workflow-runner.ts'),
    'status', '--plan-name', name, '--plan-root', root], { cwd: projectRoot(), encoding: 'utf8' }));
  if (result.status !== 'ready_for_handoff' || result.specSha256 !== hash) {
    throw new Error('Planning has not accepted this spec and its selected specialist reviews.');
  }
}

function isWriter(section: SpecSection) {
  return ['builder', 'test-resolver', 'scenario-writer', 'adw-scenario-writer'].includes(section.role);
}

function requireTestPipeline(sections: SpecSection[]): void {
  if (!sections.some(section => section.role === 'builder')) return;
  const last = Math.max(...sections.map(section => section.phase));
  const final = sections.filter(section => section.phase === last);
  if (!final.some(section => section.role === 'test-creator')
    || !final.some(section => ['tester', 'live-runner', 'adw-tester'].includes(section.role))) {
    throw new Error('The final phase needs test assessment and test execution for implementation work.');
  }
}

function compile(planRoot: string, sections: SpecSection[], prefix = 'exec', outputRoot = planRoot): ExecutionTask[] {
  const jobId = (section: SpecSection) => `${prefix}:section-${section.id}`;
  const reviewId = (section: SpecSection) => `${prefix}:review-${section.id}`;
  const terminal = (section: SpecSection) => isWriter(section) ? reviewId(section) : jobId(section);
  const triageId = (phase: number) => `${prefix}:triage-${phase}`;
  const bySection = new Map(sections.map(section => [section.id, section]));
  const phases = [...new Set(sections.map(section => section.phase))].sort((a, b) => a - b);
  const jobs: ExecutionTask[] = [];
  const sharedContext = workspacePath(join(planRoot, 'AGENT_SYSTEM.md'));
  const reports = (id: string, file = 'report.md') => workspacePath(join(outputRoot, 'agent-outputs', id.replaceAll(':', '-'), file));

  for (const [index, phase] of phases.entries()) {
    const work = sections.filter(section => section.phase === phase);
    const sourceWork = work.filter(section => isWriter(section) && !['test', 'live'].includes(section.layer));
    const audits = work.filter(section => section.layer === 'audit');
    const assessment = work.filter(section => section.layer === 'test-assess');
    const previous = index ? [triageId(phases[index - 1])] : [];
    for (const section of work) {
      const id = jobId(section);
      const writer = isWriter(section);
      const checks = ['audit', 'test-assess', 'test', 'live'].includes(section.layer);
      const prerequisites = [
        ...previous,
        ...section.dependencies.map(dep => terminal(bySection.get(dep)!)),
        ...(checks ? sourceWork.map(terminal) : []),
        ...(['test-assess', 'test', 'live'].includes(section.layer) ? audits.map(terminal) : []),
        ...(['test', 'live'].includes(section.layer) ? assessment.map(terminal) : []),
      ];
      const reportPath = reports(id, writer ? 'build-summary.md' : 'report.md');
      jobs.push({
        id, subject: section.title, role: section.role, phase, layer: section.layer, kind: 'work',
        dependencies: [...new Set(prerequisites)], files: writer ? section.files : [],
        requiredReads: [...new Set([sharedContext, ...section.requiredReads,
          ...section.files.filter(file => writer ? file.op !== 'create' : file.op !== 'delete').map(file => file.path)])],
        reportPath,
        description: [section.brief, '## Assigned manifest entries', ...section.files.map(file =>
          `- ${file.op} ${file.path}; required symbols: ${file.symbolsRequired.join(', ') || 'none'}; forbidden symbols: ${file.symbolsForbidden.join(', ') || 'none'}`),
        `Shared context: ${sharedContext}`, `Write report: ${reportPath}`].join('\n'),
      });
      if (writer) {
        const reviewPath = reports(reviewId(section));
        jobs.push({
          id: reviewId(section), subject: `Review: ${section.title}`, role: 'task-reviewer', phase, layer: section.layer,
          kind: 'review', dependencies: [id], files: [], pairedBuilder: id, reportPath: reviewPath,
          requiredReads: [sharedContext, reportPath, ...section.files.filter(file => file.op !== 'delete').map(file => file.path)],
          description: `Review ${id} against its exact task brief, file contract, and evidence. Read ${reportPath}, inspect the changes, and check the specified acceptance and relevant regressions. Write ${reviewPath}. Do not change source files.`,
        });
      }
    }
    const id = triageId(phase);
    jobs.push({
      id, subject: `Phase ${phase} triage`, role: 'debt-triage', phase, layer: 'audit', kind: 'triage',
      dependencies: work.map(terminal), files: [], requiredReads: [sharedContext], reportPath: reports(id),
      description: `Read the Phase ${phase} reports and task notes. Account for every consequential finding and any follow-up. Save ${reports(id)} with the phase verdict.`,
    });
  }
  const phase = phases.at(-1)! + 1;
  const finalReport = workspacePath(join(outputRoot, 'agent-outputs/planner/final-triage-report.md'));
  jobs.push({
    id: prefix === 'exec' ? finalId : `${prefix}:final-triage`, subject: 'Final triage and static verification', role: 'debt-triage', phase, layer: 'audit', kind: 'triage',
    dependencies: phases.map(triageId), files: [], requiredReads: [sharedContext], reportPath: finalReport,
    description: `Reconcile remaining signals and run the target repository’s applicable static checks. Record results and open issues in ${finalReport}.`,
  });
  validateGraph(jobs);
  return jobs;
}

function validateGraph(jobs: ExecutionTask[]): void {
  const byId = new Map(jobs.map(job => [job.id, job]));
  const ancestors = new Map<string, Set<string>>();
  const visiting = new Set<string>();
  function walk(id: string): Set<string> {
    const cached = ancestors.get(id);
    if (cached) return cached;
    if (visiting.has(id)) throw new Error(`Dependency cycle at '${id}'.`);
    const job = byId.get(id);
    if (!job) throw new Error(`Unknown dependency '${id}'.`);
    visiting.add(id);
    const deps = new Set(job.dependencies.flatMap(dep => [dep, ...walk(dep)]));
    visiting.delete(id);
    ancestors.set(id, deps);
    return deps;
  }
  for (const job of jobs) walk(job.id);

  const target = physicalPath(projectRoot());
  const authors = new Map<string, ExecutionTask[]>();
  for (const job of jobs) {
    for (const file of job.files) {
      const physical = physicalPath(file.path);
      const relativePath = relative(target, physical);
      if (!relativePath || relativePath === '..' || relativePath.startsWith(`..${sep}`) || isAbsolute(relativePath)) {
        throw new Error(`Write target '${file.path}' resolves outside the project.`);
      }
      for (const prior of authors.get(physical) ?? []) {
        if (!walk(job.id).has(prior.id) && !walk(prior.id).has(job.id)) {
          throw new Error(`Write ownership overlaps for ${file.path}: ${prior.id} and ${job.id}. Declare a dependency.`);
        }
      }
      authors.set(physical, [...(authors.get(physical) ?? []), job]);
    }
  }
}

function writePlanArtifacts(root: string, name: string, hash: string, context: string, jobs: ExecutionTask[]): void {
  const planner = join(root, 'agent-outputs', 'planner');
  mkdirSync(planner, { recursive: true });
  writeFileSync(join(root, 'AGENT_SYSTEM.md'), `# ${name}\n\nSpec SHA256: ${hash}\n\n${context}\n`);
  writeFileSync(join(planner, '00_intake_manifest.md'), `# Intake\n\nReviewed spec: ${specFile}\n\nSHA-256: ${hash}\n`);
  const graph = jobs.map(job => `- ${job.id} · phase ${job.phase} · ${job.role} · waits for ${job.dependencies.join(', ') || 'none'}`).join('\n');
  writeFileSync(join(planner, '01_phase_structure.md'), `# Phase structure\n\n${graph}\n`);
  writeFileSync(join(root, `${name}.md`), `# ${name}\n\n${jobs.length} managed tasks. See the intake, phase structure, and current runner state.\n`);
}

function requireFrozen(name: string) {
  const state = executionState(name);
  const root = normalizePath(state.planRoot);
  if (state.jobs[0]?.id.startsWith('integrity:')) {
    readIntegrityRequest(root, state.specHash);
    return state;
  }
  if (readSpec(root).hash !== state.specHash || !reviewMatches(root, state.specHash)) {
    throw new Error('The reviewed spec or its review changed since compilation. Resolve the handoff before further execution.');
  }
  return state;
}

const program = new Command().name('task-orchestration-runner');

program.command('start-integrity').requiredOption('--plan-name <name>').requiredOption('--journey <text>')
  .requiredOption('--revision <revision>').option('--architecture <path>').option('--graph <path>')
  .action(({ planName, journey, revision, architecture, graph }) => {
    validatePlanName(planName);
    console.log(JSON.stringify(startIntegrity(planName, journey, revision, architecture, graph)));
  });

program.command('validate-spec').requiredOption('--spec <path>').action(({ spec }) => {
  const parsed = parseUniversalSpec(readFileSync(normalizePath(spec), 'utf8'));
  const graph = compile('.agents/runs/validation', parsed.sections);
  console.log(JSON.stringify({ success: true, sections: parsed.sections.length, tasks: graph.length }));
});

program.command('convert-to-tasks').requiredOption('--plan-name <name>').option('--plan-root <path>')
  .action(({ planName, planRoot }) => {
    validatePlanName(planName);
    const { root, saved } = trustedPlanRoot(planName, planRoot);
    if (existsSync(join(root, 'runtime-request.json'))) {
      const audit = requireFrozen(basename(root));
      if (!audit.completed || normalizePath(audit.planRoot) !== root || planName === basename(root)) {
        throw new Error('Complete the runtime audit and use a distinct implementation plan name.');
      }
      if (audit.handoffHash !== integrityHandoffHash(root)) throw new Error('The accepted runtime handoff changed after review.');
    }
    const spec = readSpec(root);
    assertPlanningHandoff(planName, root, spec.hash, saved?.kind === 'workflow');
    const parsed = parseUniversalSpec(spec.text);
    const jobs = compile(root, parsed.sections);
    requireTestPipeline(parsed.sections);
    const created = registerExecution(planName, root, spec.hash, jobs);
    writePlanArtifacts(root, planName, spec.hash, parsed.context, jobs);
    console.log(JSON.stringify({ plan: planName, sections: parsed.sections.length, tasks: jobs.length, created }));
  });

program.command('next-actions').alias('status').requiredOption('--plan-name <name>').option('--details')
  .action(({ planName, details }) => {
    const state = requireFrozen(planName);
    const info = state.jobs.filter(job => job.runnable);
    const running = state.jobs.filter(job => job.status === 'in_progress').map(job => job.id);
    const ready = info.slice(0, Math.max(0, workerLimit - running.length)).map(({ id, role }) => ({ id, role }));
    const blocked = state.jobs.filter(job => job.status === 'needs_revision');
    const converged = state.jobs.every(job => job.status === 'completed');
    console.log(JSON.stringify({ plan: planName, state: state.completed ? 'complete' : converged ? 'converged'
      : ready.length ? 'ready' : running.length ? 'waiting' : 'blocked', ready, readyCount: info.length, running,
    blockedCount: blocked.length, blocked: blocked.slice(0, workerLimit).map(({ id, error }) => ({ id, error })),
    ...(details ? { jobs: state.jobs, planRoot: state.planRoot, specHash: state.specHash } : {}) }));
  });

program.command('claim').requiredOption('--plan-name <name>').option('--limit <count>', 'Free worker slots', '1')
  .action(({ planName, limit }) => {
    requireFrozen(planName);
    const count = Number(limit);
    if (!Number.isInteger(count) || count < 1 || count > workerLimit) throw new Error(`Worker slots must be 1–${workerLimit}.`);
    console.log(JSON.stringify({ plan: planName, jobs: claimExecution(planName, count, workerLimit) }));
  });

program.command('brief').requiredOption('--plan-name <name>').requiredOption('--task-id <id>').requiredOption('--attempt <token>')
  .action(({ planName, taskId, attempt }) => {
    console.log(JSON.stringify(executionBrief(planName, taskId, attempt)));
  });

program.command('record-evidence').requiredOption('--plan-name <name>').requiredOption('--task-id <id>')
  .requiredOption('--attempt <token>').option('--read <path...>').option('--mutation <path...>')
  .action(({ planName, taskId, attempt, read, mutation }) => {
    if (!read?.length && !mutation?.length) throw new Error('Supply at least one read or mutation.');
    console.log(JSON.stringify(recordExecutionEvidence(planName, taskId, attempt, read ?? [], mutation ?? [])));
  });

program.command('bind-worker').requiredOption('--plan-name <name>').requiredOption('--task-id <id>')
  .requiredOption('--attempt <token>').requiredOption('--thread <id>')
  .action(({ planName, taskId, attempt, thread }) => {
    bindExecutionWorker(planName, taskId, attempt, thread);
    console.log(JSON.stringify({ taskId, thread }));
  });

program.command('consume').requiredOption('--plan-name <name>').requiredOption('--task-id <id>').requiredOption('--attempt <token>')
  .action(({ planName, taskId, attempt }) => {
    const state = requireFrozen(planName);
    const root = normalizePath(state.planRoot);
    const check = taskId.startsWith('integrity:')
      ? readIntegrityRequest(root, state.specHash).find(candidate => integrityTaskId(candidate.id) === taskId)
      : undefined;
    const validate = check ? (lines: string[]) => validateIntegrityArtifact(root, check, lines) : undefined;
    console.log(JSON.stringify({ taskId, ...settleExecution(planName, taskId, attempt, validate) }));
  });

program.command('retry').requiredOption('--plan-name <name>').requiredOption('--task-id <id>')
  .requiredOption('--attempt <token>').requiredOption('--reason <reason>')
  .action(({ planName, taskId, attempt, reason }) => {
    requireFrozen(planName);
    console.log(JSON.stringify({ requeued: retryExecution(planName, taskId, attempt, reason) }));
  });

program.command('attach-follow-up').requiredOption('--plan-name <name>').requiredOption('--task-id <id>')
  .requiredOption('--attempt <token>').requiredOption('--spec <path>')
  .action(({ planName, taskId, attempt, spec }) => {
    const state = requireFrozen(planName);
    if (state.jobs[0]?.id.startsWith('integrity:')) throw new Error('Retry the runtime evidence task or hand off an accepted remediation spec.');
    const path = normalizePath(spec);
    const root = normalizePath(state.planRoot);
    const text = readFileSync(path, 'utf8');
    const key = createHash('sha256').update(taskId + '\0' + text).digest('hex').slice(0, 12);
    const prefix = `exec:follow-up-${key}`;
    const outputRoot = join(root, 'follow-ups', key);
    const parsed = parseUniversalSpec(text);
    const graph = compile(root, parsed.sections, prefix, outputRoot);
    const count = attachExecutionFollowUp(planName, taskId, attempt, graph, `${prefix}:final-triage`);
    console.log(JSON.stringify({ plan: planName, blockedTask: taskId, followUpTasks: count, source: workspacePath(path) }));
  });

program.command('complete-execute-if-clean').requiredOption('--plan-name <name>').action(({ planName }) => {
  requireFrozen(planName);
  finishExecution(planName);
  console.log(JSON.stringify({ plan: planName, status: 'complete' }));
});

program.parse();
