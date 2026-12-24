"""Independent Python oracle for the public Nushell CLI, not runtime code."""
import json
import os
import random
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
NU = os.environ.get("NU", "nu")


def run_cli(left, right):
    return subprocess.run([NU, "--no-config-file", str(ROOT / "siftmark.nu"), str(left), str(right)],
                          cwd=ROOT, text=True, capture_output=True, timeout=30)


def expected(left, right):
    groups = {}
    for name, rows in (("left", left), ("right", right)):
        for position, row in enumerate(rows):
            key = (row["id"], row["currency"])
            side = groups.setdefault(key, {"left": [], "right": []})
            side[name].append({"position": position, "amount_minor": row["amount_minor"]})
    rows = []
    for (key, currency), sides in sorted(groups.items()):
        a, b = sides["left"], sides["right"]
        if len(a) > 1 or len(b) > 1:
            status = "ambiguous"
        elif not a:
            status = "right-only"
        elif not b:
            status = "left-only"
        elif a[0]["amount_minor"] == b[0]["amount_minor"]:
            status = "matched"
        else:
            status = "changed"
        rows.append({"id": key, "currency": currency, "status": status, **sides})
    return rows


class NativeTests(unittest.TestCase):
    def check_pair(self, left, right):
        with tempfile.TemporaryDirectory() as path:
            a, b = Path(path) / "left.json", Path(path) / "right.json"
            a.write_text(json.dumps(left))
            b.write_text(json.dumps(right))
            result = run_cli(a, b)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), expected(left, right))

    def test_fixture_and_reordering(self):
        a = json.loads((ROOT / "fixtures/invoices.json").read_text())
        b = json.loads((ROOT / "fixtures/settlements.json").read_text())
        self.check_pair(a, b)
        self.check_pair(a[::-1], b[::-1])

    def test_empty_and_currency_key_boundary(self):
        self.check_pair([], [])
        self.check_pair([], [{"id": "x", "currency": "USD", "amount_minor": 0}])
        self.check_pair([{"id": "a|x", "currency": "USD", "amount_minor": -(2**40)}],
                        [{"id": "a|x", "currency": "EUR", "amount_minor": -(2**40)}])

    def test_reject_malformed_rows(self):
        good = {"id": "x", "currency": "USD", "amount_minor": 1}
        malformed = [dict(good, amount_minor=1.5), dict(good, amount_minor="1"),
                     dict(good, id=""), dict(good, id=1), dict(good, currency="usd"),
                     {"id": "x", "currency": "USD"}, dict(good, extra=1), "not-a-record"]
        with tempfile.TemporaryDirectory() as path:
            left, right = Path(path) / "left.json", Path(path) / "right.json"
            right.write_text(json.dumps([good]))
            for row in malformed:
                with self.subTest(row=row):
                    left.write_text(json.dumps([row]))
                    result = run_cli(left, right)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout.strip(), "")

    def test_raw_json_rejects_duplicate_and_nonstandard_fields(self):
        with tempfile.TemporaryDirectory() as path:
            left, right = Path(path) / "left.json", Path(path) / "right.json"
            right.write_text("[]")
            for text in (
                '[{"id":"x","id":"y","currency":"USD","amount_minor":1}]',
                r'[{"id":"x","\u0069d":"y","currency":"USD","amount_minor":1}]',
                '[{"id":"x","currency":"USD","amount_minor":1,}]',
                '[{"id":"x",/*ignored*/"currency":"USD","amount_minor":1}]',
            ):
                with self.subTest(text=text):
                    left.write_text(text)
                    result = run_cli(left, right)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout.strip(), "")
        self.check_pair([{"id": r'colon: "quote" and \ slash', "currency": "EUR", "amount_minor": 0}], [])

    def test_independent_randomized_multiset_oracle(self):
        for seed in range(12):
            rng = random.Random(seed)
            def generate():
                return [{"id": f"key-{rng.randrange(12)}", "currency": rng.choice(("USD", "EUR", "GBP")),
                         "amount_minor": rng.randrange(-10000, 10001)}
                        for _ in range(rng.randrange(40))]
            left, right = generate(), generate()
            with self.subTest(seed=seed):
                self.check_pair(left, right)


    def test_indexed_groups_preserve_collision_free_keys_and_lineage(self):
        keys = ['x|EUR', 'x', '["x","EUR"]', 'a:b', 'a"b', 'a\\b', 'comma,bracket]', 'é', '🍎']
        left = [{"id": key, "currency": currency, "amount_minor": i}
                for i, key in enumerate(keys) for currency in ("USD", "EUR")]
        right = [{"id": key, "currency": currency, "amount_minor": -i}
                 for i, key in enumerate(keys[::-1]) for currency in ("USD", "EUR")]
        left += [dict(left[2]), dict(left[2])]
        right += [dict(right[-1])]
        self.check_pair(left, right)

    def test_wide_population_matches_independent_grouping(self):
        # Thousands of distinct reconciliation keys must remain within the
        # ordinary CLI test budget; no loss or duplicate merging is tolerated.
        left = [{"id": f"key-{i:05}", "currency": "USD", "amount_minor": i - 3000}
                for i in range(3500)]
        right = [{"id": f"key-{i:05}", "currency": "USD", "amount_minor": i - 3000}
                 for i in range(1750, 5250)]
        left += [dict(left[0]), dict(left[3200])]
        right += [dict(right[-1]), dict(right[200])]
        self.check_pair(left, right)
