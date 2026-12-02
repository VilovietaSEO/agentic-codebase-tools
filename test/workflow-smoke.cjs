const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const { cpSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { isAbsolute, join } = require('node:path');
const Database = require('better-sqlite3');

const source = join(__dirname, '..');
const scratch = mkdtempSync(join(tmpdir(), 'adw2-workflow-'));
let root = join(scratch, 'checkout');
const cli = require.resolve('tsx/cli');
const name = 'fixture-plan';

function call(script, args, expected = 0) {
  const env = { ...process.env, CODEX_AGENT_ROOT: root };
  delete env.CODEX_AUDIT_DB;
  delete env.CODEX_TASK_DB;
  const result = spawnSync(process.execPath, [cli, join(source, '.agents/scripts', script + '.ts'), ...args],
    { cwd: root, env, encoding: 'utf8' });
  assert.equal(result.status, expected, result.stderr || result.stdout);
  return expected === 0 ? JSON.parse(result.stdout) : result.stderr;
}

const workflow = (...args) => call('workflow-runner', args);
const withPlan = (command, ...args) => workflow(command, '--plan-name', name, ...args);
const stage = (state, name) => state.stages.find(record => record.name === name).status;
function save(path, content) {
  writeFileSync(join(root, '.agents/runs', name, path), content + '\n');
}

try {
  mkdirSync(root);
  assert.equal(call('architecture-runner', ['validate-manifest']).success, true);
  assert.equal(workflow('validate-manifest').stages, 12);
  workflow('materialize', '--plan-name', 'shared-toolkit', '--enable-research');
  const sharedResearch = workflow('status', '--plan-name', 'shared-toolkit', '--details').stages.find(record => record.name === 'research');
  assert.equal(sharedResearch.templatePath, join(source, '.agents/skills/workflow/workers/researcher.md'));

  mkdirSync(join(root, '.agents/contracts'), { recursive: true });
  cpSync(join(source, '.agents/contracts/workflow.manifest.json'), join(root, '.agents/contracts/workflow.manifest.json'));
  cpSync(join(source, '.agents/skills/workflow'), join(root, '.agents/skills/workflow'), { recursive: true });
  assert.equal(workflow('validate-manifest').stages, 12);

  assert.equal(withPlan('probe', '--codebase', 'fixture').freshness, 'missing');
  const simple = workflow('materialize', '--plan-name', 'simple');
  assert.deepEqual(simple.skippedStages, ['trace', 'research', 'review-runtime', 'review-trust', 'review-data', 'review-ui']);
  assert.equal(simple.tasksCreatedOrVerified, 6);

  const auditRoot = join(root, '.agents/runs/architecture/fixture');
  mkdirSync(join(auditRoot, 'issues'), { recursive: true });
  writeFileSync(join(auditRoot, 'issues/issues-enriched.jsonl'),
    '{"severity":"MAJOR","title":"Fixture","path":"src/example.ts","line":1}\n{"_summary":true,"status":"complete"}\n');
  const receipt = call('audit-db', ['architecture', 'ingest', '--codebase', 'fixture', '--feature', 'billing', '--git-sha', 'fixture', '--output-dir', auditRoot]);
  const other = join(root, '.agents/runs/architecture/profile');
  mkdirSync(join(other, 'issues'), { recursive: true });
  cpSync(join(auditRoot, 'issues/issues-enriched.jsonl'), join(other, 'issues/issues-enriched.jsonl'));
  call('audit-db', ['architecture', 'ingest', '--codebase', 'fixture', '--feature', 'profile', '--git-sha', 'other', '--output-dir', other]);
  const context = withPlan('probe', '--codebase', 'fixture', '--feature', 'billing', '--git-sha', 'fixture');
  assert.equal(context.freshness, 'current');
  assert.equal(context.latest_audit_id, receipt.audit_id);
  assert.equal(isAbsolute(context.latest_output_path), false);
  assert.equal(JSON.parse(readFileSync(join(root, '.agents/runs', name, 'design/findings-major.json'), 'utf8'))[0].title, 'Fixture');
  const db = new Database(join(root, '.agents/data/audit.db'));
  try {
    db.prepare("UPDATE audits SET created_at=datetime('now', '-8 days') WHERE id=?").run(receipt.audit_id);
  } finally { db.close(); }
  assert.equal(withPlan('probe', '--codebase', 'fixture', '--feature', 'billing').freshness, 'stale');
  assert.equal(withPlan('probe', '--codebase', 'fixture', '--feature', 'billing', '--git-sha', 'different').freshness, 'revision_mismatch');

  assert.equal(withPlan('materialize', '--enable-trace', '--enable-research', '--review', 'runtime', 'data').tasksCreatedOrVerified, 10);
  const research = withPlan('status', '--details').stages.find(record => record.name === 'research');
  assert.equal(research.agentRole, 'researcher');
  assert.equal(research.template, 'workflow/workers/researcher.md');
  assert.equal(research.templatePath, join(root, '.agents/skills/workflow/workers/researcher.md'));
  save('design/architecture-context-probe.md', 'Probe completed\nStatus: COMPLETE');
  save('design/preflight.md', 'Trace and research proposed\nStatus: COMPLETE');
  save('design/context-acquisition.md', 'Architecture evidence reconciled\nStatus: COMPLETE');
  save('design/design-draft.md', 'Fixture design\nStatus: COMPLETE');
  save('spec/universal-spec.md', '# Initial fixture spec\nStatus: COMPLETE');
  assert.equal(stage(withPlan('materialize'), 'trace'), 'waiting');
  save('design/preflight.md', 'Preflight: CONFIRMED\nStatus: COMPLETE');
  let state = withPlan('materialize');
  assert.equal(stage(state, 'trace'), 'ready');
  assert.equal(stage(state, 'research'), 'ready');
  assert.equal(stage(state, 'context-acquisition'), 'waiting');

  save('design/trace.md', 'Trace complete\nStatus: COMPLETE');
  assert.equal(stage(withPlan('materialize'), 'context-acquisition'), 'waiting');
  save('design/research.md', 'Status: NEEDS_MORE_CONTEXT');
  assert.equal(stage(withPlan('materialize'), 'research'), 'blocked');
  assert.equal(stage(withPlan('materialize'), 'context-acquisition'), 'waiting');
  save('design/research.md', 'Research complete\nStatus: COMPLETE');
  state = withPlan('materialize');
  assert.equal(state.status, 'in_progress');
  assert.equal(stage(state, 'review-runtime'), 'ready');
  assert.equal(stage(state, 'review-data'), 'ready');
  assert.equal(stage(state, 'spec-review'), 'waiting');
  save('design/review-runtime.md', `Spec SHA256: ${state.specSha256}\nSTATUS: PASS`);
  assert.equal(stage(withPlan('materialize'), 'spec-review'), 'waiting');
  save('design/review-data.md', `Spec SHA256: ${state.specSha256}\nSTATUS: PASS`);
  assert.equal(stage(withPlan('materialize'), 'spec-review'), 'ready');
  save('design/spec-review.md', `Spec SHA256: ${state.specSha256}\nSTATUS: FAIL`);
  assert.equal(withPlan('materialize').status, 'in_progress');
  save('design/spec-review.md', `Spec SHA256: ${state.specSha256}\nSTATUS: PASS`);
  assert.equal(withPlan('materialize').status, 'ready_for_handoff');

  save('spec/universal-spec.md', '# Revised fixture spec\nStatus: COMPLETE');
  state = withPlan('status');
  assert.equal(state.status, 'in_progress');
  save('design/spec-review.md', `Spec SHA256: ${state.specSha256}\nSTATUS: PASS`);
  assert.equal(withPlan('materialize').status, 'in_progress');
  save('design/review-runtime.md', `Spec SHA256: ${state.specSha256}\nSTATUS: PASS`);
  save('design/review-data.md', `Spec SHA256: ${state.specSha256}\nSTATUS: PASS`);
  assert.equal(withPlan('materialize').status, 'ready_for_handoff');

  const moved = join(scratch, 'moved checkout');
  renameSync(root, moved);
  root = moved;
  const resumed = withPlan('status');
  assert.equal(resumed.status, 'ready_for_handoff');
  assert.equal(resumed.planRoot, join(root, '.agents/runs', name));
  assert.deepEqual(resumed.skippedStages, ['review-trust', 'review-ui']);
  console.log('Planning fixture passed. Audit freshness, optional prerequisites, spec review, and relocation verified.');
} finally {
  rmSync(scratch, { recursive: true, force: true });
}
