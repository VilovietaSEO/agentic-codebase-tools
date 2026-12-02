import { createHash } from 'crypto';
import { readFileSync } from 'fs';
import { parseJsonl } from './runner-helpers';

export function findingId(record: Record<string, unknown>): string {
  const id = record.finding_signature ?? record.id;
  return typeof id === 'string' ? id : '';
}

export function isActionableSeverity(severity: unknown): boolean {
  return severity === 'CRITICAL' || severity === 'MAJOR' || severity === 'MINOR';
}

export function readFindingVerdicts(issuesPath: string, verificationPath: string) {
  const bytes = readFileSync(issuesPath);
  const issues = parseJsonl(bytes.toString('utf8'), issuesPath);
  const reviews = parseJsonl(readFileSync(verificationPath, 'utf8'), verificationPath);
  const summary = reviews.pop();
  const inputHash = createHash('sha256').update(bytes).digest('hex');
  if (summary?._summary !== true || summary.status !== 'complete' || summary.input_sha256 !== inputHash) {
    throw new Error('Finding verification must cite the current issues artifact hash.');
  }
  if (summary.scope !== undefined && summary.scope !== 'actionable') {
    throw new Error('Unknown finding verification scope.');
  }
  const coversMinor = summary.scope === 'actionable';

  const expected = new Map<string, string>();
  for (const issue of issues) {
    if (!isActionableSeverity(issue.severity)) continue;
    // Older artifacts verified only critical and major issues.
    if (issue.severity === 'MINOR' && !coversMinor) continue;
    const id = findingId(issue);
    if (!id || expected.has(id)) throw new Error('Issues selected for verification must have unique finding IDs.');
    expected.set(id, String(issue.severity));
  }

  const verdicts = new Map<string, 'confirmed' | 'refuted' | 'unresolved'>();
  for (const review of reviews) {
    const id = findingId(review);
    if (!expected.has(id) || verdicts.has(id) || typeof review.evidence !== 'string' || !review.evidence.trim()) {
      throw new Error(`Unexpected, duplicate, or unsupported review of finding '${id}'.`);
    }
    const verdict = review.verdict;
    if (verdict !== 'confirmed' && verdict !== 'refuted' && verdict !== 'unresolved') {
      throw new Error(`Invalid review verdict for finding '${id}'.`);
    }
    verdicts.set(id, verdict);
  }
  if (verdicts.size !== expected.size) throw new Error('Each finding in the verification scope requires one review verdict.');
  return { verdicts, coversMinor, severityById: expected };
}
