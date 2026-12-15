import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

S = Path(__file__).resolve().parents[1] / "runjury-audit"
CLI = S / "scripts/audit.py"


class Audit(unittest.TestCase):
    def call(self, *args, error=False):
        r = subprocess.run([sys.executable, "-B", CLI, *map(str, args)],
                           text=True, capture_output=True)
        self.assertEqual(r.returncode, 2 if error else 0, r.stderr)
        if not error:
            return json.loads(r.stdout)

    def test_demo(self):
        r = self.call("pair", S / "assets/sample.csv")
        self.assertEqual([x["accepted"] for x in r["routes"]], [50, 44])
        self.assertEqual(r["faster_counts"], [21, 21])
        self.assertEqual(r["timed_both_accepted"], 42)

    def test_incomplete(self):
        with (S / "assets/sample.csv").open() as f:
            rows = list(csv.DictReader(f))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "t.json"
            for invalid in [rows[:-1], rows + rows[:1], [dict(rows[0], retry=True)] + rows[1:]]:
                p.write_text(json.dumps(invalid))
                self.call("pair", p, error=True)
            for field, val in [("cost_usd", ""), ("outcome", "unclear")]:
                p.write_text(json.dumps([dict(rows[0], **{field: val})]+rows[1:]))
                self.assertIsNone(self.call("pair", p)["routes"][0]["cost_per_accepted_usd"])

    def test_threshold(self):
        args = ["tier", "--threshold", 100000, "--input-rate", "0.1", "--output-rate",
                "0.5", "--multiplier", 5, "--output", 1000, "--input"]
        self.assertEqual(self.call(*args, 100000)["estimated_usd"], "0.0105")
        self.assertEqual(self.call(*args, 100001)["estimated_usd"], "0.0525005")
        self.call(*args, -1, error=True)
