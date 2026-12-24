"""Independent audit-view oracles against the source-derived report."""
import json
import os
import random
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NU = os.environ.get("NU", str(ROOT / ".build/nu"))
STATES = ("ambiguous", "changed", "group-balanced", "group-mismatch", "left-only", "matched", "right-only")

def row(key, amount, currency="USD"):
    return {"id": key, "currency": currency, "amount_minor": amount}

class AuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.a, self.b = self.root/"left.json", self.root/"right.json"

    def sources(self, a, b):
        self.a.write_text(json.dumps(a))
        self.b.write_text(json.dumps(b))

    def cli(self, command=None, *flags):
        args = [command] if command else []
        return subprocess.run([NU, "--no-config-file", str(ROOT/"siftmark.nu"),
                               *args, str(self.a), str(self.b), *map(str,flags)],
                              capture_output=True, text=True, timeout=20)

    def check_summary(self, a, b, *flags):
        self.sources(a,b)
        normal = self.cli(None,*flags)
        self.assertEqual(normal.returncode,0,normal.stderr)
        groups=json.loads(normal.stdout)
        result=self.cli("summary",*flags)
        self.assertEqual(result.returncode,0,result.stderr)
        summary=json.loads(result.stdout)
        self.assertEqual(summary["format"],"siftmark-summary-v1")
        self.assertEqual(summary["mode"],"grouped" if "--grouped" in flags else "strict")
        self.assertEqual(summary["source_rows"],{"left":len(a),"right":len(b)})
        self.assertEqual(summary["group_count"],len(groups))
        self.assertEqual(summary["status_counts"],{
            s:sum(x["status"]==s for x in groups) for s in STATES})
        currencies=[]
        for c in sorted({r["currency"] for r in groups}):
            selected=[g for g in groups if g["currency"]==c]
            currencies.append({"currency":c,"groups":len(selected),
                "left_rows":sum(len(g["left"]) for g in selected),
                "right_rows":sum(len(g["right"]) for g in selected),
                "status_counts":{s:sum(g["status"]==s for g in selected) for s in STATES}})
        self.assertEqual(summary["currencies"],currencies)
        return summary

    def test_summary_empty_and_mixed_groups(self):
        self.check_summary([],[])
        a=[row("same",1),row("dup",2),row("dup",3),row("a",2,"EUR"),row("left",0)]
        b=[row("same",1),row("dup",5),row("a",3,"EUR"),row("right",0)]
        for flags in [(),("--grouped",)]:
            self.check_summary(a,b,*flags)

    def test_summary_independent_randomized_conservation(self):
        rng=random.Random(42)
        for _ in range(12):
            rows=lambda: [row(rng.choice(["a","b","a.b","é"]),rng.randint(-10,10),
                             rng.choice(["USD","EUR","JPY"])) for _ in range(rng.randrange(18))]
            a,b=rows(),rows()
            for flags in [(),("--grouped",)]:
                self.check_summary(a,b,*flags)

    def test_summary_rejects_malformed_without_partial_output(self):
        self.sources([row("x",1)],[])
        self.a.write_text('[{"id":"x","id":"y","currency":"USD","amount_minor":1}]')
        r=self.cli("summary")
        self.assertEqual(r.returncode,2,r.stderr)
        self.assertEqual(r.stdout.strip(),"")
