"""Independent byte fingerprints and source-bound native receipt replay."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_grouped import oracle
from test_reconcile import expected

ROOT = Path(__file__).resolve().parents[1]
NU = os.environ.get("NU", "nu")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


class ReceiptTests(unittest.TestCase):
    def run_cli(self, *args, root=ROOT, cwd=None):
        return subprocess.run([NU, "--no-config-file", str(root / "siftmark.nu"), *map(str, args)],
                              cwd=cwd or root, text=True, capture_output=True, timeout=60)

    def successful_receipt(self, left, right, *extra, root=ROOT, cwd=None):
        result = self.run_cli(left, right, *extra, "--receipt", root=root, cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout, json.loads(result.stdout)

    def check_digest(self, receipt):
        claimed = receipt["receipt_sha256"]
        self.assertEqual(claimed, digest(encode({k: v for k, v in receipt.items() if k != "receipt_sha256"})))
        return claimed

    def assert_rejected(self, *args, **kwargs):
        result = self.run_cli(*args, **kwargs)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(result.stdout.strip(), "")
        return result

    def test_exact_source_bytes_and_native_report_replay(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            a, b, rec = (root / name for name in ("a.json", "b.json", "receipt.json"))
            left = [{"id":"000é", "currency":"USD", "amount_minor":30},
                    {"id":"000é", "currency":"USD", "amount_minor":70}]
            right = [{"id":"000é", "currency":"USD", "amount_minor":100}]
            a.write_bytes(json.dumps(left, ensure_ascii=False, indent=2).encode() + b"\r\n")
            b.write_bytes(encode(right))
            original = a.read_bytes(), b.read_bytes()
            raw, receipt = self.successful_receipt(a, b, "--grouped")
            raw_again, _ = self.successful_receipt(a, b, "--grouped", cwd=root)
            self.assertEqual(raw, raw_again)
            self.assertEqual(receipt["format"], "siftmark-receipt-v1")
            self.assertEqual(receipt["runtime"], "0.118.0")
            self.assertEqual(receipt["mode"], "grouped")
            self.assertEqual(receipt["sources"], {
                "left":{"sha256":digest(original[0]),"bytes":len(original[0])},
                "right":{"sha256":digest(original[1]),"bytes":len(original[1])}, "schema":None})
            for path, sha in receipt["implementation"].items():
                self.assertEqual(sha, digest((ROOT / path).read_bytes()))
            self.assertEqual(receipt["report"], oracle(expected(left, right)))
            sha = self.check_digest(receipt)
            rec.write_text(raw)
            result = self.run_cli(a, b, "--grouped", "--verify-receipt", rec, "--expected-sha256", sha, cwd=root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), {"verified":True,"receipt_sha256":sha,"group_count":1})
            self.assertEqual((a.read_bytes(), b.read_bytes()), original)
            self.assertEqual(rec.read_text(), raw)
            # Default mode and its historical report shape are independent.
            self.assertEqual(json.loads(self.run_cli(a,b).stdout), expected(left,right))
            self.assert_rejected(a,b,"--verify-receipt",rec)
            self.assert_rejected(a,b,"--grouped","--verify-receipt",rec,"--expected-sha256","0"*64)
            self.assert_rejected(a,b,"--expected-sha256",sha)
            self.assert_rejected(a,b,"--receipt","--verify-receipt",rec)
            # Same decoded rows but different input byte identity means different evidence.
            a.write_bytes(original[0]+b" ")
            self.assert_rejected(a,b,"--grouped","--verify-receipt",rec)

    def test_mapped_schema_exact_bytes_and_tampered_rehashed_report(self):
        with tempfile.TemporaryDirectory() as temp:
            rec = Path(temp) / "evidence.json"
            schema = Path(temp) / "schema.json"
            schema.write_bytes((ROOT / "fixtures/mapped-schema.json").read_bytes())
            a = ROOT / "fixtures/mapped-invoices.csv"
            b = ROOT / "fixtures/mapped-settlements.json"
            raw, receipt = self.successful_receipt(a,b,"--schema",schema,"--grouped")
            self.assertEqual(receipt["sources"]["schema"]["sha256"], digest(schema.read_bytes()))
            sha = self.check_digest(receipt)
            rec.write_text(raw)
            result = self.run_cli(a,b,"--schema",schema,"--grouped","--verify-receipt",rec)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads(result.stdout)["receipt_sha256"],sha)
            # A different encoding of the same schema is a different source.
            pristine = schema.read_bytes()
            schema.write_bytes(pristine+b"\n")
            self.assert_rejected(a,b,"--schema",schema,"--grouped","--verify-receipt",rec)
            schema.write_bytes(pristine)
            receipt["report"][0]["status"]="group-balanced" if receipt["report"][0]["status"]!="group-balanced" else "group-mismatch"
            receipt["receipt_sha256"]=digest(encode({k:v for k,v in receipt.items() if k!="receipt_sha256"}))
            rec.write_bytes(encode(receipt)+b"\n")
            self.assert_rejected(a,b,"--schema",schema,"--grouped","--verify-receipt",rec)
            # Duplicate members, whitespace and arbitrary JSON re-encoding cannot be canonical receipts.
            rec.write_text(raw.replace('"format":','"format":"forged","format":',1))
            self.assert_rejected(a,b,"--schema",schema,"--grouped","--verify-receipt",rec)
            rec.write_text("\n"+raw)
            self.assert_rejected(a,b,"--schema",schema,"--grouped","--verify-receipt",rec)

    def test_empty_ledgers_and_nonregular_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            a,b,rec = (root / name for name in ("a","b","receipt"))
            a.write_bytes(b"[]")
            b.write_bytes(b"[]")
            raw, receipt = self.successful_receipt(a,b)
            self.assertEqual(receipt["report"], [])
            sha = self.check_digest(receipt)
            rec.write_text(raw.rstrip("\n"))
            result = self.run_cli(a,b,"--verify-receipt",rec,"--expected-sha256",sha)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads(result.stdout)["group_count"],0)
            rec.unlink()
            if hasattr(os, "mkfifo"):
                os.mkfifo(rec)
                result = self.assert_rejected(a,b,"--verify-receipt",rec)
                self.assertIn("regular file", result.stderr)

    def test_source_implementation_identity(self):
        import shutil
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            copy = root / "copy"
            copy.mkdir()
            shutil.copy(ROOT / "siftmark.nu", copy)
            shutil.copytree(ROOT / "modules", copy / "modules")
            a,b = ROOT / "fixtures/invoices.json", ROOT / "fixtures/settlements.json"
            raw,receipt=self.successful_receipt(a,b)
            rec=root/"receipt";rec.write_text(raw)
            ok=self.run_cli(a,b,"--verify-receipt",rec,root=copy)
            self.assertEqual(ok.returncode,0,ok.stderr)
            changed=copy/"modules/core.nu"
            changed.write_text(changed.read_text()+"\n# changes the exact source identity\n")
            self.assert_rejected(a,b,"--verify-receipt",rec,root=copy)

    def test_graph_receipt_binds_operation_rule_and_exact_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp)
            a,b,rec = (d/name for name in ("a.json","b.json","receipt.json"))
            left = [{"id":"x","currency":"USD","amount_minor":i} for i in (0,1)]
            right = [{"id":"x","currency":"USD","amount_minor":i} for i in (0,2)]
            a.write_bytes(encode(left)); b.write_bytes(encode(right))
            original = a.read_bytes(),b.read_bytes()
            for op,fmt in [("candidates","siftmark-candidate-graph-receipt-v1"),("assignment","siftmark-assignment-receipt-v1")]:
                flags = ["--max-gap","2", "--identifier","exact"]
                if op == "assignment":
                    flags += ["--state-cap","100"]
                plain = self.run_cli(op,a,b,*flags)
                self.assertEqual(plain.returncode,0,plain.stderr)
                result = self.run_cli(op,a,b,*flags,"--receipt")
                self.assertEqual(result.returncode,0,result.stderr)
                data = json.loads(result.stdout)
                self.assertEqual(data["format"],fmt)
                self.assertEqual(data["operation"],op)
                self.assertEqual(data["result"],json.loads(plain.stdout))
                self.assertEqual(data["runtime"],"0.118.0")
                self.assertEqual(set(data["implementation"]),{"siftmark.nu","modules/core.nu","modules/ingest.nu","modules/candidates.nu"} | ({"modules/assignment.nu"} if op=="assignment" else set()))
                for path,sha in data["implementation"].items():
                    self.assertEqual(sha,digest((ROOT/path).read_bytes()))
                sha=self.check_digest(data)
                rec.write_text(result.stdout)
                replay=self.run_cli(op,a,b,*flags,"--verify-receipt",rec,"--expected-sha256",sha,cwd=d)
                self.assertEqual(replay.returncode,0,replay.stderr)
                self.assertEqual(json.loads(replay.stdout),{"verified":True,"operation":op,"receipt_sha256":sha})
                self.assert_rejected(op,a,b,"--max-gap","3","--verify-receipt",rec)
                self.assert_rejected(op,a,b,*flags,"--verify-receipt",rec,"--expected-sha256","0"*64)
                self.assert_rejected(op,a,b,*flags,"--expected-sha256",sha)
                self.assert_rejected(op,a,b,*flags,"--receipt","--verify-receipt",rec)
                other = "assignment" if op=="candidates" else "candidates"
                self.assert_rejected(other,a,b,"--max-gap","2","--verify-receipt",rec)
                if op=="assignment":
                    self.assert_rejected(op,a,b,"--max-gap","2","--state-cap","101","--verify-receipt",rec)
                a.write_bytes(original[0]+b" ")
                self.assert_rejected(op,a,b,*flags,"--verify-receipt",rec)
                a.write_bytes(original[0])
                data["result"]["format"]="forged"
                data["receipt_sha256"]=digest(encode({k:v for k,v in data.items() if k!="receipt_sha256"}))
                rec.write_bytes(encode(data)+b"\n")
                self.assert_rejected(op,a,b,*flags,"--verify-receipt",rec)
                rec.write_text(result.stdout.replace('"operation":','"operation":"forged","operation":',1))
                self.assert_rejected(op,a,b,*flags,"--verify-receipt",rec)
                rec.write_text(result.stdout)
                self.assertEqual((a.read_bytes(),b.read_bytes()),original)

    def test_graph_receipt_rejects_implementation_change_and_nonregular(self):
        import shutil
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp); relocated=d/"source"; relocated.mkdir()
            shutil.copy(ROOT/"siftmark.nu",relocated)
            shutil.copytree(ROOT/"modules",relocated/"modules")
            a,b=ROOT/"fixtures/invoices.json",ROOT/"fixtures/settlements.json"
            result=self.run_cli("assignment",a,b,"--receipt")
            self.assertEqual(result.returncode,0,result.stderr)
            rec=d/"receipt";rec.write_text(result.stdout)
            ok=self.run_cli("assignment",a,b,"--verify-receipt",rec,root=relocated)
            self.assertEqual(ok.returncode,0,ok.stderr)
            path=relocated/"modules/assignment.nu"
            path.write_text(path.read_text()+"\n# exact source identity changed\n")
            self.assert_rejected("assignment",a,b,"--verify-receipt",rec,root=relocated)
            if hasattr(os,"mkfifo"):
                rec.unlink();os.mkfifo(rec)
                bad=self.assert_rejected("assignment",a,b,"--verify-receipt",rec)
                self.assertIn("regular file",bad.stderr)

    def test_assignment_scenario_comparison_replays_both_rules_and_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp)
            a,b,base,candidate=(d/name for name in ("a","b","baseline","candidate"))
            a.write_bytes(encode([{"id":"x","currency":"USD","amount_minor":v} for v in (0,0)]))
            b.write_bytes(encode([{"id":"x","currency":"USD","amount_minor":v} for v in (0,2)]))
            for gap,path in ((0,base),(2,candidate)):
                result=self.run_cli("assignment",a,b,"--max-gap",gap,"--receipt")
                self.assertEqual(result.returncode,0,result.stderr)
                path.write_text(result.stdout)
            before=json.loads(base.read_text());after=json.loads(candidate.read_text())
            args=["assignment-compare",a,b,base,candidate,"--baseline-max-gap",0,"--candidate-max-gap",2,
                  "--baseline-sha256",before["receipt_sha256"],"--candidate-sha256",after["receipt_sha256"]]
            result=self.run_cli(*args)
            self.assertEqual(result.returncode,0,result.stderr)
            data=json.loads(result.stdout)
            self.assertEqual(data["format"],"siftmark-assignment-scenario-v1")
            self.assertEqual(data["baseline"]["receipt_sha256"],before["receipt_sha256"])
            self.assertEqual(data["candidate"]["receipt_sha256"],after["receipt_sha256"])
            self.assertEqual(data["baseline"]["objective"]["cardinality"],1)
            self.assertEqual(data["candidate"]["objective"]["cardinality"],2)
            self.assertEqual(data["candidate"]["optimum_count"],2)
            self.assertEqual(data["baseline"]["optimum_count"],2)
            self.assertEqual(len(data["edge_changes"]["added"]),2)
            self.assertEqual(data["edge_changes"]["removed"],[])
            self.assertEqual(len(data["possible_changes"]["added"]),2)
            self.assertEqual(data["forced_changes"]["added"],[])
            self.assertEqual(result.stdout,self.run_cli(*args,cwd=d).stdout)
            self.assert_rejected(*args,"--state-cap",99)
            forged=after.copy();forged["operation"]="candidates"
            candidate.write_bytes(encode(forged))
            self.assert_rejected(*args)
            candidate.write_bytes(encode(after)+b"\n")
            self.assertEqual(self.run_cli(*args).returncode,0)
            a.write_bytes(a.read_bytes()+b" ")
            self.assert_rejected(*args)
