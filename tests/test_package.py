"""Test the distributed entry point and deterministic source archive."""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
NU = Path(os.environ.get("NU", ROOT / ".build/nu")).resolve()


class PackageTests(unittest.TestCase):
    def run_package(self, source, dest):
        result = subprocess.run(["python3", str(source / "scripts/package_source.py"), str(dest)],
                                cwd=dest.parent, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return dest.read_bytes()

    def run_cli(self, entry, cwd, *args):
        return subprocess.run([str(entry), *map(str, args)], cwd=cwd,
                              capture_output=True, text=True, timeout=15)

    def test_source_archive_is_reproducible_and_relocatable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = self.run_package(ROOT, root / "one.tar.gz")
            relocated = root / "installation with spaces"
            relocated.mkdir()
            with tarfile.open(fileobj=io.BytesIO(original), mode="r:gz") as tf:
                names = tf.getnames()
                self.assertEqual(names, sorted(names))
                self.assertIn("siftmark/tests/native-summary.nu", names)
                self.assertIn("siftmark/tests/native-ingest-policy.nu", names)
                self.assertIn("siftmark/modules/summary.nu", names)
                self.assertIn("siftmark/modules/candidates.nu", names)
                self.assertIn("siftmark/modules/assignment.nu", names)
                self.assertIn("siftmark/tests/native-candidates.nu", names)
                self.assertTrue(all(n.startswith("siftmark/") and "/.build/" not in n
                                    and "/.git/" not in n for n in names))
                self.assertTrue(all(m.isfile() and m.uid == m.gid == m.mtime == 0 for m in tf.getmembers()))
                tf.extractall(relocated, filter="data")
            installed = relocated / "siftmark"
            (installed / "fixtures/private-ledger.json").write_text('{"private": true}')
            self.assertEqual(original, self.run_package(installed, root / "two.tar.gz"))
            (installed / "fixtures/private-ledger.json").unlink()
            # The runtime remains external to the source archive.
            (installed / ".build").mkdir()
            shutil.copy2(NU, installed / ".build/nu")
            native = subprocess.run(["make", "native-test"], cwd=installed,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(native.returncode, 0, native.stderr)
            link = root / "siftmark link"
            link.symlink_to(installed / "bin/siftmark")
            fixtures = ROOT / "fixtures"
            a, b = fixtures / "invoices.json", fixtures / "settlements.json"
            base = subprocess.run([str(NU), "--no-config-file", str(ROOT / "siftmark.nu"),
                                   str(a), str(b), "--receipt"], cwd=root, capture_output=True,
                                  text=True, timeout=15)
            copied = self.run_cli(link, root, a, b, "--receipt")
            self.assertEqual(base.returncode, 0, base.stderr)
            self.assertEqual(copied.returncode, 0, copied.stderr)
            self.assertEqual(base.stdout, copied.stdout)
            receipt = root / "receipt.json"
            receipt.write_text(copied.stdout)
            replay = self.run_cli(link, root, a, b, "--verify-receipt", receipt,
                                  "--expected-sha256", json.loads(copied.stdout)["receipt_sha256"])
            self.assertEqual(replay.returncode, 0, replay.stderr)
            self.assertTrue(json.loads(replay.stdout)["verified"])
            delta = self.run_cli(link, root, "compare", a, b, receipt, a, b, receipt)
            self.assertEqual(delta.returncode, 0, delta.stderr)
            self.assertEqual(json.loads(delta.stdout)["changes"], [])
            # Release acceptance exercises all installed audit commands, not
            # just the development-tree entrypoint.
            summary = self.run_cli(link, root, "summary", a, b)
            self.assertEqual(summary.returncode, 0, summary.stderr)
            counts = json.loads(summary.stdout)
            self.assertEqual(counts["group_count"], len(json.loads(copied.stdout)["report"]))
            group = json.loads(copied.stdout)["report"][0]
            explanation = self.run_cli(link, root, "explain", a, b, "--verify-receipt", receipt,
                                       "--id", group["id"], "--currency", group["currency"])
            self.assertEqual(explanation.returncode, 0, explanation.stderr)
            self.assertEqual(json.loads(explanation.stdout)["evidence"], group)
            queue = self.run_cli(link, root, "review", a, b, "--verify-receipt", receipt, "--limit", 1)
            self.assertEqual(queue.returncode, 0, queue.stderr)
            self.assertEqual(json.loads(queue.stdout)["receipt_sha256"], json.loads(copied.stdout)["receipt_sha256"])
            rule = fixtures / "policy-review.json"
            compare = self.run_cli(link, root, "policy-diff", a, b,
                                   "--baseline-policy", rule, "--candidate-policy", rule)
            self.assertEqual(compare.returncode, 3, compare.stderr)
            comparison = json.loads(compare.stdout)
            self.assertEqual(comparison["transition"], "still-denied")
            self.assertEqual(comparison["baseline"], comparison["candidate"])
            batch_manifest = installed / "fixtures/batch.json"
            batch = self.run_cli(link, root, "batch", batch_manifest)
            self.assertEqual(batch.returncode, 0, batch.stderr)
            batch_data = json.loads(batch.stdout)
            self.assertEqual([x["id"] for x in batch_data["jobs"]],
                             ["daily-strict", "split-grouped", "mapped"])
            batch_receipt = root / "batch.json"
            batch_receipt.write_text(batch.stdout)
            batch_replay = self.run_cli(link, root, "batch", batch_manifest,
                                        "--verify-batch", batch_receipt,
                                        "--expected-sha256", batch_data["batch_sha256"])
            self.assertEqual(batch_replay.returncode, 0, batch_replay.stderr)
            self.assertTrue(json.loads(batch_replay.stdout)["verified"])
            portfolio = self.run_cli(link, root, "batch-review", batch_manifest,
                                     "--verify-batch", batch_receipt,
                                     "--expected-sha256", batch_data["batch_sha256"], "--limit", 2)
            self.assertEqual(portfolio.returncode, 0, portfolio.stderr)
            page = json.loads(portfolio.stdout)
            self.assertEqual(page["batch_sha256"], batch_data["batch_sha256"])
            self.assertTrue(page["entries"])
            self.assertTrue(all(x["job_id"] in {j["id"] for j in batch_data["jobs"]} for x in page["entries"]))
            graph = self.run_cli(link, root, "candidates", a, b, "--max-gap", 1)
            self.assertEqual(graph.returncode, 0, graph.stderr)
            self.assertEqual(json.loads(graph.stdout)["format"], "siftmark-candidate-graph-v1")
            original_graph = subprocess.run([str(NU), "--no-config-file", str(ROOT / "siftmark.nu"),
                                             "candidates", str(a), str(b), "--max-gap", "1"],
                                            cwd=root, capture_output=True, text=True, timeout=15)
            self.assertEqual(original_graph.returncode, 0, original_graph.stderr)
            self.assertEqual(graph.stdout, original_graph.stdout)
            assignment = self.run_cli(link, root, "assignment", a, b)
            self.assertEqual(assignment.returncode, 0, assignment.stderr)
            self.assertEqual(json.loads(assignment.stdout)["format"], "siftmark-assignment-v1")
            original_assignment = subprocess.run([str(NU), "--no-config-file", str(ROOT / "siftmark.nu"),
                                                  "assignment", str(a), str(b)], cwd=root,
                                                 capture_output=True, text=True, timeout=15)
            self.assertEqual(original_assignment.returncode, 0, original_assignment.stderr)
            self.assertEqual(assignment.stdout, original_assignment.stdout)
            assignment_receipt = self.run_cli(link, root, "assignment", a, b, "--receipt")
            self.assertEqual(assignment_receipt.returncode, 0, assignment_receipt.stderr)
            assignment_data = json.loads(assignment_receipt.stdout)
            path = root / "assignment-receipt.json"
            path.write_text(assignment_receipt.stdout)
            replay = subprocess.run([str(NU), "--no-config-file", str(ROOT / "siftmark.nu"),
                                     "assignment", str(a), str(b), "--verify-receipt", str(path),
                                     "--expected-sha256", assignment_data["receipt_sha256"]],
                                    cwd=root, capture_output=True, text=True, timeout=15)
            self.assertEqual(replay.returncode,0,replay.stderr)
            self.assertTrue(json.loads(replay.stdout)["verified"])
            denial = self.run_cli(link, root, a, b, "--policy", fixtures / "policy-review.json", "--receipt")
            self.assertEqual(denial.returncode, 3, denial.stderr)
            self.assertFalse(json.loads(denial.stdout)["policy"]["passed"])
            (installed / "modules/core.nu").write_text((installed / "modules/core.nu").read_text() + "\n# changed\n")
            tamper = self.run_cli(link, root, a, b, "--verify-receipt", receipt)
            self.assertEqual(tamper.returncode, 2, tamper.stderr)
            self.assertEqual(tamper.stdout.strip(), "")

    def test_relocated_assignment_review_policy_and_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = self.run_package(ROOT, root / "review-source.tar.gz")
            with tarfile.open(fileobj=io.BytesIO(original), mode="r:gz") as tf:
                self.assertIn("siftmark/fixtures/assignment-policy-review.json", tf.getnames())
                tf.extractall(root, filter="data")
            installed = root / "siftmark"
            (installed / ".build").mkdir()
            shutil.copy2(NU, installed / ".build/nu")
            link = root / "assignment review entry"
            link.symlink_to(installed / "bin/siftmark")
            source_files = ROOT / "fixtures"
            installed_files = installed / "fixtures"
            a, b = installed_files / "invoices.json", installed_files / "settlements.json"
            policy = installed_files / "assignment-policy-review.json"
            self.assertEqual(policy.read_bytes(), (source_files / policy.name).read_bytes())
            flags = ["--max-gap", "100", "--identifier", "exact"]
            source = subprocess.run([str(NU), "--no-config-file", str(ROOT / "siftmark.nu"),
                "assignment-review", str(source_files / a.name), str(source_files / b.name),
                *flags, "--policy", str(source_files / policy.name), "--receipt"],
                cwd=root, capture_output=True, text=True, timeout=30)
            result = self.run_cli(link, root, "assignment-review", a, b, *flags, "--policy", policy, "--receipt")
            self.assertEqual(source.returncode, 0, source.stderr)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, source.stdout)
            sealed = json.loads(result.stdout)
            decision = sealed["result"]["decision"]
            self.assertTrue(decision["passed"])
            self.assertEqual(decision["violations"], [])
            by = {item["currency"]: item for item in decision["currencies"]}
            self.assertEqual(set(by), {"EUR", "USD"})
            usd = by["USD"]
            self.assertEqual(usd["matched_cardinality"], 3)
            self.assertEqual(usd["total_gap_billions"] * 10**9 + usd["total_gap_minor_remainder"], 100)
            self.assertEqual(usd["ambiguous_components"], 1)
            self.assertEqual(usd["left"], dict(count=4, guaranteed=2, optional=2, never=0, unmatched=1))
            self.assertEqual(usd["right"], dict(count=5, guaranteed=3, optional=0, never=2, unmatched=2))
            self.assertEqual(by["EUR"]["left"], dict(count=1, guaranteed=0, optional=0, never=1, unmatched=1))
            self.assertEqual(by["EUR"]["right"], dict(count=0, guaranteed=0, optional=0, never=0, unmatched=0))
            receipt = root / "review.json"
            receipt.write_text(result.stdout)
            replay = self.run_cli(link, root, "assignment-review", a, b, *flags, "--policy", policy,
                                  "--verify-receipt", receipt, "--expected-sha256", sealed["receipt_sha256"])
            self.assertEqual(replay.returncode, 0, replay.stderr)
            self.assertTrue(json.loads(replay.stdout)["verified"])
            self.assertTrue(json.loads(replay.stdout)["policy_passed"])
            rules = json.loads(policy.read_text())
            rules["assignment_budgets"]["USD"]["max_total_gap_minor"] = 99
            strict = root / "strict-policy.json"
            strict.write_text(json.dumps(rules))
            wrong_rule = self.run_cli(link, root, "assignment-review", a, b, *flags, "--policy", strict,
                                      "--verify-receipt", receipt)
            self.assertEqual(wrong_rule.returncode, 2, wrong_rule.stderr)
            changed = root / "changed-fixture.json"
            changed.write_bytes(a.read_bytes() + bytes([10]))
            self.assertEqual(json.loads(changed.read_text()), json.loads(a.read_text()))
            wrong_source = self.run_cli(link, root, "assignment-review", changed, b, *flags, "--policy", policy,
                                        "--verify-receipt", receipt)
            self.assertEqual(wrong_source.returncode, 2, wrong_source.stderr)
            wrong_operation = self.run_cli(link, root, "assignment-coverage", a, b, *flags,
                                           "--verify-receipt", receipt)
            self.assertEqual(wrong_operation.returncode, 2, wrong_operation.stderr)
            denied = self.run_cli(link, root, "assignment-review", a, b, *flags, "--policy", strict, "--receipt")
            self.assertEqual(denied.returncode, 3, denied.stderr)
            denial = json.loads(denied.stdout)
            self.assertFalse(denial["result"]["decision"]["passed"])
            self.assertEqual([(v["currency"], v["code"]) for v in denial["result"]["decision"]["violations"]],
                             [("USD", "gap-budget")])
            receipt.write_text(denied.stdout)
            replay_denied = self.run_cli(link, root, "assignment-review", a, b, *flags, "--policy", strict,
                                         "--verify-receipt", receipt,
                                         "--expected-sha256", denial["receipt_sha256"])
            self.assertEqual(replay_denied.returncode, 3, replay_denied.stderr)
            self.assertTrue(json.loads(replay_denied.stdout)["verified"])
            self.assertFalse(json.loads(replay_denied.stdout)["policy_passed"])
            # The synthetic policy/captures are read-only and no output is written beside them.
            for name in (a.name, b.name, policy.name):
                self.assertEqual((installed_files / name).read_bytes(), (source_files / name).read_bytes())

    def test_runtime_gate_and_source_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = self.run_package(ROOT, root / "source.tar.gz")
            with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tf:
                tf.extractall(root, filter="data")
            source = root / "siftmark"
            entry = source / "bin/siftmark"
            result = self.run_cli(entry, root, "--help")
            self.assertEqual(result.returncode, 2)
            self.assertIn("bootstrap", result.stderr)
            (source / ".build").mkdir()
            fake = source / ".build/nu"
            fake.write_text("#!/bin/sh\necho 0.117.0\n")
            fake.chmod(0o755)
            result = self.run_cli(entry, root, "--help")
            self.assertEqual(result.returncode, 2)
            self.assertIn("0.118.0", result.stderr)
            (source / "modules/core.nu").unlink()
            (source / "modules/core.nu").symlink_to(ROOT / "modules/core.nu")
            bad = root / "bad.tar.gz"
            result = subprocess.run(["python3", str(source / "scripts/package_source.py"), str(bad)],
                                    capture_output=True, text=True, timeout=15)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(bad.exists())
