"""Independent integer and lineage oracle for opt-in group settlement."""
import itertools
import json
import os
from pathlib import Path
import random
import subprocess
import tempfile
import unittest

from test_reconcile import expected
from test_schema import mapping, csv_text, reference_with_lineage

ROOT = Path(__file__).resolve().parents[1]
NU = os.environ.get("NU", "nu")
MIN = -(2**63)
MAX = 2**63 - 1


def row(key, amount, currency="USD"):
    return {"id": key, "currency": currency, "amount_minor": amount}


def oracle(groups):
    for group in groups:
        l, r = group["left"], group["right"]
        a = sum(x["amount_minor"] for x in l) if l else None
        b = sum(x["amount_minor"] for x in r) if r else None
        delta = a - b if a is not None and b is not None else None
        if any(not MIN <= x <= MAX for x in (a, b, delta) if x is not None):
            raise OverflowError
        if not l:
            status = "right-only"
        elif not r:
            status = "left-only"
        elif len(l) > 1 or len(r) > 1:
            status = "group-balanced" if delta == 0 else "group-mismatch"
        else:
            status = "matched" if delta == 0 else "changed"
        group.update(status=status, left_total_minor=a, right_total_minor=b, difference_minor=delta)
    return groups


class GroupTests(unittest.TestCase):
    def run_raw(self, left, right, *, schema=None, grouped=True):
        with tempfile.TemporaryDirectory() as directory:
            a, b, s = (Path(directory) / f for f in ("left", "right", "schema"))
            a.write_text(left, encoding="utf-8")
            b.write_text(right, encoding="utf-8")
            args = [NU, "--no-config-file", str(ROOT / "siftmark.nu"), str(a), str(b)]
            if schema is not None:
                s.write_text(json.dumps(schema))
                args += ["--schema", str(s)]
            if grouped:
                args += ["--grouped"]
            result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=30)
            self.assertEqual(a.read_bytes(), left.encode())
            self.assertEqual(b.read_bytes(), right.encode())
            return result

    def check_pair(self, a, b):
        result = self.run_raw(json.dumps(a), json.dumps(b))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), oracle(expected(a, b)))

    def test_split_consolidated_and_many_to_many(self):
        a = [row("split", 100), row("consolidated", 20), row("consolidated", 80),
             row("many", 10), row("many", 20), row("mismatch", 10), row("mismatch", 25),
             row("one-side", 0), row("one-side", 0), row("zero", 0, "EUR"),
             row("single", -1), row("changed", -1)]
        b = [row("split", 35), row("split", 65), row("consolidated", 100),
             row("many", 15), row("many", 15), row("mismatch", 30), row("zero", 0, "USD"),
             row("single", -1), row("changed", -2)]
        self.check_pair(a, b)
        result = self.run_raw(json.dumps(a), json.dumps(b), grouped=False)
        self.assertEqual(json.loads(result.stdout), expected(a, b))

    def test_zero_is_not_absence(self):
        self.check_pair([], [])
        self.check_pair([row("x", 10), row("x", -10)], [])
        self.check_pair([], [row("x", 10), row("x", -10)])

    def test_exact_cancellation_in_every_order(self):
        for amounts in set(itertools.permutations([MAX, MAX, -MAX, MIN, 1])):
            self.check_pair([row("x", n) for n in amounts], [row("x", 0)])
        self.check_pair([row("x", MIN), row("x", MAX)], [row("x", -1)])

    def test_signed_range_rejects_totals_and_difference_without_partial_output(self):
        for a, b in (
            ([row("x", MAX), row("x", 1)], []),
            ([], [row("x", MIN), row("x", -1)]),
            ([row("x", MAX)], [row("x", -1)]),
            ([row("x", MIN)], [row("x", 1)]),
        ):
            result = self.run_raw(json.dumps([row("before", 1)] + a), json.dumps(b))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("signed 64-bit", result.stderr)
            self.assertEqual(result.stdout.strip(), "")
        self.check_pair([row("x", MIN)], [row("x", MIN)])
        self.check_pair([row("x", -1)], [row("x", MAX)])

    def test_mapped_sources_preserved_and_currency_distinct(self):
        schema = mapping()
        a = [{"invoice.no": "0007", "ccy": "USD", "minor": "100", "memo": "one"},
             {"invoice.no": "0007", "ccy": "EUR", "minor": "100", "memo": "two"}]
        b = [{"external": "0007", "iso": "USD", "paid_minor": 30, "description": "split"},
             {"external": "0007", "iso": "USD", "paid_minor": 70, "description": None}]
        header = list(a[0])
        res = self.run_raw(csv_text(header, [[r[h] for h in header] for r in a]), json.dumps(b), schema=schema)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), oracle(reference_with_lineage(a, b, schema)))

    def test_large_single_group(self):
        a = [row("bulk", MAX)] * 2500 + [row("bulk", -MAX)] * 2500
        self.check_pair(a, [row("bulk", 0)])

    def test_randomized_group_totals_with_large_cancelling_terms(self):
        rng = random.Random(1832)
        for _ in range(8):
            left, right = [], []
            for i in range(15):
                key = str(i)
                for target in (left, right):
                    vals = [MAX, -MAX, rng.randrange(-50, 51)]
                    rng.shuffle(vals)
                    target.extend(row(key, v) for v in vals)
            rng.shuffle(left)
            rng.shuffle(right)
            self.check_pair(left, right)
