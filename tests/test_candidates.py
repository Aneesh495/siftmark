"""Independent all-pairs oracle; production graph generation stays in Nushell."""
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
NU = os.environ.get("NU", "nu")
MIN, MAX = -(2**63), 2**63-1


def row(key, amount, currency="USD"):
    return dict(id=key, amount_minor=amount, currency=currency)


def oracle(left, right, identifier, gap):
    edges = []
    pairs = 0
    for i, a in enumerate(left):
        for j, b in enumerate(right):
            if a["currency"] != b["currency"] or (identifier == "exact" and a["id"] != b["id"]):
                continue
            pairs += 1
            difference = abs(a["amount_minor"] - b["amount_minor"])
            if difference <= gap:
                edges.append(dict(left_position=i, right_position=j, currency=a["currency"],
                                  amount_gap_minor=difference, identical_id=a["id"] == b["id"]))
    return pairs, edges


class CandidateTests(unittest.TestCase):
    def run_graph(self, left, right, *args):
        with tempfile.TemporaryDirectory() as directory:
            a, b = (Path(directory) / name for name in ["left.json", "right.json"])
            a.write_text(json.dumps(left))
            b.write_text(json.dumps(right))
            raw_a, raw_b = a.read_bytes(), b.read_bytes()
            result = subprocess.run([NU, "--no-config-file", str(ROOT / "siftmark.nu"),
                                     "candidates", str(a), str(b), *args],
                                    cwd=ROOT, capture_output=True, text=True, timeout=30)
            self.assertEqual((a.read_bytes(), b.read_bytes()), (raw_a, raw_b))
            if result.returncode == 0:
                sources = json.loads(result.stdout)["sources"]
                for side, raw in [("left", raw_a), ("right", raw_b)]:
                    self.assertEqual(sources[side], dict(sha256=hashlib.sha256(raw).hexdigest(),
                                                         bytes=len(raw)))
            return result

    def check_graph(self, left, right, mode, gap):
        result = self.run_graph(left, right, "--identifier", mode, "--max-gap", str(gap))
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        count, edges = oracle(left, right, mode, gap)
        self.assertEqual(report["examined_pairs"], count)
        self.assertEqual(report["edges"], edges)
        for side, rows in [("left", left), ("right", right)]:
            self.assertEqual(report[side], [dict(x, position=i) for i, x in enumerate(rows)])
            used = {edge[side+"_position"] for edge in edges}
            self.assertEqual(report["isolated_"+side], [i for i in range(len(rows)) if i not in used])

    def test_random_and_extreme_pairs_match_independent_oracle(self):
        rng = random.Random(1550)
        for _ in range(20):
            left, right = [[row(rng.choice(["a", "a|b", "😊", "007"]),
                                rng.choice([MIN, MAX, -1, 0, 1, rng.randrange(-10,11)]),
                                rng.choice(["USD", "EUR"])) for _ in range(rng.randrange(8))]
                           for _ in range(2)]
            for mode, gap in [("exact", 5), ("any", MAX)]:
                self.check_graph(left, right, mode, gap)

    def test_cap_counts_only_eligible_identifier_currency_pairs(self):
        left = [row("x", i) for i in range(20)]
        right = [row("y", i) for i in range(20)]
        exact = self.run_graph(left, right, "--pair-cap", "1")
        self.assertEqual(exact.returncode, 0, exact.stderr)
        self.assertEqual(json.loads(exact.stdout)["examined_pairs"], 0)
        broad = self.run_graph(left, right, "--identifier", "any", "--pair-cap", "399")
        self.assertEqual(broad.returncode, 2, broad.stderr)
        self.assertIn("pair cap", broad.stderr)
        self.assertEqual(broad.stdout.strip(), "")
        for args in [("--max-gap", "-1"), ("--identifier", "guess"), ("--pair-cap", "0")]:
            invalid = self.run_graph([], [], *args)
            self.assertEqual(invalid.returncode, 2, invalid.stderr)
            self.assertEqual(invalid.stdout.strip(), "")

    def test_sparse_wide_exact_buckets_preserve_all_vertices(self):
        left = [row(f"id-{i}", i) for i in range(1000)]
        right = [row(f"id-{i}", i+1) for i in range(0,1000,2)]
        self.check_graph(left, right, "exact", 1)

    def test_sparse_range_and_signed_extremes_match_full_oracle(self):
        rng = random.Random(73035)
        left = [row("same", i * 1000) for i in range(85)] + [row("same", MIN), row("same", MAX), row("same", MIN)]
        right = [row("same", i * 1000 + 1) for i in range(85)] + [row("same", MAX), row("same", MIN+1)]
        rng.shuffle(left)
        rng.shuffle(right)
        for mode, gap in [("any", 1), ("exact", 0), ("any", MAX)]:
            self.check_graph(left, right, mode, gap)
