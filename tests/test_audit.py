import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
CLI = Path(os.environ.get("AUDIT_CLI", BASE / "runjury-audit/scripts/audit.py"))
EVENT = {
    "provider": "provider1",
    "id": "hidden-req-555",
    "time": "2026-12-14T16:01:00Z",
    "project": "demo",
    "model": "task-model",
    "status": "success",
    "prompt": "DO_NOT_COPY",
    "token_name": "NO_CREDENTIALS",
    "task_id": "DO_NOT_PRINT",
}


class AuditTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.db = self.root / "db"

    def cli(self, *args, data=None, fail=False):
        ret = subprocess.run(
            [sys.executable, "-B", CLI, "--db", self.db, *args],
            input=json.dumps(data) if data else None,
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(ret.returncode, 2 if fail else 0, ret.stderr)
        self.assertNotIn("DO_NOT", ret.stdout + ret.stderr)
        return None if fail else json.loads(ret.stdout)

    def record(self, **kw):
        return self.cli("record", data=dict(EVENT, **kw))

    def test_coverage(self):
        self.record()
        self.record(id="two", cost_usd=0)
        self.record(id="three", estimate_usd="0.23")
        t = self.cli("report")["total"]
        self.assertEqual(
            (
                t["unknown"],
                t["estimated"],
                t["billed"],
                t["actual_usd"],
                t["estimate_usd"],
            ),
            (1, 1, 1, "0", "0.23"),
        )
        self.assertIsNone(t["cost_per_accepted_usd"])
        self.assertEqual(
            self.cli("check", "--limit", "2", "--next", "1")["state"], "uncertain"
        )

    def test_retry_costs_and_grades(self):
        self.record(status="failed", cost_usd="0.10", total_tokens=100)
        self.record(
            id="two",
            cost_usd="0.2",
            retry=True,
            outcome="accepted",
            prompt_tokens=20,
            completion_tokens=30,
        )
        self.record(id="three", cost_usd="0.002", outcome="rejected")
        t = self.cli("report")["total"]
        self.assertEqual(
            (t["failed"]["actual_usd"], t["retry"]["actual_usd"], t["tokens"]),
            ("0.1", "0.2", 150),
        )
        self.assertEqual(t["cost_per_accepted_usd"], "0.302")

    def test_filters_and_preflight(self):
        self.record(cost_usd="0.1")
        self.record(
            id="b", project="demo2", time="2026-12-14T15:59:59Z", cost_usd="1.2"
        )
        self.assertEqual(
            self.cli("report", "--from", "2026-12-15")["total"]["calls"], 1
        )
        self.assertEqual(
            self.cli("report", "--tz", "UTC", "--to", "2026-12-14")["total"]["calls"], 2
        )
        self.assertEqual(
            self.cli("check", "--project", "demo", "--limit", "1", "--next", "0.9")[
                "state"
            ],
            "within",
        )
        self.assertEqual(
            self.cli("check", "--limit", "1", "--next", "0")["state"], "over"
        )
        self.assertEqual(
            self.cli("check", "--project", "none", "--limit", "1", "--next", "0")[
                "state"
            ],
            "uncertain",
        )

    def test_updates_and_repeat(self):
        self.record(estimate_usd="0.1")
        ident = ["--id", EVENT["id"], "--provider", EVENT["provider"]]
        self.cli("settle", *ident, "--usd", "0.123")
        self.cli("settle", *ident, "--usd", "9", fail=True)
        self.cli("review", *ident, "--outcome", "accepted")
        self.assertEqual(self.record(estimate_usd="0.1")["duplicates"], 1)
        t = self.cli("report")["total"]
        self.assertEqual((t["cost_per_accepted_usd"], t["estimated"]), ("0.123", 0))

    def test_privacy(self):
        self.record()
        html = self.root / "report.html"
        self.cli("report", "--html", html)
        for file in [self.db, html]:
            for secret in ("DO_NOT", "NO_CREDENTIALS", "hidden-req-555"):
                self.assertNotIn(secret.encode(), file.read_bytes())
            self.assertEqual(file.stat().st_mode & 0o077, 0)
        self.cli("report", "--html", html, fail=True)

    def test_validation(self):
        for kw in [
            {"model": "</script>"},
            {"cost_usd": "-0.25"},
            {"time": "2026-12-15"},
            {"status": "failed", "outcome": "accepted"},
            {"cost_usd": "1", "estimate_usd": "1"},
            {"currency": "CNY"},
            {"cost_usd": "NaN"},
            {"model": "sk-test"},
        ]:
            self.cli("record", data=dict(EVENT, **kw), fail=True)
        self.record(cost_usd=0.000000001)
        self.assertEqual(self.cli("report")["total"]["actual_usd"], "0.000000001")

    def test_inputs_and_conflicts(self):
        self.record()
        line = self.root / "events.jsonl"
        line.write_text(
            json.dumps(dict(EVENT, id="next"))
            + "\n"
            + json.dumps(dict(EVENT, total_tokens=123))
        )
        self.cli("import", line, fail=True)
        self.assertEqual(self.cli("report")["total"]["calls"], 1)
        csv = self.root / "events.csv"
        csv.write_text(
            "id,provider,model,project,time,status,cost_usd\n1,x,m,p,2026-12-15T01:02:03+08:00,success,0.017\n"
        )
        self.assertEqual(self.cli("import", csv)["inserted"], 1)

    def test_compare(self):
        base = {
            "date": "2026-12-15",
            "model": "m",
            "spec": "5s",
            "unit_usd": "0.25",
            "provider": "p1",
        }
        f = self.root / "quotes.json"
        f.write_text(
            json.dumps(
                [
                    base,
                    dict(base, provider="p2", unit_usd="0.14"),
                    dict(base, spec="10s"),
                ]
            )
        )
        r = self.cli("compare", f)
        self.assertEqual([s["spread_usd"] for s in r], ["0.11", None])



if __name__ == "__main__":
    unittest.main()
