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
    def run_assignment(self, left, right, *flags, timeout=30):
        with tempfile.TemporaryDirectory() as tmp:
            a,b = (Path(tmp)/n for n in ["left.json","right.json"])
            a.write_text(json.dumps(left))
            b.write_text(json.dumps(right))
            return subprocess.run([NU, "--no-config-file", str(ROOT/"siftmark.nu"),
                                   "assignment", str(a), str(b), *flags],
                                  cwd=ROOT, capture_output=True, text=True, timeout=timeout)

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

    def test_disconnected_graph_uses_one_budget_and_keeps_isolation(self):
        n = 1000
        left = [row(f"wide-{i}", i) for i in range(n)] + [row("left-only", 0)]
        right = [row(f"wide-{i}", i+1) for i in range(n)] + [row("right-only", 0)]
        result = self.run_assignment(left, right, "--max-gap", "1", "--state-cap", str(2*n))
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["component_count"], n)
        self.assertEqual(data["examined_attempts"], 2*n)
        self.assertEqual(data["objective"], dict(cardinality=n,total_gap_billions=0,total_gap_minor_remainder=n))
        self.assertEqual(data["optimum_count"], 1)
        self.assertTrue(data["unique"])
        self.assertEqual(data["optimum_count_factors"], [])
        self.assertEqual(data["graph"]["isolated_left"], [n])
        self.assertEqual(data["graph"]["isolated_right"], [n])
        self.assertEqual(pairs(data["forced_pairs"]), frozenset((i,i) for i in range(n)))
        self.assertEqual(pairs(data["witness"]), pairs(data["possible_pairs"]))
        rejected = self.run_assignment(left, right, "--max-gap", "1", "--state-cap", str(2*n-1))
        self.assertEqual(rejected.returncode, 2, rejected.stderr)
        self.assertIn("state cap", rejected.stderr)
        self.assertEqual(rejected.stdout.strip(), "")

    def test_global_ambiguity_is_exact_product_not_float_or_overflow(self):
        n = 80
        left = right = [row(f"tie-{i}", 0) for i in range(n) for _ in range(2)]
        result = self.run_assignment(left,right)
        self.assertEqual(result.returncode, 0, result.stderr)
        evidence = json.loads(result.stdout)
        self.assertEqual(evidence["component_count"], n)
        self.assertFalse(evidence["unique"])
        self.assertIsNone(evidence["optimum_count"])
        self.assertEqual(evidence["optimum_count_factors"], [2]*n)
        self.assertEqual(__import__("math").prod(evidence["optimum_count_factors"]), 2**n)
        self.assertEqual(evidence["objective"]["cardinality"], 2*n)
        self.assertEqual(evidence["forced_pairs"], [])
        self.assertEqual(len(evidence["possible_pairs"]), 4*n)
        witness = pairs(evidence["witness"])
        alternate = pairs(evidence["alternative_witness"])
        self.assertEqual(len(witness), 2*n)
        self.assertEqual(len(alternate), 2*n)
        self.assertEqual(len(witness ^ alternate), 4)
        self.assertEqual(len({j for _,j in witness}),2*n)
        self.assertEqual(len({j for _,j in alternate}),2*n)
        self.assertEqual(result.stdout,self.run_assignment(left,right).stdout)

    def test_connected_path_is_not_split_by_edge_order_or_source_bucket(self):
        left = [row(str(i), i*2) for i in range(4)]
        right = [row(str(i), i*2+1) for i in range(4)]
        self.check(left,right,"any",1)
        result = self.run_assignment(left,right,"--identifier","any","--max-gap","1")
        self.assertEqual(result.returncode,0,result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["component_count"], 1)
        self.assertEqual(data["components"][0]["left_positions"],[0,1,2,3])
        self.assertEqual(data["components"][0]["right_positions"],[0,1,2,3])

    def test_ten_thousand_sparse_components_remain_exact(self):
        import time
        n=10000
        left=[row(f"sparse-{i}",i) for i in range(n)]
        right=[row(f"sparse-{i}",i+1) for i in range(n)]
        start=time.perf_counter()
        result=self.run_assignment(left,right,"--max-gap","1","--pair-cap",str(n),
                                   "--state-cap",str(2*n),timeout=90)
        elapsed=time.perf_counter()-start
        self.assertEqual(result.returncode,0,result.stderr)
        data=json.loads(result.stdout)
        self.assertEqual(data["component_count"],n)
        self.assertEqual(data["examined_attempts"],2*n)
        self.assertEqual(data["objective"],dict(cardinality=n,total_gap_billions=0,total_gap_minor_remainder=n))
        self.assertEqual(data["optimum_count"],1)
        self.assertEqual(pairs(data["witness"]),frozenset((i,i) for i in range(n)))
        self.assertEqual(pairs(data["forced_pairs"]),pairs(data["witness"]))
        self.assertEqual(data["graph"]["examined_pairs"],n)
        print(f"Native sparse assignment acceptance: {n} components in {elapsed:.3f}s")
