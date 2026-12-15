from pathlib import Path
import sys, unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runjury-audit/scripts'))
from contribution import prepare, parse, canonical

def rows():
    return [dict(provider='private-route',project='private-name',model='gpt-6.2-astra',
                 id=i, time="2026-12-15T12:00:00Z", prompt="private example",
                 status="success",outcome="accepted",cost_usd="0.1",total_tokens=200)
            for i in range(6)]

class ExportTests(unittest.TestCase):
    def test_opt_in(self):
        item=prepare(rows(),"coding")
        self.assertEqual(item,parse(canonical(item)))
        self.assertTrue(all(k not in canonical(item) for k in [b"private",b"cost",b"tokens",b"prompt"]))
        self.assertEqual(prepare(rows(),"coding",True)["groups"][0]["cost_nano_usd"],600000000)

    def test_invalid(self):
        for items in (rows()[:4],rows()+rows()[:1]):
            with self.assertRaises(ValueError):
                prepare(items,"mixed")
        item=prepare(rows(),"mixed")
        item["groups"][0]["note"]="not allowed"
        with self.assertRaises(ValueError):
            canonical(item)
