import argparse
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"runjury-audit/scripts"))
import audit
import sync
import contribution


class Consent(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.args = argparse.Namespace(db=home/"ledger", category="coding", costs=False,
                                       tokens=False, agree=False, action="preview", start=None,
                                       end=None, today=False, project=None)
        self.rows = [audit.normalize(dict(id=i, provider="private", project="work",
                     model="gpt-5.4", status="success", outcome="accepted", cost_usd="0.010",
                     total_tokens=180, time="2026-12-15T00:00:00Z"))[1] for i in range(5)]
        h = patch.object(Path, "home", return_value=home)
        h.start()
        self.addCleanup(h.stop)
        network = patch.object(sync,"transport",return_value="confirmed")
        self.send = network.start()
        self.addCleanup(network.stop)

    def test_lifecycle(self):
        a = self.args
        self.assertIsNone(sync.auto(a,self.rows))
        preview = sync.manage(a,self.rows)["offline_preview"]
        self.assertNotIn(b"private",contribution.canonical(preview))
        self.assertNotIn("cost_nano_usd", preview["groups"][0])
        a.action="enable"
        with self.assertRaises(ValueError):
            sync.manage(a,self.rows)
        self.send.assert_not_called()
        a.agree=True
        self.assertEqual(sync.manage(a,self.rows)["sync"],"confirmed")
        self.assertEqual(self.send.call_args.args[1],preview)
        self.assertEqual(sync.auto(a,self.rows),"confirmed")
        a.today=True
        self.assertEqual(sync.auto(a,self.rows),"skipped_filtered")
        a.today=False
        for rows in (self.rows[:4],[dict(r,project="another") for r in self.rows]):
            self.assertNotEqual(sync.auto(a,rows),"confirmed")
        self.assertEqual(self.send.call_count,2)
        a.action="off"
        self.assertFalse(sync.manage(a)["enabled"])
        self.assertIsNone(sync.auto(a,self.rows))
        self.assertEqual(self.send.call_count,2)
        a.action="withdraw"
        self.send.side_effect=OSError()
        with self.assertRaises(OSError):
            sync.manage(a)
        self.assertFalse(sync.load(sync.location(a.db))["enabled"])
        self.send.side_effect=None
        self.send.return_value="withdrawn"
        self.assertEqual(sync.manage(a)["sync"],"withdrawn")
        self.assertFalse(sync.location(a.db).exists())

    def test_opt_fields_and_errors(self):
        a=self.args
        a.costs=a.tokens=True
        group=sync.manage(a,self.rows)["offline_preview"]["groups"][0]
        self.assertEqual((group["tokens"],group["cost_nano_usd"]),(900,50000000))
        a.action="enable"
        a.agree=True
        self.send.side_effect=OSError()
        self.assertEqual(sync.manage(a,self.rows)["sync"],"not_confirmed_network")
        self.assertEqual(sync.auto(a,self.rows),"not_confirmed_network")

    def test_sample(self):
        self.args.action="enable"
        self.args.agree=True
        rows=[dict(r, project="Astra-52", provider="Gateway") for r in self.rows]
        with self.assertRaises(ValueError):
            sync.manage(self.args,rows)
        self.send.assert_not_called()
