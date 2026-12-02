const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { dirname, join } = require('node:path');
const Database = require('better-sqlite3');

const source = join(__dirname, '..');
const root = mkdtempSync(join(tmpdir(), 'adw-runtime-'));
const plan = 'runtime-smoke';
const planRoot = `.agents/runs/execution-integrity/${plan}`;
const requestPath = join(planRoot, 'runtime-request.json');
const env = { ...process.env, CODEX_AGENT_ROOT: root };
delete env.CODEX_TASK_DB;
delete env.CODEX_AUDIT_DB;

function cli(script, args, expected = 0) {
  const result = spawnSync(process.execPath, [require.resolve('tsx/cli'), join(source, '.agents/scripts', script + '.ts'), ...args], {
    cwd: root, env, encoding: 'utf8',
  });
  assert.equal(result.status, expected, result.stderr || result.stdout);
  return expected ? result.stderr : result.stdout.trim();
}

const run = (command, ...args) => JSON.parse(cli('task-orchestration-runner', [command, '--plan-name', plan, ...args]));

function write(path, content) {
  const full = join(root, path);
  mkdirSync(dirname(full), { recursive: true });
  writeFileSync(full, content + '\n');
}

function section(id, title, layer, phase, dependencies) {
  return `### ${id}. ${title} [${layer}]

**Layer:** ${layer}
**Phase:** ${phase}
**Depends on:** ${dependencies}
**Manifest rows:** 1

**Intent:** Verify the fixture path.
**Work items:** Follow the fixture scope.
**Acceptance criteria:** Confirm the persisted output.
**Verification:**
\`\`\`sh
node --check runtime.js
\`\`\``;
}

const spec = [
  '# Universal Spec', '## 1. Context', 'Synthetic runtime test.', '## 2. File Manifest',
  '| # | Status | Path | Operation | Symbols Required | Symbols Forbidden |', '|---|---|---|---|---|---|',
  '| 1 | NEW | runtime.js | create | ready | — |', '## 3. Sections',
  section(1, 'Write runtime state', 'service', 1, 'none'),
  section(2, 'Assess test coverage', 'test-assess', 2, '1'),
  section(3, 'Run checks', 'test', 2, '2'),
  '## 4. Phase Structure', '## 5. Constraints', 'Keep the fixture isolated.', 'Status: COMPLETE',
].join('\n');

try {
  const migration = () => JSON.parse(cli('audit-db', ['migrate']));
  assert.deepEqual(migration(), { migrated: true });
  const database = new Database(join(root, '.agents/data/audit.db'));
  database.exec(`
    INSERT INTO codebases (slug, name) VALUES ('fixture', 'Fixture');
    INSERT INTO audits (codebase_id) VALUES (1);
    INSERT INTO findings (audit_id, severity, category, title) VALUES (1, 'MAJOR', 'runtime', 'Fixture finding');
    DROP INDEX idx_findings_status;
    ALTER TABLE findings DROP COLUMN status;
  `);
  database.close();
  assert.deepEqual(migration(), { migrated: true });
  assert.deepEqual(migration(), { migrated: true });
  const migrated = new Database(join(root, '.agents/data/audit.db'), { readonly: true });
  assert.equal(migrated.prepare('SELECT status FROM findings').pluck().get(), 'open');
  assert.equal(migrated.pragma('integrity_check', { simple: true }), 'ok');
  assert.deepEqual(migrated.pragma('foreign_key_check'), []);
  migrated.close();

  const request = ['--journey', 'Fixture job retry and result', '--revision', 'fixture-source'];
  assert.equal(run('start-integrity', ...request).created, 30);
  assert.equal(run('start-integrity', ...request).created, 0);
  const saved = JSON.parse(readFileSync(join(root, requestPath), 'utf8'));
  const byId = new Map(saved.checks.map(check => ['integrity:' + check.id, check]));
  assert.equal(run('next-actions').readyCount, 13);
  let settled = 0;
  while (settled < 30) {
    const jobs = run('claim', '--limit', '20').jobs;
    assert.ok(jobs.length);
    if (!settled) assert.equal(jobs.length, 13);
    for (const job of jobs) {
      const check = byId.get(job.id);
      const attempt = ['--task-id', job.id, '--attempt', job.attempt];
      const brief = run('brief', ...attempt);
      const artifact = join(planRoot, check.output);
      const hash = createHash('sha256').update(spec + '\n').digest('hex');
      if (check.marker === 'spec-review') {
        write(artifact, `Attempt: ${job.attempt}\nSpec SHA256: wrong\nStatus: PASS`);
        assert.match(cli('task-orchestration-runner', ['consume', '--plan-name', plan, ...attempt], 1), /exact spec hash/);
        write(artifact, `Attempt: ${job.attempt}\nSpec SHA256: ${hash}\nStatus: PASS`);
      } else {
        const body = check.id === 'spec:universal-spec' ? spec
          : check.marker === 'jsonl-summary' ? '{"evidence":"fixture"}\n{"_summary":true,"status":"complete","count":1}'
          : check.marker === 'json-status' ? '{"status":"complete","revision":"fixture-source"}'
          : 'Fixture evidence\nStatus: COMPLETE';
        write(artifact, body);
        write(job.reportPath, `Attempt: ${job.attempt}\nStatus: COMPLETE`);
      }
      run('record-evidence', ...attempt, '--read', ...brief.requiredReads,
        ...(brief.filesExpected.length ? ['--mutation', artifact] : []));
      if (!settled) {
        write(artifact, '{"_summary":true,"status":"complete","count":5}');
        assert.match(cli('task-orchestration-runner', ['consume', '--plan-name', plan, ...attempt], 1), /exact record count/);
        write(artifact, '{"_summary":true,"status":"not_applicable","count":0,"reason":"No assistant in the fixture"}');
      }
      assert.equal(run('consume', ...attempt).status, 'completed');
      settled++;
    }
  }
  const handoff = ['convert-to-tasks', '--plan-name', 'runtime-remediation', '--plan-root', planRoot];
  assert.match(cli('task-orchestration-runner', handoff, 1), /Complete the runtime audit/);
  assert.equal(run('complete-execute-if-clean').status, 'complete');
  const reviewPath = join(planRoot, 'design/spec-review.md');
  const acceptedReview = readFileSync(join(root, reviewPath), 'utf8');
  write(reviewPath, 'Edited after review\n' + acceptedReview.trimEnd());
  assert.match(cli('task-orchestration-runner', handoff, 1), /accepted runtime handoff changed/);
  writeFileSync(join(root, reviewPath), acceptedReview);
  assert.equal(JSON.parse(cli('task-orchestration-runner', handoff)).created, 7);
  const remediate = (command, ...args) => JSON.parse(cli('task-orchestration-runner', [command, '--plan-name', 'runtime-remediation', ...args]));
  let implemented = 0;
  while (implemented < 7) {
    const jobs = remediate('claim', '--limit', '20').jobs;
    assert.ok(jobs.length);
    for (const job of jobs) {
      const attempt = ['--task-id', job.id, '--attempt', job.attempt];
      const brief = remediate('brief', ...attempt);
      if (job.role === 'builder') write('runtime.js', 'const ready = true;');
      const codeCheck = spawnSync(process.execPath, ['--check', 'runtime.js'], { cwd: root, encoding: 'utf8' });
      assert.equal(codeCheck.status, 0, codeCheck.stderr);
      remediate('record-evidence', ...attempt, '--read', ...brief.requiredReads,
        ...(job.role === 'builder' ? ['--mutation', 'runtime.js'] : []));
      const verdict = job.role === 'builder' ? 'Status: COMPLETE' : job.role === 'debt-triage' ? 'Triage: CLEAN' : 'Status: PASS';
      write(job.reportPath, `Attempt: ${job.attempt}\nVerification: node --check runtime.js passed\n${verdict}`);
      assert.equal(remediate('consume', ...attempt).status, 'completed');
      implemented++;
    }
  }
  assert.equal(remediate('complete-execute-if-clean').status, 'complete');
  assert.equal(readFileSync(join(root, 'runtime.js'), 'utf8').trim(), 'const ready = true;');
  console.log('Audit migration and 30-job runtime integrity fixture passed through reviewed remediation and final verification.');
} finally {
  rmSync(root, { recursive: true, force: true });
}
