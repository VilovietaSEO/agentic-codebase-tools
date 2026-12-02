const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, symlinkSync, unlinkSync, writeFileSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { dirname, join, resolve } = require('node:path');

const source = join(__dirname, '..');
const scratch = mkdtempSync(join(tmpdir(), 'adw2-orchestration-'));
let root = join(scratch, 'workspace');
const cli = require.resolve('tsx/cli');
const plan = 'execution-smoke';
const planRoot = () => join(root, '.agents/runs', plan);

function call(script, args, status = 0) {
  const env = { ...process.env, CODEX_AGENT_ROOT: root };
  delete env.CODEX_TASK_DB;
  delete env.CODEX_AUDIT_DB;
  const result = spawnSync(process.execPath, [cli, join(source, '.agents/scripts', script + '.ts'), ...args], {
    cwd: root, env, encoding: 'utf8',
  });
  assert.equal(result.status, status, result.stderr || result.stdout);
  return status ? result.stderr : JSON.parse(result.stdout);
}

const run = (command, ...args) => call('task-orchestration-runner', [command, '--plan-name', plan, ...args]);
const claim = limit => run('claim', '--limit', String(limit)).jobs;
const state = () => run('next-actions');

function write(path, text) {
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, text + '\n');
}

function section(id, title, layer, phase, dep, rows, role) {
  return [
    `### ${id}. ${title} [${layer}]`, '', `**Layer:** ${layer}`, `**Phase:** ${phase}`,
    `**Depends on:** ${dep}`, `**Manifest rows:** ${rows}`, ...(role ? [`**Role:** ${role}`] : []), '',
    '**Intent:** Exercise this part of the fixture.', '**Work items:** Complete the exact file task.',
    '**Acceptance criteria:** The expected file and symbol exist.', '**Verification:**',
    '```sh', 'node -e "process.exit(0)"', '```', '',
  ].join('\n');
}

function spec(rows, sections) {
  return [
    '# Universal Spec', '## 1. Context', 'Three isolated fixture files.', '## 2. File Manifest',
    '| # | Status | Path | Operation | Symbols Required | Symbols Forbidden |', '|---|---|---|---|---|---|',
    ...rows, '## 3. Sections', ...sections, '## 4. Phase Structure', '## 5. Constraints', 'Preserve unrelated files.',
  ].join('\n');
}

function report(job, verdict) {
  write(resolve(root, job.reportPath), `Attempt: ${job.attempt}\nVerification: fixture exercised\n${verdict}`);
}

function logReads(job) {
  const row = run('brief', '--task-id', job.id, '--attempt', job.attempt);
  assert.equal(row.id, job.id);
  if (row.requiredReads.length) run('record-evidence', '--task-id', job.id, '--attempt', job.attempt, '--read', ...row.requiredReads);
  return row;
}

function finish(job, verdict, change) {
  const row = logReads(job);
  if (change) {
    for (const file of row.filesExpected) write(resolve(root, file.path), change);
    if (row.filesExpected.length) run('record-evidence', '--task-id', job.id, '--attempt', job.attempt, '--mutation', ...row.filesExpected.map(file => file.path));
  }
  report(job, verdict);
  return run('consume', '--task-id', job.id, '--attempt', job.attempt);
}

try {
  mkdirSync(root, { recursive: true });
  const specPath = join(planRoot(), 'spec/universal-spec.md');
  const rows = ['| 1 | NEW | left.js | create | left | — |', '| 2 | NEW | right.js | create | right | — |',
    '| 3 | NEW | combined.js | create | combined | — |'];
  const sections = [
    section(1, 'Left', 'service', 1, 'none', '1'), section(2, 'Right', 'service', 1, 'none', '2'),
    section(3, 'Combine', 'service', 1, '1, 2', '3'),
    section(4, 'Assess tests', 'test-assess', 2, '3', '3'), section(5, 'Run tests', 'test', 2, '4', '3'),
  ];
  write(specPath, spec(rows, sections) + '\nStatus: COMPLETE');
  const body = readFileSync(specPath);
  const hash = createHash('sha256').update(body).digest('hex');
  write(join(planRoot(), 'design/spec-review.md'), 'Spec SHA256: wrong\nSTATUS: PASS');
  assert.match(call('task-orchestration-runner', ['convert-to-tasks', '--plan-name', plan], 1), /exact spec SHA-256/);

  const conflict = join(root, 'collision.md');
  write(conflict, spec(rows, [sections[0], section(2, 'Also Left', 'service', 1, 'none', '1')]));
  assert.match(call('task-orchestration-runner', ['validate-spec', '--spec', conflict], 1), /Write ownership overlaps/);
  write(join(planRoot(), 'design/spec-review.md'), `Spec SHA256: ${hash}\nSTATUS: PASS`);
  mkdirSync(join(root, '.agents/contracts'), { recursive: true });
  copyFileSync(join(source, '.agents/contracts/workflow.manifest.json'), join(root, '.agents/contracts/workflow.manifest.json'));
  call('workflow-runner', ['materialize', '--plan-name', plan]);
  assert.match(call('task-orchestration-runner', ['convert-to-tasks', '--plan-name', plan], 1), /Planning has not accepted/);
  for (const file of ['architecture-context-probe', 'preflight', 'context-acquisition', 'design-draft']) {
    write(join(planRoot(), `design/${file}.md`), file === 'preflight' ? 'Preflight: CONFIRMED\nStatus: COMPLETE' : 'Status: COMPLETE');
  }
  assert.equal(call('workflow-runner', ['materialize', '--plan-name', plan]).status, 'ready_for_handoff');
  assert.equal(run('convert-to-tasks').created, 11);
  assert.equal(run('convert-to-tasks').created, 0);
  const compactBytes = Buffer.byteLength(JSON.stringify(state()));
  const fullBytes = Buffer.byteLength(JSON.stringify(call('tasks', ['summary', '--plan', plan])));
  assert.ok(compactBytes < fullBytes);
  assert.deepEqual(state().ready.map(job => job.id), ['exec:section-1', 'exec:section-2']);

  const [left, right] = claim(2);
  assert.equal(claim(2).length, 0);
  assert.match(call('task-orchestration-runner', ['record-evidence', '--plan-name', plan, '--task-id', left.id,
    '--attempt', left.attempt, '--mutation', 'right.js'], 1), /outside the assigned file contract/);
  run('bind-worker', '--task-id', left.id, '--attempt', left.attempt, '--thread', 'fixture-left');
  assert.equal(run('next-actions', '--details').jobs.find(job => job.id === left.id).thread, 'fixture-left');
  assert.match(call('tasks', ['start', '--plan', plan, '--task-id', 'exec:section-3'], 1), /task-orchestration runner/);
  report(left, 'Status: COMPLETE');
  assert.match(call('task-orchestration-runner', ['consume', '--plan-name', plan, '--task-id', left.id, '--attempt', left.attempt], 1), /evidence is incomplete/);
  const external = join(scratch, 'external.js');
  write(external, 'const left = 0;');
  symlinkSync(external, join(root, 'left.js'), 'file');
  assert.match(call('task-orchestration-runner', ['consume', '--plan-name', plan, '--task-id', left.id, '--attempt', left.attempt], 1), /Write target changed scope/);
  unlinkSync(join(root, 'left.js'));
  assert.equal(finish(left, 'Status: COMPLETE', 'const left = 1;').status, 'completed');
  const [reviewLeft] = claim(1);
  assert.equal(reviewLeft.id, 'exec:review-1');
  assert.equal(finish(reviewLeft, 'Status: FAIL').status, 'needs_revision');
  assert.equal(finish(right, 'Status: COMPLETE', 'const right = 2;').status, 'completed');
  const [reviewRight] = claim(1);
  assert.equal(reviewRight.id, 'exec:review-2');
  finish(reviewRight, 'Status: PASS');
  assert.equal(state().state, 'blocked');

  run('retry', '--task-id', reviewLeft.id, '--attempt', reviewLeft.attempt, '--reason', 'Correct the left output identified by review');
  const [leftRetry] = claim(1);
  assert.equal(leftRetry.id, left.id);
  assert.notEqual(leftRetry.attempt, left.attempt);
  assert.match(call('task-orchestration-runner', ['consume', '--plan-name', plan, '--task-id', left.id, '--attempt', left.attempt], 1), /Stale or unknown attempt/);
  finish(leftRetry, 'Status: COMPLETE', 'const left = 3;');
  finish(claim(1)[0], 'Status: PASS');
  const [combined] = claim(1);
  assert.equal(combined.id, 'exec:section-3');
  finish(combined, 'Status: COMPLETE', 'const combined = 5;');
  finish(claim(1)[0], 'Status: PASS');

  const moved = join(scratch, 'moved workspace');
  renameSync(root, moved);
  root = moved;
  const [phaseOne] = claim(1);
  assert.equal(phaseOne.id, 'exec:triage-1');
  finish(phaseOne, 'Triage: CLEAN');
  const [assess] = claim(1);
  assert.equal(assess.role, 'test-creator');
  finish(assess, 'Status: PASS');
  const [tester] = claim(1);
  assert.equal(tester.role, 'tester');
  finish(tester, 'Status: FAIL');

  const amendment = join(planRoot(), 'test-correction.md');
  write(amendment, spec(['| 1 | NEW | coverage.test.js | create | coverage | — |'],
    [section(1, 'Repair test coverage', 'test', 0, 'none', '1', 'test-resolver')]));
  assert.equal(run('attach-follow-up', '--task-id', tester.id, '--attempt', tester.attempt, '--spec', amendment).followUpTasks, 4);
  assert.equal(state().ready.some(job => job.id === tester.id), false);
  finish(claim(1)[0], 'Status: RESOLVED', 'const coverage = true;');
  finish(claim(1)[0], 'Status: PASS');
  finish(claim(1)[0], 'Triage: CLEAN');
  finish(claim(1)[0], 'Triage: CLEAN');
  const [retest] = claim(1);
  assert.equal(retest.id, tester.id);
  finish(retest, 'Status: PASS');
  finish(claim(1)[0], 'Triage: CLEAN');
  finish(claim(1)[0], 'Triage: CLEAN');
  assert.equal(state().state, 'converged');
  assert.equal(run('complete-execute-if-clean').status, 'complete');
  assert.equal(state().state, 'complete');
  assert.equal(existsSync(join(planRoot(), 'agent-outputs/planner/final-triage-report.md')), true);
  console.log('Task Orchestration fixture passed. Parallel claim, paired review, follow-up, relocation, and final gates verified.');
  console.log(`Coordinator payload: ${compactBytes} bytes. Full task-store summary: ${fullBytes} bytes.`);
} finally {
  rmSync(scratch, { recursive: true, force: true });
}
