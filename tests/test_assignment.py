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

    def test_coverage_against_all_optimal_vertex_sets(self):
        import hashlib
        rng = random.Random(2050)
        controls = [
            ([row("x",0)], [row("x",0),row("x",0)], "exact",0),
            ([row("x",0),row("x",0)], [row("x",0)], "exact",0),
            ([row("x",0),row("lonely",0)], [row("x",0),row("x",1)],"exact",1),
            ([row("a",0),row("b",0)], [row("a",0),row("a",0),row("b",0),row("b",0)],"exact",0),
            ([], [row("x",0)], "exact",0),
        ]
        for _ in range(100):
            a,b = [[row(rng.choice(["a","b"]),rng.randrange(-3,4),
                        rng.choice(["USD","EUR"])) for _ in range(rng.randrange(5))]
                   for _ in range(2)]
            controls.append((a,b,rng.choice(["exact","any"]),rng.randrange(4)))
        for a,b,mode,gap in controls:
            with tempfile.TemporaryDirectory() as tmp:
                left,right = [Path(tmp)/n for n in ["a.json","b.json"]]
                left.write_text(json.dumps(a))
                right.write_text(json.dumps(b))
                flags = [str(left),str(right),"--identifier",mode,"--max-gap",str(gap)]
                def call(op, *extra):
                    return subprocess.run([NU,"--no-config-file",str(ROOT/"siftmark.nu"),
                                           op,*flags,*extra],capture_output=True,text=True,timeout=30)
                result = call("assignment-coverage")
                self.assertEqual(result.returncode,0,result.stderr)
                report = json.loads(result.stdout)
                old = call("assignment")
                self.assertEqual(old.returncode,0,old.stderr)
                self.assertEqual(report["assignment"],json.loads(old.stdout))
                self.assertEqual(report["assignment_sha256"],
                                 hashlib.sha256(old.stdout.rstrip("\n").encode()).hexdigest())
                _, solutions = all_optima(a,b,mode,gap)
                for side,n in [("left",len(a)),("right",len(b))]:
                    sets = [{e[side+"_position"] for e in sol} for sol in solutions]
                    every = set.intersection(*sets)
                    some = set.union(*sets)
                    self.assertEqual(report[side], dict(guaranteed=sorted(every),
                                     possible_not_guaranteed=sorted(some-every),
                                     never=sorted(set(range(n))-some)))
                if len(a)==1 and len(b)==2 and a[0]==b[0]==b[1]:
                    sealed=call("assignment-coverage","--receipt")
                    self.assertEqual(sealed.returncode,0,sealed.stderr)
                    receipt=Path(tmp)/"receipt.json"
                    receipt.write_text(sealed.stdout)
                    replay=call("assignment-coverage","--verify-receipt",str(receipt))
                    self.assertEqual(replay.returncode,0,replay.stderr)
                    self.assertTrue(json.loads(replay.stdout)["verified"])
                    self.assertEqual(call("assignment","--verify-receipt",str(receipt)).returncode,2)
                    self.assertEqual(call("assignment-coverage","--state-cap","1").returncode,2)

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

    def test_native_profile_stages_and_complete_controlled_output(self):
        import hashlib
        for n, repeat in ((7, 2), (1000, 2), (2000, 2), (5000, 1)):
            command = [NU, "--no-config-file", str(ROOT/"scripts/profile_assignment.nu"),
                       str(n), "--repetitions", str(repeat), "--compare-reference"]
            run = subprocess.run(command, capture_output=True, text=True, timeout=90)
            self.assertEqual(run.returncode, 0, run.stderr)
            profile = json.loads(run.stdout)
            self.assertEqual(profile["format"], "siftmark-assignment-profile-v1")
            self.assertEqual(profile["runtime"], "0.118.0")
            self.assertEqual(profile["size"], n)
            self.assertEqual(len(profile["measurements"]), repeat)
            self.assertEqual(profile["warmup"], 1)
            left = [row(f"profile-{i+1}", i+1) for i in range(n)]
            right = [row(f"profile-{i+1}", i+2) for i in range(n)]
            edges = [dict(left_position=i,right_position=i,currency="USD",
                          amount_gap_minor=1,identical_id=True) for i in range(n)]
            data = profile["result"]
            graph = data["graph"]
            expected_graph = {
                "format": "siftmark-candidate-graph-v1",
                "rule": {"identifier": "exact", "max_gap_minor": 1, "pair_cap": n},
                "examined_pairs": n,
                "left": [dict(a, position=i) for i,a in enumerate(left)],
                "right": [dict(a, position=i) for i,a in enumerate(right)],
                "edges": edges,
                "isolated_left": [], "isolated_right": [],
            }
            obj = dict(cardinality=n,total_gap_billions=0,total_gap_minor_remainder=n)
            one = dict(cardinality=1,total_gap_billions=0,total_gap_minor_remainder=1)
            self.assertEqual(data, {
                "format": "siftmark-assignment-v1", "state_cap": 2*n, "examined_attempts": 2*n,
                "objective": obj, "optimum_count": 1, "optimum_count_factors": [],
                "unique": True, "component_count": n,
                "components": [dict(component_id=i,left_positions=[i],right_positions=[i],
                                    examined_attempts=2,objective=one,optimum_count=1) for i in range(n)],
                "witness": edges, "alternative_witness": None, "forced_pairs": edges,
                "possible_pairs": edges, "graph": expected_graph,
            })
            def digest(value):
                return hashlib.sha256(json.dumps(value,separators=(",", ":"),ensure_ascii=False).encode()).hexdigest()
            input_value = [[{"id": r["id"], "currency": r["currency"], "amount_minor": r["amount_minor"]}
                            for r in rows] for rows in (left,right)]
            self.assertEqual(profile["input_sha256"], digest(input_value))
            for m in profile["measurements"]:
                for name in ("graph_ns", "solve_ns", "serialization_ns", "reference_solve_ns"):
                    self.assertIsInstance(m[name], int)
                    self.assertGreaterEqual(m[name], 0)
                self.assertEqual(m["graph_sha256"], digest(graph))
                self.assertEqual(m["result_sha256"], digest(data))
                self.assertEqual(m["reference_result_sha256"], digest(data))
            for file, sha in profile["implementation"].items():
                self.assertEqual(hashlib.sha256((ROOT/file).read_bytes()).hexdigest(), sha)
            self.assertEqual(set(profile["implementation"]), {
                "scripts/profile_assignment.nu","modules/candidates.nu","modules/assignment.nu","modules/core.nu"})
            print("Native profile stages:", n, profile["measurements"])

        for args in (("0",), ("10001",), ("7", "--repetitions", "0")):
            rejected = subprocess.run([NU, "--no-config-file", str(ROOT/"scripts/profile_assignment.nu"), *args],
                                      capture_output=True, text=True, timeout=15)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertEqual(rejected.stdout.strip(), "")
