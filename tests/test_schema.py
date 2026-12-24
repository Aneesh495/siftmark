"""Independent CSV/JSON export fixtures and explicit mapping oracle."""
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_reconcile import expected

ROOT = Path(__file__).resolve().parents[1]
NU = os.environ.get("NU", "nu")


def mapping(left_format="csv", right_format="json"):
    return {
        "version": 1,
        "left": {"format": left_format, "id": "invoice.no", "currency": "ccy",
                 "amount_minor": "minor", "extra": ["memo"]},
        "right": {"format": right_format, "id": "external", "currency": "iso",
                  "amount_minor": "paid_minor", "extra": ["description"]},
    }


def csv_text(headers, rows):
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(headers)
    writer.writerows(rows)
    return output.getvalue()


def reference_with_lineage(left, right, schema):
    normalized = []
    for rows, shape in ((left, schema["left"]), (right, schema["right"])):
        normalized.append([{"id": row[shape["id"]], "currency": row[shape["currency"]],
                            "amount_minor": int(row[shape["amount_minor"]])} for row in rows])
    result = expected(*normalized)
    for group in result:
        for side, rows in (("left", left), ("right", right)):
            for row in group[side]:
                row["source"] = rows[row["position"]]
    return result


class SchemaTests(unittest.TestCase):
    def run_mapped(self, schema, left, right):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = [root / name for name in ("left.export", "right.export", "schema.json")]
            paths[0].write_bytes(left.encode("utf-8"))
            paths[1].write_bytes(right.encode("utf-8"))
            paths[2].write_text(schema if isinstance(schema, str) else json.dumps(schema))
            result = subprocess.run([NU, "--no-config-file", str(ROOT / "siftmark.nu"),
                                     str(paths[0]), str(paths[1]), "--schema", str(paths[2])],
                                    cwd=ROOT, capture_output=True, text=True, timeout=30)
            self.assertEqual(paths[0].read_bytes(), left.encode("utf-8"))
            self.assertEqual(paths[1].read_bytes(), right.encode("utf-8"))
            return result

    def assert_rejected(self, schema, left, right, message=None):
        result = self.run_mapped(schema, left, right)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "")
        if message:
            self.assertIn(message, result.stderr)

    def test_mixed_formats_keep_exact_keys_minor_units_and_raw_records(self):
        left_rows = [
            {"invoice.no": "007", "ccy": "USD", "minor": "-12", "memo": 'quoted, "word"'},
            {"invoice.no": "007", "ccy": "EUR", "minor": "0", "memo": "line\r\nbreak"},
            {"invoice.no": "007", "ccy": "USD", "minor": "-12", "memo": "duplicate"},
            {"invoice.no": "0001", "ccy": "GBP", "minor": "9223372036854775807", "memo": ""},
            {"invoice.no": "x|EUR", "ccy": "USD", "minor": "-9223372036854775808", "memo": "é"},
        ]
        right_rows = [
            {"external": "007", "iso": "USD", "paid_minor": -12, "description": "settled"},
            {"external": "007", "iso": "EUR", "paid_minor": 0, "description": None},
            {"external": "0001", "iso": "GBP", "paid_minor": 9223372036854775807, "description": True},
            {"external": "x|EUR", "iso": "USD", "paid_minor": -9223372036854775808, "description": 42},
        ]
        headers = ["memo", "minor", "ccy", "invoice.no"]
        result = self.run_mapped(mapping(), csv_text(headers, [[r[h] for h in headers] for r in left_rows]),
                                 json.dumps(right_rows))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), reference_with_lineage(left_rows, right_rows, mapping()))

    def test_header_only_and_empty_json(self):
        schema = mapping()
        result = self.run_mapped(schema, csv_text(["invoice.no", "ccy", "minor", "memo"], []), "[]")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [])

    def test_reject_ambiguous_mapping_and_wrong_version(self):
        valid = mapping()
        for invalid in (dict(valid, version=2), dict(valid, version="1"),
                        dict(valid, left=dict(valid["left"], id="ccy")),
                        dict(valid, left=dict(valid["left"], extra=["ccy"])),
                        dict(valid, left=dict(valid["left"], format="tsv")),
                        dict(valid, left=dict(valid["left"], extra=[""]))):
            with self.subTest(invalid=invalid):
                self.assert_rejected(invalid, "invoice.no,ccy,minor,memo\n", "[]")

    def test_reject_inexact_csv_and_ambiguous_headers(self):
        header = "invoice.no,ccy,minor,memo\n"
        for body in ("x,USD,1.5,note\n", "x,USD,1e3,note\n", "x,USD,+1,note\n",
                     "x,USD, 1,note\n", "x,USD,9223372036854775808,note\n",
                     "x,USD,01,note\n", "x,USD,1\n", 'x,USD,1,"unclosed\n',
                     'x,USD,1,bad"quote\n', "x,USD,1,note\n\ny,USD,2,note\n"):
            with self.subTest(body=body):
                self.assert_rejected(mapping(), header + body, "[]")
        for header in ("invoice.no,ccy,minor,ccy\n", "invoice.no,ccy,minor,unknown\n",
                       "invoice.no,ccy,minor\n"):
            self.assert_rejected(mapping(), header, "[]")

    def test_reject_duplicate_json_fields_and_wrong_native_money_type(self):
        schema = mapping("json", "json")
        for payload in ('[{"invoice.no":"x","invoice.no":"y","ccy":"USD","minor":1,"memo":null}]',
                        '[{"invoice.no":"x","ccy":"USD","minor":"1","memo":null}]',
                        '[{"invoice.no":"x","ccy":"USD","minor":1,"memo":{"hidden":1}}]',
                        '[{"invoice.no":"x","ccy":"USD","minor":1,"memo":1.5}]',
                        '[{"invoice.no":"x","ccy":"USD","minor":1,"memo":[]}]'):
            self.assert_rejected(schema, payload, "[]")
        duplicate_schema = json.dumps(schema).replace('"version": 1', '"version": 1, "version": 1')
        self.assert_rejected(duplicate_schema, "[]", "[]")

    def test_inverse_format_and_quoted_csv_lineage(self):
        schema = mapping("json", "csv")
        left = [{"invoice.no": "000", "ccy": "USD", "minor": 0, "memo": "a\nline"},
                {"invoice.no": "000", "ccy": "EUR", "minor": -42, "memo": "é"}]
        right = [{"external": "000", "iso": "EUR", "paid_minor": "-42", "description": "one"},
                 {"external": "000", "iso": "USD", "paid_minor": "0", "description": 'a,"b"'},
                 {"external": "🍎", "iso": "GBP", "paid_minor": "4", "description": "two\nlines"}]
        headers = list(right[0])
        result = self.run_mapped(schema, json.dumps(left),
                                 csv_text(headers, [[row[h] for h in headers] for row in right]))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), reference_with_lineage(left, right, schema))

    def test_zero_extra_fields_and_json_integer_bounds(self):
        schema = mapping("json", "json")
        schema["left"]["extra"] = []
        schema["right"]["extra"] = []
        a = [{"invoice.no": "0001", "ccy": "USD", "minor": -2**63}]
        b = [{"external": "0001", "iso": "USD", "paid_minor": -2**63}]
        result = self.run_mapped(schema, json.dumps(a), json.dumps(b))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), reference_with_lineage(a, b, schema))
        for amount in (2**63, -(2**63)-1, 1.0, True, None):
            with self.subTest(amount=amount):
                self.assert_rejected(schema, json.dumps([dict(a[0], minor=amount)]), "[]")
        # A duplicate plus missing field must not be hidden by the total count.
        self.assert_rejected(schema, '[{"invoice.no":"x","invoice.no":"y","ccy":"USD"}]', "[]")

    def test_nonregular_source_rejected_without_opening(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("named pipes are not supported on this platform")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipe, good = root / "pipe", root / "right.json"
            os.mkfifo(pipe)
            good.write_text("[]")
            result = subprocess.run([NU, "--no-config-file", str(ROOT / "siftmark.nu"),
                                     str(pipe), str(good)], cwd=ROOT, capture_output=True,
                                    text=True, timeout=3)
            self.assertNotEqual(result.returncode, 0, result.stderr)
            self.assertIn("regular file", result.stderr)
            self.assertFalse(result.stdout)

    def test_wide_mapped_csv_and_json_match_independent_oracle(self):
        schema = mapping()
        left = [{"invoice.no": f"{i:05}", "ccy": "USD", "minor": str(i - 4500),
                 "memo": 'quoted, "source"'} for i in range(3500)]
        right = [{"external": f"{i:05}", "iso": "USD", "paid_minor": i - 4500,
                  "description": "same"} for i in range(1750, 5250)]
        left += [dict(left[0]), dict(left[-1])]
        right += [dict(right[0]), dict(right[-1])]
        headers = list(left[0])
        result = self.run_mapped(schema, csv_text(headers, [[row[h] for h in headers] for row in left]),
                                 json.dumps(right))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), reference_with_lineage(left, right, schema))
