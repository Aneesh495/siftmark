"""Explicit time-window source lineage and independent candidate oracle."""
import json
import hashlib
import random
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_candidates import NU, ROOT, MAX, MIN


class WindowTests(unittest.TestCase):
    def run_window(self, left, right, *extra, command="candidates", schema_override=None):
        with tempfile.TemporaryDirectory() as tmp:
            a,b,m = (Path(tmp)/n for n in ["left.csv","right.json","schema.json"])
            a.write_text("id,currency,amount_minor,clock\n"+"".join(
                f"{x['id']},{x['currency']},{x['amount_minor']},{x['clock']}\n" for x in left))
            b.write_text(json.dumps(right))
            schema = {"version":1, "left":{"format":"csv","id":"id","currency":"currency",
                       "amount_minor":"amount_minor","extra":["clock"]},
                       "right":{"format":"json","id":"id","currency":"currency",
                       "amount_minor":"amount_minor","extra":["ts"]}}
            if schema_override:
                schema_override(schema)
            m.write_text(json.dumps(schema))
            result = subprocess.run([NU,"--no-config-file",str(ROOT/"siftmark.nu"),command,
                                     str(a),str(b),"--schema",str(m),
                                     "--identifier","any","--max-gap","6",*extra],
                                    cwd=ROOT,capture_output=True,text=True,timeout=30)
            if result.returncode == 0:
                graph = json.loads(result.stdout)
                if command=="assignment": graph=graph["graph"]
                self.assertEqual(graph["sources"]["schema"]["sha256"],
                                 hashlib.sha256(m.read_bytes()).hexdigest())
            return result

    def test_integer_window_matches_independent_pairs_and_keeps_sources(self):
        rng=random.Random(155002)
        for _ in range(20):
            left=[dict(id="a",currency=rng.choice(["USD","EUR"]),amount_minor=rng.randrange(10),
                       clock=rng.choice([MIN,MAX,rng.randrange(-8,9)])) for _ in range(5)]
            right=[dict(id="b",currency=rng.choice(["USD","EUR"]),amount_minor=rng.randrange(10),
                        ts=rng.choice([MIN,MAX,rng.randrange(-8,9)])) for _ in range(5)]
            result=self.run_window(left,right,"--left-time-field","clock","--right-time-field","ts",
                                   "--max-time-gap","4")
            self.assertEqual(result.returncode,0,result.stderr)
            graph=json.loads(result.stdout)
            expect=[]
            for i,a in enumerate(left):
                for j,b in enumerate(right):
                    agap=abs(a["amount_minor"]-b["amount_minor"])
                    tgap=abs(a["clock"]-b["ts"])
                    if a["currency"]==b["currency"] and agap<=6 and tgap<=4:
                        expect.append(dict(left_position=i,right_position=j,currency=a["currency"],
                                           amount_gap_minor=agap,identical_id=False,time_gap_ticks=tgap))
            self.assertEqual(graph["edges"],expect)
            self.assertEqual([r["time_tick"] for r in graph["left"]],[r["clock"] for r in left])
            self.assertEqual([r["source"]["clock"] for r in graph["left"]],
                             [str(r["clock"]) for r in left])
            self.assertEqual([r["source"]["ts"] for r in graph["right"]],[r["ts"] for r in right])

    def test_assignment_respects_declared_window_and_ambiguity(self):
        left=[dict(id="x",currency="USD",amount_minor=10,clock=t) for t in [0,10]]
        right=[dict(id="x",currency="USD",amount_minor=10,ts=t) for t in [10,0]]
        base=self.run_window(left,right,command="assignment")
        self.assertEqual(base.returncode,0,base.stderr)
        self.assertEqual(json.loads(base.stdout)["optimum_count"],2)
        gated=self.run_window(left,right,"--left-time-field","clock","--right-time-field","ts",
                              "--max-time-gap","0",command="assignment")
        self.assertEqual(gated.returncode,0,gated.stderr)
        data=json.loads(gated.stdout)
        self.assertEqual(data["optimum_count"],1)
        self.assertEqual([(p["left_position"],p["right_position"]) for p in data["forced_pairs"]],
                         [(0,1),(1,0)])

    def test_missing_partial_floating_and_out_of_range_ticks_fail_closed(self):
        flags=["--left-time-field","clock","--right-time-field","ts","--max-time-gap","1"]
        left=[dict(id="x",currency="USD",amount_minor=0,clock=0)]
        for tick in [None,1.5,str(MAX+1),"01"]:
            right=[dict(id="x",currency="USD",amount_minor=0,ts=tick)]
            result=self.run_window(left,right,*flags)
            self.assertEqual(result.returncode,2,result.stderr)
            self.assertEqual(result.stdout.strip(),"")
        for args in [["--left-time-field","clock"],
                     ["--left-time-field","unknown","--right-time-field","ts","--max-time-gap","1"],
                     ["--left-time-field","clock","--right-time-field","ts","--max-time-gap","-1"]]:
            result=self.run_window([],[],*args)
            self.assertEqual(result.returncode,2,result.stderr)
            self.assertEqual(result.stdout.strip(),"")

    def test_dense_amount_sparse_time_matches_integer_oracle(self):
        rng = random.Random(73036)
        ticks = [i * 1000 for i in range(85)] + [MIN, MAX, MIN]
        left = [dict(id="x",currency="USD",amount_minor=10,clock=t) for t in ticks]
        right = [dict(id="x",currency="USD",amount_minor=10,ts=t) for t in ticks]
        rng.shuffle(left)
        rng.shuffle(right)
        for gap in [0, 1, MAX]:
            result = self.run_window(left, right, "--left-time-field","clock",
                "--right-time-field","ts","--max-time-gap",str(gap))
            self.assertEqual(result.returncode,0,result.stderr)
            report=json.loads(result.stdout)
            expect=[]
            for i,a in enumerate(left):
                for j,b in enumerate(right):
                    delta=abs(a["clock"]-b["ts"])
                    if delta <= gap:
                        expect.append(dict(left_position=i,right_position=j,currency="USD",
                                           amount_gap_minor=0,identical_id=True,time_gap_ticks=delta))
            self.assertEqual(report["examined_pairs"],len(left)*len(right))
            self.assertEqual(report["edges"],expect)
