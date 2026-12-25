"""Exhaustive integer oracle for the native bounded assignment diagnostic."""
import itertools
import json
import random
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_candidates import NU, ROOT, MAX, row, oracle


def all_optima(left, right, mode, gap):
    _, edges = oracle(left, right, mode, gap)
    incident = [[None]+[e for e in edges if e["left_position"] == i] for i in range(len(left))]
    best, solutions = None, []
    for choices in itertools.product(*incident):
        picked = [e for e in choices if e is not None]
        if len({e["right_position"] for e in picked}) != len(picked):
            continue
        score = (-len(picked), sum(e["amount_gap_minor"] for e in picked))
        if best is None or score < best:
            best, solutions = score, [picked]
        elif score == best:
            solutions.append(picked)
    return best, solutions


def pairs(edges):
    return frozenset((e["left_position"], e["right_position"]) for e in edges)


class AssignmentTests(unittest.TestCase):
    def run_assignment(self, left, right, *flags):
        with tempfile.TemporaryDirectory() as tmp:
            a,b = (Path(tmp)/n for n in ["left.json","right.json"])
            a.write_text(json.dumps(left))
            b.write_text(json.dumps(right))
            return subprocess.run([NU, "--no-config-file", str(ROOT/"siftmark.nu"),
                                   "assignment", str(a), str(b), *flags],
                                  cwd=ROOT, capture_output=True, text=True, timeout=30)

    def check(self, left, right, mode, gap):
        result = self.run_assignment(left, right, "--identifier", mode, "--max-gap", str(gap))
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        score, solutions = all_optima(left, right, mode, gap)
        obj = data["objective"]
        self.assertEqual((-obj["cardinality"], obj["total_gap_billions"]*10**9+
                          obj["total_gap_minor_remainder"]), score)
        self.assertEqual(data["optimum_count"], len(solutions))
        self.assertEqual(data["unique"], len(solutions)==1)
        sets = [pairs(sol) for sol in solutions]
        self.assertIn(pairs(data["witness"]), sets)
        self.assertEqual(pairs(data["forced_pairs"]), frozenset.intersection(*sets))
        self.assertEqual(pairs(data["possible_pairs"]), frozenset.union(*sets))
        if len(sets)>1:
            self.assertIn(pairs(data["alternative_witness"]), sets)
            self.assertNotEqual(pairs(data["alternative_witness"]), pairs(data["witness"]))
        else:
            self.assertIsNone(data["alternative_witness"])

    def test_small_graphs_against_all_injective_assignments(self):
        rng = random.Random(155001)
        for _ in range(35):
            left,right = [[row(rng.choice(["a","b"]), rng.randrange(-5,6),
                               rng.choice(["USD","EUR"])) for _ in range(rng.randrange(6))]
                          for _ in range(2)]
            self.check(left,right,rng.choice(["exact","any"]),rng.randrange(6))

    def test_cardinality_precedes_penalty_and_greedy_is_not_optimal(self):
        # L0→R0 is cheaper, but only L0 can cover R1. A shortest-edge
        # greedy strategy returns one match instead of two.
        self.check([row("x",1),row("x",0)],[row("x",1),row("x",3)],"exact",2)
        self.check([row("x",0),row("x",0)],[row("x",MAX),row("x",MAX)],"exact",MAX)

    def test_bound_refuses_to_claim_a_partial_optimum(self):
        left = right = [row("x",0)]*4
        result = self.run_assignment(left,right,"--state-cap","1")
        self.assertEqual(result.returncode,2,result.stderr)
        self.assertIn("state cap",result.stderr)
        self.assertEqual(result.stdout.strip(),"")
        result = self.run_assignment([row("x",0)]*25,[row("x",0)])
        self.assertEqual(result.returncode,2,result.stderr)
        self.assertIn("24 active",result.stderr)
