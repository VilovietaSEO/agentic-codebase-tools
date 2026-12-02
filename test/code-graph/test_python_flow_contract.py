import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[2] / "code-graph"


class PythonFlowContractTest(unittest.TestCase):
    def test_stdout_flow_requires_captured_result_and_reachable_assignment(self):
        source = '''import { execFile, spawn } from 'node:child_process';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { z } from 'zod';
const launch = promisify(execFile);
const script = join(dirname(fileURLToPath(import.meta.url)), 'job.py');
const Output = z.object({ result: z.string() });
async function stream() {
  const { stdout } = await spawn('python3', [script]);
  return Output.parse(JSON.parse(stdout));
}
async function exclusive(flag: boolean) {
  let stdout: string;
  if (flag) {
    ({ stdout } = await launch('python3', [script]));
  } else {
    return Output.parse(JSON.parse(stdout));
  }
}
async function optional(flag: boolean) {
  let stdout: string;
  if (flag) ({ stdout } = await launch('python3', [script]));
  return Output.parse(JSON.parse(stdout));
}
async function captured(flag: boolean) {
  const { stdout } = await launch('python3', [script]);
  if (flag) return Output.parse(JSON.parse(stdout));
}
async function sameBranch(flag: boolean) {
  if (flag) {
    let stdout: string;
    ({ stdout } = await launch('python3', [script]));
    return Output.parse(JSON.parse(stdout));
  }
}
'''
        filename = "fixture.ts"
        nodes = [{"id": filename, "kind": "file", "file_path": filename}]
        for line, value in enumerate(source.splitlines(), 1):
            if value.startswith("async function "):
                name = value.split()[2].split("(", 1)[0]
                nodes.append({"id": name, "kind": "function", "name": name,
                              "start_line": line, "file_path": filename})

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / filename).write_text(source)
            (root / "job.py").write_text("pass\n")
            exported = root / "export.json"
            exported.write_text(json.dumps({"nodes": nodes, "edges": []}))
            snapshot = root / "snapshot.json"
            subprocess.run([sys.executable, str(CLI), "import-gortex", str(exported),
                            "--source-root", str(root), "-o", str(snapshot)],
                           check=True, capture_output=True, text=True)
            edges = json.loads(snapshot.read_text())["edges"]

        launches = {edge["source"]: edge for edge in edges if edge["type"] == "spawns"}
        self.assertEqual(set(launches), {"stream", "exclusive", "optional", "captured", "sameBranch"})
        for name in ("stream", "exclusive", "optional"):
            self.assertNotIn("stdout", launches[name]["attributes"].get("value_flow", {}), name)
        for name in ("captured", "sameBranch"):
            flow = launches[name]["attributes"]["value_flow"]["stdout"]
            self.assertEqual(len(flow), 1, name)
            self.assertEqual(flow[0]["binding"], "stdout", name)
