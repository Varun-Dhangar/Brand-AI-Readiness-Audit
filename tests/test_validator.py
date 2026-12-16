"""Exercise the dependency-free validator with malformed input."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/audit-orchestrator/scripts/validate_report.py"


class ValidatorTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((ROOT / "examples/sample-report.json").read_text(encoding="utf-8"))

    def check_invalid(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            path.write_text(text, encoding="utf-8")
            result = subprocess.run([sys.executable, "-S", str(SCRIPT), str(path)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("INVALID", result.stdout + result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_low_count(self):
        self.data["summary"]["low"] += 1
        self.check_invalid(json.dumps(self.data))

    def test_malformed_fields(self):
        self.data["findings"][0].update(id=[], severity={}, category=[])
        self.check_invalid(json.dumps(self.data))

    def test_truncated_json(self):
        self.check_invalid('{"site":')


if __name__ == "__main__":
    unittest.main()
