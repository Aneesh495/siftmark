"""Independent currency-qualified snapshot oracle and full replay checks."""
import json
import os
from pathlib import Path
import random
import subprocess
import tempfile
import unittest

from test_reconcile import expected
from test_grouped import oracle
from test_receipts import encode, digest

ROOT = Path(__file__).resolve().parents[1]
NU = os.environ.get("NU", "nu")


def delta(previous, current):
    a = {(x["id"], x["currency"]): x for x in previous}
    b = {(x["id"], x["currency"]): x for x in current}
    changes = []
    unchanged = 0
    for key in sorted(a.keys() | b.keys()):
        old, new = a.get(key), b.get(key)
        if old == new:
            unchanged += 1
        else:
            changes.append(dict(id=key[0], currency=key[1],
                                change="added" if old is None else "removed" if new is None else "changed",
                                previous=old, current=new))
    return changes, unchanged


class CompareTests(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([NU, "--no-config-file", str(ROOT / "siftmark.nu"), *map(str,args)],
                              text=True, capture_output=True, timeout=30)

    def snapshots(self, root, before, after, *flags):
        files = []
        receipts = []
        for label, pair in [("previous", before), ("current", after)]:
            a, b, receipt = (root / f"{label}-{name}.json" for name in ["a", "b", "receipt"])
            a.write_bytes(encode(pair[0]))
            b.write_bytes(encode(pair[1]))
            result = self.cli(a, b, *flags, "--receipt")
            self.assertIn(result.returncode, (0, 3), result.stderr)
            receipt.write_text(result.stdout)
            receipts.append(json.loads(result.stdout))
            files.extend([a,b,receipt])
        return files, receipts

    def verify_delta(self, root, before, after, *flags):
        files, receipts = self.snapshots(root, before, after, *flags)
        r = self.cli("compare", *files, *flags)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        a, b = [expected(*pair) for pair in [before, after]]
        if "--grouped" in flags:
            a, b = oracle(a), oracle(b)
        changes, unchanged = delta(a,b)
        self.assertEqual(data["changes"], changes)
        self.assertEqual(data["unchanged_count"], unchanged)
        self.assertEqual(data["previous_sha256"], receipts[0]["receipt_sha256"])
        self.assertEqual(data["current_sha256"], receipts[1]["receipt_sha256"])
        self.assertEqual(data["format"], "siftmark-comparison-v1")
        self.assertEqual(self.cli("compare", *files, *flags,
                                  "--previous-sha256", receipts[0]["receipt_sha256"],
                                  "--current-sha256", receipts[1]["receipt_sha256"]).stdout, r.stdout)
        for label in ("--previous-sha256","--current-sha256"):
            rejected = self.cli("compare",*files,*flags,label,"0"*64)
            self.assertEqual(rejected.returncode, 2, rejected.stderr)
            self.assertEqual(rejected.stdout.strip(), "")
        return files, receipts

    def test_full_lineage_currency_and_status(self):
        def row(k,c,n): return dict(id=k,currency=c,amount_minor=n)
        before = ([row("a","USD",10),row("a","EUR",5),row("same","USD",8),row("removed","USD",1)],
                  [row("a","USD",10),row("a","EUR",5),row("same","USD",8)])
        after = ([row("a","USD",12),row("a","EUR",5),row("same","USD",8),row("new","USD",3)],
                 [row("a","USD",12),row("a","EUR",5),row("same","USD",8)])
        for flags in [(), ("--grouped",)]:
            with tempfile.TemporaryDirectory() as temp:
                self.verify_delta(Path(temp),before,after,*flags)

    def test_randomized_independent_oracle_and_empty(self):
        rng = random.Random(720)
        for i in range(12):
            def rows():
                return [dict(id=rng.choice(["x.y","x/y","é","x"]),currency=rng.choice(["USD","EUR"]),
                             amount_minor=rng.randrange(-50,51)) for _ in range(rng.randrange(8))]
            before, after = (rows(),rows()), (rows(),rows())
            if i == 0: before=after=([],[])
            with tempfile.TemporaryDirectory() as temp:
                self.verify_delta(Path(temp),before,after,* (("--grouped",) if i%2 else ()))

    def test_tampering_either_snapshot_rejected_without_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            file, receipts = self.snapshots(root, ([],[]), ([dict(id="a",currency="USD",amount_minor=1)],[]))
            for idx in (2,5):
                original = file[idx].read_bytes()
                forged = receipts[idx // 3] | {"report":[] if idx == 5 else receipts[1]["report"]}
                forged["receipt_sha256"] = digest(encode({k:v for k,v in forged.items() if k!="receipt_sha256"}))
                file[idx].write_bytes(encode(forged))
                r=self.cli("compare",*file)
                self.assertEqual(r.returncode,2,r.stderr)
                self.assertEqual(r.stdout.strip(),"")
                file[idx].write_bytes(original)
            file[0].write_bytes(b"[] ")
            r=self.cli("compare",*file)
            self.assertEqual(r.returncode,2,r.stderr)
            self.assertEqual(r.stdout.strip(),"")

    def test_policy_denial_and_verified_comparison(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            policy = ROOT/"fixtures/policy-review.json"
            rows = [dict(id=str(i),currency="USD",amount_minor=1) for i in range(6)]
            files, receipts = self.snapshots(root, ([],[]), (rows,[]), "--policy",policy)
            self.assertTrue(receipts[0]["policy"]["passed"])
            self.assertFalse(receipts[1]["policy"]["passed"])
            r=self.cli("compare",*files,"--policy",policy)
            self.assertEqual(r.returncode,3,r.stderr)
            data=json.loads(r.stdout)
            self.assertEqual(data["previous_policy_passed"],True)
            self.assertEqual(data["current_policy_passed"],False)
            self.assertEqual(data["changes"],delta([],expected(rows,[]))[0])
            # A previously denied snapshot is still denial evidence, even if current passes.
            reverse=self.cli("compare",*files[3:],*files[:3],"--policy",policy)
            self.assertEqual(reverse.returncode,3,reverse.stderr)
            self.assertFalse(json.loads(reverse.stdout)["previous_policy_passed"])
            self.assertTrue(json.loads(reverse.stdout)["current_policy_passed"])
            r=self.cli("compare",*files)
            self.assertEqual(r.returncode,2,r.stderr)
            self.assertEqual(r.stdout.strip(),"")

    def test_mapped_extras_and_byte_only_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            schema=ROOT/"fixtures/mapped-schema.json"
            left=ROOT/"fixtures/mapped-invoices.csv"
            right=ROOT/"fixtures/mapped-settlements.json"
            current_left=root/"current.csv"
            current_right=root/"current.json"
            current_left.write_text(left.read_text().replace("July, recurring","July, revised memo"))
            current_right.write_bytes(right.read_bytes()+b" ")
            a,b=root/"a.receipt",root/"b.receipt"
            before=self.cli(left,right,"--schema",schema,"--receipt")
            after=self.cli(current_left,current_right,"--schema",schema,"--receipt")
            self.assertEqual(before.returncode,0,before.stderr)
            self.assertEqual(after.returncode,0,after.stderr)
            a.write_text(before.stdout)
            b.write_text(after.stdout)
            result=self.cli("compare",left,right,a,current_left,current_right,b,"--schema",schema)
            self.assertEqual(result.returncode,0,result.stderr)
            value=json.loads(result.stdout)
            self.assertEqual(len(value["changes"]),1)
            change=value["changes"][0]
            self.assertEqual((change["id"],change["currency"],change["change"]),("0007","USD","changed"))
            self.assertEqual(change["previous"]["status"],change["current"]["status"])
            self.assertEqual(change["current"]["left"][0]["source"]["memo"],"July, revised memo")
            self.assertEqual(value["unchanged_count"],4)
            self.assertNotEqual(value["previous_sha256"],value["current_sha256"])
            # Byte-only changes bind distinct receipts without fabricating group changes.
            current_left.write_bytes(left.read_bytes())
            revised=self.cli(current_left,current_right,"--schema",schema,"--receipt")
            self.assertEqual(revised.returncode,0,revised.stderr)
            b.write_text(revised.stdout)
            result=self.cli("compare",left,right,a,current_left,current_right,b,"--schema",schema)
            self.assertEqual(result.returncode,0,result.stderr)
            value=json.loads(result.stdout)
            self.assertEqual(value["changes"],[])
            self.assertEqual(value["unchanged_count"],5)
            self.assertNotEqual(value["previous_sha256"],value["current_sha256"])
