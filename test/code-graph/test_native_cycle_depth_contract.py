"""Exercise native graph validation beyond Python's recursion limit."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[2] / "code-graph"


class NativeCycleDepthContractTest(unittest.TestCase):
    def build_modules(self, *, cyclic):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        backend = root / "modules"
        backend.mkdir()
        for index in range(1100):
            (backend / f"module_{index:04}.py").touch()

        modules = sorted(backend.rglob("*.py"))
        for source, target in zip(modules, modules[1:]):
            source.write_text(f"import modules.{target.stem}\n")
        witness = modules[-20:] + [modules[-20]]
        final_import = f"import modules.{witness[0].stem}\n" if cyclic else ""
        modules[-1].write_text(final_import)

        result = subprocess.run(
            [sys.executable, str(CLI), "generate", "--base-path", str(root), "--validate"],
            cwd=root, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout, " -> ".join(str(path.relative_to(root)) for path in witness)

    def test_native_validation_handles_deep_acyclic_chain(self):
        stdout, _ = self.build_modules(cyclic=False)
        self.assertIn("Circular dependencies: 0\n", stdout)

    def test_native_validation_reports_finite_cycle_on_deep_chain(self):
        stdout, witness = self.build_modules(cyclic=True)
        self.assertIn("Circular dependencies: 1\n", stdout)
        self.assertIn(witness, stdout)
