import { isAbsolute, posix, win32 } from 'path';

export type SpecFile = {
  path: string;
  op: 'create' | 'modify' | 'delete';
  required: true;
  symbolsRequired: string[];
  symbolsForbidden: string[];
};

export type SpecSection = {
  id: number;
  title: string;
  layer: string;
  phase: number;
  dependencies: number[];
  files: SpecFile[];
  requiredReads: string[];
  brief: string;
  role: string;
};

const workerRoles: Record<string, string[]> = {
  audit: ['auditor', 'silent-failure-hunter', 'log-auditor'],
  'test-assess': ['test-creator'],
  test: ['tester', 'test-resolver', 'scenario-writer', 'adw-scenario-writer'],
  live: ['live-runner', 'adw-tester'],
};
const buildLayers = new Set(['schema', 'service', 'route', 'component', 'hook', 'config', 'infra', 'contract']);
const empty = new Set(['', '—', '-', 'none']);

function fail(message: string): never {
  throw new Error(`Universal Spec: ${message}`);
}

function list(value: string): string[] {
  if (empty.has(value.toLowerCase().trim())) return [];
  return value.split(',').map(part => part.trim().replace(/^`|`$/g, '')).filter(Boolean);
}

function numericList(value: string, label: string): number[] {
  return list(value).map(value => {
    if (!/^\d+$/.test(value)) fail(`${label} must list numeric IDs: ${value}`);
    return Number(value);
  });
}

function isProjectPath(path: string): boolean {
  return !!path && path !== '.' && !isAbsolute(path) && !win32.isAbsolute(path)
    && !path.includes('\\') && !path.split('/').includes('..') && posix.normalize(path) === path;
}

function outsideFences(lines: string[]): string[] {
  let fence: string | undefined;
  return lines.map(line => {
    const marker = line.match(/^\s{0,3}(`{3,}|~{3,})/);
    if (marker && !fence) { fence = marker[1][0]; return ''; }
    if (marker && fence === marker[1][0]) { fence = undefined; return ''; }
    return fence ? '' : line;
  });
}

function headingIndex(lines: string[], title: RegExp): number {
  const index = lines.findIndex(line => title.test(line));
  if (index < 0) fail(`missing section matching ${title.source}`);
  return index;
}

export function parseUniversalSpec(spec: string): { context: string; sections: SpecSection[] } {
  const raw = spec.split(/\r?\n/);
  const lines = outsideFences(raw);
  const contextIndex = headingIndex(lines, /^##\s+1\.\s+Context\s*$/);
  const fileIndex = headingIndex(lines, /^##\s+2\.\s+File Manifest\s*$/);
  const sectionIndex = headingIndex(lines, /^##\s+3\.\s+Sections\s*$/);
  const constraintsIndex = headingIndex(lines, /^##\s+5\.\s+Constraints\s*$/);
  const phaseIndex = headingIndex(lines, /^##\s+4\.\s+Phase Structure\s*$/);
  if (!(contextIndex < fileIndex && fileIndex < sectionIndex && sectionIndex < phaseIndex && phaseIndex < constraintsIndex)) {
    fail('required headings are out of order');
  }

  const files = new Map<number, SpecFile>();
  const operations: Record<string, SpecFile['op']> = { NEW: 'create', MODIFY: 'modify', MODIFIED: 'modify', DELETE: 'delete', DELETED: 'delete' };
  for (const line of lines.slice(fileIndex + 1, sectionIndex)) {
    if (!/^\|\s*\d+\s*\|/.test(line)) continue;
    const [id, status, value, rawOp, required = '', forbidden = ''] = line.trim().slice(1, -1).split('|').map(cell => cell.trim());
    const file = value?.replace(/^`|`$/g, '') ?? '';
    const op = rawOp as SpecFile['op'];
    if (operations[status] !== op || !op) fail(`manifest row ${id} has inconsistent status and operation`);
    if (!isProjectPath(file)) fail(`manifest row ${id} needs a normalized project-relative path`);
    if (files.has(Number(id))) fail(`duplicate manifest row ${id}`);
    files.set(Number(id), { path: file, op, required: true, symbolsRequired: list(required), symbolsForbidden: list(forbidden) });
  }
  if (!files.size) fail('file manifest contains no entries');

  const sectionHeads = lines.flatMap((line, index) => {
    const match = index > sectionIndex && index < phaseIndex && line.match(/^###\s+(\d+)\.\s+(.+?)\s+\[([a-z-]+)\]\s*$/);
    return match ? [{ index, id: Number(match[1]), title: match[2], layer: match[3] }] : [];
  });
  if (!sectionHeads.length) fail('no executable sections');
  const sections = sectionHeads.map((head, index): SpecSection => {
    const end = sectionHeads[index + 1]?.index ?? phaseIndex;
    const visible = lines.slice(head.index + 1, end).join('\n');
    const field = (name: string) => visible.match(new RegExp(`^\\*\\*${name}:\\*\\*[ \\t]*(.*)$`, 'm'))?.[1]?.trim();
    if (field('Layer') !== head.layer) fail(`section ${head.id} layer disagrees with its heading`);
    const phase = field('Phase');
    if (!phase || !/^\d+$/.test(phase)) fail(`section ${head.id} needs a numeric phase`);
    const rawDependencies = field('Depends on');
    const rawRows = field('Manifest rows');
    if (!rawDependencies || !rawRows) fail(`section ${head.id} needs dependencies and manifest rows`);
    const dependencies = numericList(rawDependencies, 'Depends on');
    if (Number(phase) === 0 && dependencies.length) fail(`foundation section ${head.id} has dependencies`);
    const rows = numericList(rawRows, 'Manifest rows');
    if (!rows.length || rows.length > 3 || rows.length !== new Set(rows).size) fail(`section ${head.id} needs one to three distinct manifest rows`);
    const sectionFiles = rows.map(row => files.get(row) ?? fail(`section ${head.id} refers to unknown manifest row ${row}`));
    if (new Set(sectionFiles.map(entry => entry.path)).size !== sectionFiles.length) fail(`section ${head.id} repeats a file`);
    const requiredReads = list(field('Required reads') ?? '');
    if (requiredReads.some(path => !isProjectPath(path))) fail(`section ${head.id} requires a read outside the target workspace`);
    for (const heading of ['Intent', 'Work items', 'Acceptance criteria', 'Verification']) {
      if (field(heading) === undefined) fail(`section ${head.id} is missing ${heading}`);
    }
    const supportedRoles = workerRoles[head.layer] ?? (buildLayers.has(head.layer) ? ['builder'] : []);
    const namedRole = supportedRoles.find(role => head.title.toLowerCase().includes(role));
    const role = field('Role') ?? namedRole ?? supportedRoles[0];
    if (!supportedRoles.includes(role)) fail(`section ${head.id} has an invalid role for layer '${head.layer}'`);
    return {
      id: head.id, title: head.title, layer: head.layer, phase: Number(phase), dependencies, files: sectionFiles,
      brief: raw.slice(head.index, end).join('\n').trim(), role, requiredReads,
    };
  });

  const byId = new Map(sections.map(section => [section.id, section]));
  if (byId.size !== sections.length) fail('duplicate section ID');
  for (const section of sections) {
    for (const id of section.dependencies) {
      const dependency = byId.get(id);
      if (!dependency || dependency.phase > section.phase) fail(`section ${section.id} depends on an unknown or later section ${id}`);
    }
  }

  return { context: [...raw.slice(contextIndex, fileIndex), ...raw.slice(constraintsIndex)]
    .filter(line => line.trim() !== 'Status: COMPLETE').join('\n').trim(), sections };
}
