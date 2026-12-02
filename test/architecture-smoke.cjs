const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { spawn, spawnSync } = require('node:child_process');
const { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { basename, isAbsolute, join } = require('node:path');
const { performance } = require('node:perf_hooks');
const Database = require('better-sqlite3');

const source = join(__dirname, '..');
const scratch = mkdtempSync(join(tmpdir(), 'adw2-smoke-'));
let root = join(scratch, 'fresh checkout');
const cli = require.resolve('tsx/cli');
const manifestPath = '.agents/contracts/architecture.manifest.json';
const manifest = JSON.parse(readFileSync(join(source, manifestPath), 'utf8'));

function call(script, args, expectedStatus = 0) {
  const env = { ...process.env, CODEX_AGENT_ROOT: root };
  delete env.CODEX_TASK_DB;
  delete env.CODEX_AUDIT_DB;
  const result = spawnSync(process.execPath, [cli, join(source, '.agents/scripts', script + '.ts'), ...args], {
    cwd: root, env, encoding: 'utf8',
  });
  assert.equal(result.status, expectedStatus, result.stderr || result.stdout);
  return expectedStatus ? result.stderr : JSON.parse(result.stdout);
}

const runner = (...args) => call('architecture-runner', args);
const audit = (...args) => call('audit-db', args);
let output;

function planArgs() {
  return ['--mode', 'spec', '--plan-name', 'smoke', '--output-dir', output];
}

function jobs(phase) {
  return runner('dispatch-plan', ...planArgs(), '--phase', phase).jobs;
}

function save(job, text) {
  writeFileSync(job.expectedOutput, text + '\n');
}

function markerFor(phase, job) {
  const task = phase.tasks.find(item => item.taskId === job.taskId);
  return task.completionMarker ?? phase.completionMarker;
}

async function concurrentDispatches() {
  const run = runner('init', '--date', '2025-01-01', '--feature-slug', 'parallel').outputDir;
  const args = ['--plan-name', 'parallel', '--output-dir', run, '--mode', 'inventory'];
  runner('materialize', ...args);
  assert.equal(runner('dispatch-plan', ...args, '--phase', 'inventory', '--details').jobs[0].dependsOn.length, 0);
  const wave = runner('dispatch-plan', ...args, '--phase', 'inventory').jobs.slice(0, 20);
  assert.equal(wave[0].dependsOn, undefined);
  const env = { ...process.env, CODEX_AGENT_ROOT: root };
  delete env.CODEX_TASK_DB;
  await Promise.all(wave.map((job, index) => new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [cli, join(source, '.agents/scripts/architecture-runner.ts'),
      'record-dispatch', '--output-dir', run, '--task-id', job.taskId, '--thread-id', `worker-${index}`],
      { cwd: root, env, stdio: ['ignore', 'ignore', 'pipe'] });
    let error = '';
    child.stderr.on('data', chunk => { error += chunk; });
    child.on('error', reject);
    child.on('close', code => code === 0 ? resolve() : reject(new Error(error)));
  })));
  const saved = runner('resume-plan', '--plan-name', 'parallel');
  assert.equal(saved.ledger.length, 20);
  assert.equal(runner('dispatch-plan', ...args, '--phase', 'inventory').jobs.length, 15);
  const id = wave[0].taskId;
  runner('mark-closed', '--output-dir', run, '--task-id', id, '--thread-id', 'worker-0');
  runner('record-dispatch', '--output-dir', run, '--task-id', id, '--thread-id', 'retry');
  const stale = call('architecture-runner', ['consume-completion', ...args, '--task-id', id, '--thread-id', 'worker-0'], 1);
  assert.match(stale, /Stale worker result/);
  assert.equal(runner('resume-plan', '--plan-name', 'parallel').ledger.find(entry => entry.taskId === id).threadId, 'retry');
}

async function main() {
try {
  mkdirSync(join(root, '.agents/contracts'), { recursive: true });
  copyFileSync(join(source, manifestPath), join(root, manifestPath));
  assert.equal(runner('validate-manifest').success, true);
  output = runner('init', '--date', '2026-01-01', '--feature-slug', 'smoke').outputDir;
  const start = performance.now();
  assert.equal(runner('materialize', ...planArgs()).tasksCreatedOrVerified, 78);
  const firstMs = Math.round(performance.now() - start);

  const ledger = join(root, '.agents/data/tasks.db');
  const registry = JSON.parse(readFileSync(join(root, '.agents/active-plans.json'), 'utf8'));
  assert.equal(isAbsolute(registry.plans.smoke.outputDir), false);
  const task = jobs('inventory')[0];
  assert.equal(jobs('inventory').length, 35);
  runner('record-dispatch', '--output-dir', output, '--task-id', task.taskId, '--thread-id', 'fixture-worker');
  assert.equal(jobs('inventory').length, 34);

  save(task, '{"_summary":true,"status":"needs_more_context"}');
  assert.equal(runner('reconcile-wave', ...planArgs(), '--phase', 'inventory').reconciledCompletedTasks, 0);
  save(task, '{"_summary":true,"status":"not_applicable","reason":"The fixture has no matching declarations"}');
  const complete = runner('consume-completion', ...planArgs(), '--task-id', task.taskId, '--thread-id', 'fixture-worker');
  assert.equal(complete.reconciledCompletedTask, true);
  assert.equal(complete.summary.tasks, undefined);
  assert.equal(complete.cleanupAction.candidates[0].threadId, 'fixture-worker');
  runner('mark-closed', '--output-dir', output, '--task-id', task.taskId);
  assert.equal(existsSync(ledger), true);

  const moved = join(scratch, 'moved checkout');
  renameSync(root, moved);
  root = moved;
  output = join(root, '.agents/runs/architecture', basename(output));
  const afterMove = runner('resume-plan', '--latest');
  assert.equal(afterMove.planName, 'smoke');
  assert.equal(afterMove.mode, 'spec');
  assert.equal(afterMove.firstIncompletePhase, 'inventory');
  assert.equal(jobs('inventory').length, 34);

  const repeatStart = performance.now();
  assert.equal(runner('materialize', ...planArgs()).tasksCreatedOrVerified, 78);
  const repeatMs = Math.round(performance.now() - repeatStart);
  for (const phase of manifest.phases) {
    let wave;
    while ((wave = jobs(phase.name)).length) {
      for (const job of wave) {
        const marker = markerFor(phase, job);
        const summary = '{"_summary":true,"status":"complete"}';
        const issues = [
          { id: 'fixture-finding', severity: 'MAJOR', title: 'Fixture', path: 'src/example.ts', line: 1 },
          { id: 'minor-confirmed', severity: 'MINOR', title: 'Confirmed minor issue' },
          { id: 'minor-refuted', severity: 'MINOR', title: 'Refuted minor issue' },
          { id: 'informational', severity: 'NOTE', title: 'Informational record' },
        ];
        if (job.taskId === 'issues:finding-verification') {
          const inputSha = createHash('sha256').update(readFileSync(join(output, 'issues/issues.jsonl'))).digest('hex');
          save(job, [
            { id: 'fixture-finding', verdict: 'confirmed', evidence: 'src/example.ts:1' },
            { _summary: true, status: 'complete', input_sha256: inputSha },
          ].map(record => JSON.stringify(record)).join('\n'));
          assert.equal(runner('reconcile-wave', ...planArgs(), '--phase', phase.name).reconciledCompletedTasks, 0);
          save(job, [
            { id: 'fixture-finding', verdict: 'confirmed', evidence: 'src/example.ts:1' },
            { id: 'minor-confirmed', verdict: 'confirmed', evidence: 'src/example.ts:2' },
            { _summary: true, status: 'complete', scope: 'actionable', input_sha256: inputSha },
          ].map(record => JSON.stringify(record)).join('\n'));
          assert.equal(runner('reconcile-wave', ...planArgs(), '--phase', phase.name).reconciledCompletedTasks, 0);
        }
        const text = marker === 'json-status' ? '{"status":"complete"}'
          : marker === 'status-line' ? '# Fixture\nStatus: COMPLETE'
          : ['issues:issues', 'issues:issues-enriched'].includes(job.taskId) ? issues.map(record => JSON.stringify(record)).concat(summary).join('\n')
          : job.taskId === 'issues:finding-verification' ? [
            { id: 'fixture-finding', verdict: 'confirmed', evidence: 'src/example.ts:1' },
            { id: 'minor-confirmed', verdict: 'confirmed', evidence: 'src/example.ts:2' },
            { id: 'minor-refuted', verdict: 'refuted', evidence: 'src/example.ts:3' },
            { _summary: true, status: 'complete', scope: 'actionable', input_sha256: createHash('sha256').update(readFileSync(join(output, 'issues/issues.jsonl'))).digest('hex') },
          ].map(record => JSON.stringify(record)).join('\n')
          : summary;
        save(job, text);
      }
      assert.equal(runner('reconcile-wave', ...planArgs(), '--phase', phase.name).reconciledCompletedTasks, wave.length);
    }
  }
  assert.equal(runner('resume-plan', '--latest').firstIncompletePhase, 'complete');
  assert.equal(runner('status', '--latest', '--details').summary.tasks.length, 78);

  const ingest = ['architecture', 'ingest', '--codebase', 'fixture', '--feature', 'smoke', '--git-sha', 'fixture', '--output-dir', output, '--mode', 'spec'];
  const enrichedPath = join(output, 'issues/issues-enriched.jsonl');
  const enriched = readFileSync(enrichedPath, 'utf8');
  writeFileSync(enrichedPath, enriched.split('\n').filter(line => !line.includes('"id":"minor-confirmed"')).join('\n'));
  assert.match(call('audit-db', ingest, 1), /Missing confirmed issues.*minor-confirmed/);
  writeFileSync(enrichedPath, enriched);
  const first = audit(...ingest);
  const reply = audit(...ingest);
  assert.equal(first.findings_inserted, 2);
  assert.equal(first.minor, 1);
  assert.equal(first.audit_id, reply.audit_id);
  assert.equal(reply.replayed, true);
  assert.equal(isAbsolute(first.output_path), false);
  assert.equal(audit('audits', 'list', '--codebase', 'fixture').length, 1);
  assert.equal(audit('findings', 'list', '--codebase', 'fixture', '--severity', 'MAJOR').length, 1);
  assert.deepEqual(audit('findings', 'list', '--audit', String(first.audit_id), '--severity', 'MINOR').map(finding => finding.title), ['Confirmed minor issue']);

  const failedOutput = join(root, 'failed-audit');
  mkdirSync(join(failedOutput, 'issues'), { recursive: true });
  writeFileSync(join(failedOutput, 'issues/issues.jsonl'),
    '{"severity":"MAJOR","title":"First finding"}\n{"severity":"MAJOR","title":"Reject this finding"}\n{"_summary":true,"status":"complete"}\n');
  const malformedOutput = join(root, 'malformed-audit');
  mkdirSync(join(malformedOutput, 'issues'), { recursive: true });
  writeFileSync(join(malformedOutput, 'issues/issues.jsonl'),
    '{"severity":"MAJOR"\n{"_summary":true,"status":"complete"}\n');
  const malformed = call('audit-db', ingest.map(arg => arg === output ? malformedOutput : arg), 1);
  assert.match(malformed, /issues.jsonl:1/);
  const database = new Database(join(root, '.agents/data/audit.db'));
  try {
    database.exec(`CREATE TRIGGER reject_fixture_finding BEFORE INSERT ON findings
      WHEN NEW.title='Reject this finding' BEGIN SELECT RAISE(ABORT, 'fixture rollback'); END`);
    const failed = call('audit-db', ingest.map(arg => arg === output ? failedOutput : arg), 1);
    assert.match(failed, /fixture rollback/);
    assert.equal(database.prepare('SELECT COUNT(*) AS n FROM audits').get().n, 1);
    assert.equal(database.prepare('SELECT COUNT(*) AS n FROM findings').get().n, first.findings_inserted);
  } finally {
    database.close();
  }

  await concurrentDispatches();
  console.log(`78-task fixture passed. Materialize ${firstMs} ms, repeat ${repeatMs} ms, completion response ${Buffer.byteLength(JSON.stringify(complete))} bytes.`);
} finally {
  rmSync(scratch, { recursive: true, force: true });
}
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
