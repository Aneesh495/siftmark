"""Independent policy oracle and evidence for review-only reconciliation gates."""
import copy
import hashlib
import json
import os
import random
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
NU = os.environ.get("NU", "nu")
MAX = 2**63 - 1
MIN = -2**63
STATUSES = ("ambiguous", "changed", "group-mismatch", "left-only", "right-only")


def row(id, amount, currency="USD"):
    return {"id":id,"currency":currency,"amount_minor":amount}

def policy(limit=100, **budgets):
    return {"version":1, "status_budgets":{**dict.fromkeys(STATUSES, 0), **budgets},
            "currency_budgets_minor":{"USD":limit, "EUR":0}}

def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()

def expected_decision(report, limits):
    counts = {s:sum(row["status"] == s for row in report) for s in STATUSES}
    category_denied = any(counts[s] > limits["status_budgets"][s] for s in STATUSES)
    currency_denied = False
    for cur in {r["currency"] for r in report}:
        if cur not in limits["currency_budgets_minor"]:
            currency_denied = True
            continue
        total = 0
        for r in report:
            if r["currency"] != cur or r["status"] in ("ambiguous","left-only","right-only"):
                continue
            if "difference_minor" in r:
                delta = r["difference_minor"]
            else:
                delta = r["left"][0]["amount_minor"] - r["right"][0]["amount_minor"]
            total += abs(delta)
        currency_denied |= total > limits["currency_budgets_minor"][cur]
    return not (category_denied or currency_denied)


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.left, self.right, self.rule, self.receipt = (self.dir/n for n in ("a","b","policy","receipt"))

    def invoke(self, *args, root=ROOT):
        return subprocess.run([NU,"--no-config-file",str(root/"siftmark.nu"),str(self.left),str(self.right),*map(str,args)],
                              cwd=self.dir,capture_output=True,text=True,timeout=30)

    def setup_case(self, left, right, rule):
        self.left.write_bytes(encode(left)); self.right.write_bytes(encode(right))
        self.rule.write_bytes(rule if isinstance(rule,bytes) else encode(rule))

    def decision(self, left, right, rule, *extra):
        self.setup_case(left,right,rule)
        result=self.invoke("--policy",self.rule,*extra)
        self.assertIn(result.returncode,(0,3),result.stderr)
        value=json.loads(result.stdout)
        self.assertEqual(value["policy"]["passed"],result.returncode==0)
        self.assertEqual(value["policy"]["passed"],expected_decision(value["report"],rule))
        return value

    def test_cumulative_absolute_budget_and_no_cross_currency_netting(self):
        a=[row("a",100),row("b",100),row("c",10,"EUR")]
        b=[row("a",40),row("b",160),row("c",10,"EUR")]
        denied=self.decision(a,b,policy(100,changed=2))
        self.assertFalse(denied["policy"]["passed"])
        self.assertEqual(denied["policy"]["status_counts"]["changed"],2)
        self.assertEqual(denied["policy"]["currencies"][0]["currency"],"EUR")
        self.assertEqual(denied["policy"]["currencies"][0]["absolute_difference_minor"],0)
        self.assertEqual(denied["policy"]["currencies"][1]["first_exceeding_id"],"b")
        allowed=self.decision(a,b,policy(120,changed=2))
        self.assertTrue(allowed["policy"]["passed"])
        self.assertEqual(allowed["policy"]["currencies"][1]["absolute_difference_minor"],120)

    def test_absent_ambiguous_and_zero_are_distinct(self):
        a=[row("absent",0),row("dup",3),row("dup",3),row("zero",0)]
        b=[row("zero",0),row("dup",6)]
        strict=self.decision(a,b,policy(0,ambiguous=1,**{"left-only":1}))
        cur=strict["policy"]["currencies"][0]
        self.assertEqual(cur["comparable_groups"],1)
        self.assertEqual(cur["unmeasured_groups"],2)
        self.assertEqual(cur["absolute_difference_minor"],0)
        grouped=self.decision(a,b,policy(0,**{"left-only":1}),"--grouped")
        self.assertEqual(grouped["policy"]["currencies"][0]["comparable_groups"],2)
        only=self.decision([row("absent",0)],[],policy(0,**{"left-only":1}))
        self.assertIsNone(only["policy"]["currencies"][0]["absolute_difference_minor"])
        self.assertIsNone(only["policy"]["currencies"][0]["within_budget"])
        unknown=self.decision([row("x",1,"GBP")],[row("x",1,"GBP")],policy(0))
        self.assertFalse(unknown["policy"]["passed"])
        self.assertIn("unconfigured-currency",[v["code"] for v in unknown["policy"]["violations"]])

    def test_signed_extremes_deny_without_abs_or_sum_overflow(self):
        for a,b in ((MIN,0),(MAX,MIN),(MIN,MAX)):
            with self.subTest(a=a,b=b):
                result=self.decision([row("edge",a)],[row("edge",b)],policy(MAX,changed=1))
                self.assertFalse(result["policy"]["passed"])
        grouped_min=self.decision([row("edge",MIN)],[row("edge",0)],policy(MAX,changed=1),"--grouped")
        self.assertFalse(grouped_min["policy"]["passed"])
        result=self.decision([row("edge",MAX)],[row("edge",0)],policy(MAX,changed=1))
        self.assertEqual(result["policy"]["currencies"][0]["absolute_difference_minor"],MAX)
        result=self.decision([row("a",MAX),row("b",1)],[row("a",0),row("b",0)],policy(MAX,changed=2),"--grouped")
        self.assertFalse(result["policy"]["passed"])

    def test_independent_randomized_arbitrary_precision_policy_oracle(self):
        rng=random.Random(20261224)
        # Distinct ID/currency groups avoid ambiguous identity while exploring
        # missing, negative and extreme signed amounts, both compare modes.
        for mode in ((), ("--grouped",)):
            for case in range(24):
                a,b=[],[]
                for index in range(12):
                    currency=rng.choice(("USD","EUR","GBP"))
                    key=f"g{index:02d}"
                    left_value=rng.randint(-500,500)
                    right_value=left_value+rng.randint(-30,30)
                    if rng.random()>.15: a.append(row(key,left_value,currency))
                    if rng.random()>.15: b.append(row(key,right_value,currency))
                rng.shuffle(a);rng.shuffle(b)
                limits=policy(rng.randint(0,100),changed=rng.randint(0,12),
                              **{"left-only":rng.randint(0,5),"right-only":rng.randint(0,5)})
                if rng.random()>.5: limits["currency_budgets_minor"]["GBP"]=rng.randint(0,100)
                limits["currency_budgets_minor"]["EUR"]=rng.randint(0,100)
                with self.subTest(mode=mode,case=case):
                    report=self.decision(a,b,limits,*mode)
                    original=report["report"]
                    expected_status={s:sum(r["status"]==s for r in original) for s in STATUSES}
                    self.assertEqual(report["policy"]["status_counts"],expected_status)
                    for currency in report["policy"]["currencies"]:
                        rows=[r for r in original if r["currency"]==currency["currency"]]
                        comparable=[r for r in rows if r["status"] not in ("ambiguous","left-only","right-only")]
                        self.assertEqual(currency["comparable_groups"],len(comparable))
                        self.assertEqual(currency["unmeasured_groups"],len(rows)-len(comparable))
                        if currency["within_budget"] is True:
                            total=sum(abs(r.get("difference_minor",r["left"][0]["amount_minor"]-r["right"][0]["amount_minor"])) for r in comparable)
                            self.assertEqual(currency["absolute_difference_minor"],total)

    def test_empty_and_mapped_policy(self):
        self.setup_case([],[],policy(0))
        empty=self.invoke("--policy",self.rule)
        self.assertEqual(empty.returncode,0,empty.stderr)
        self.assertEqual(json.loads(empty.stdout)["policy"]["currencies"],[])
        self.left.write_bytes((ROOT/"fixtures/mapped-invoices.csv").read_bytes())
        self.right.write_bytes((ROOT/"fixtures/mapped-settlements.json").read_bytes())
        self.rule.write_bytes(encode(policy(100000,changed=100,ambiguous=100,**{"left-only":100,"right-only":100,"group-mismatch":100})))
        result=self.invoke("--schema",ROOT/"fixtures/mapped-schema.json","--grouped","--policy",self.rule)
        self.assertIn(result.returncode,(0,3),result.stderr)
        report=json.loads(result.stdout)
        self.assertEqual(report["policy"]["passed"],expected_decision(report["report"],json.loads(self.rule.read_bytes())))

    def test_malformed_policy_aborts_without_partial_evidence(self):
        good=policy()
        bad=[dict(good,version=True),dict(good,extra=1),dict(good,currency_budgets_minor={"usd":1}),
             dict(good,currency_budgets_minor={"USD":-1}),dict(good,currency_budgets_minor={"USD":2**63}),
             dict(good,currency_budgets_minor={"USD":1.0}),dict(good,status_budgets={"changed":1}),
             encode(good).replace(b'"version":1',b'"version":1,"version":1'),
             encode(good).replace(b'"USD":100',b'"USD":100,"USD":100')]
        for malformed in bad:
            with self.subTest(malformed=malformed):
                self.setup_case([row("a",0)],[row("a",0)],malformed)
                r=self.invoke("--policy",self.rule)
                self.assertEqual(r.returncode,2,r.stderr)
                self.assertEqual(r.stdout.strip(),"")

    def test_allowed_receipt_and_nonregular_policy(self):
        self.setup_case([row("a",10)],[row("a",10)],policy(0))
        allowed=self.invoke("--policy",self.rule,"--receipt")
        self.assertEqual(allowed.returncode,0,allowed.stderr)
        sealed=json.loads(allowed.stdout)
        self.receipt.write_text(allowed.stdout)
        verified=self.invoke("--policy",self.rule,"--verify-receipt",self.receipt)
        self.assertEqual(verified.returncode,0,verified.stderr)
        self.assertTrue(json.loads(verified.stdout)["policy_passed"])
        self.assertEqual(self.invoke("--verify-receipt",self.receipt).returncode,2)
        self.assertEqual(self.invoke("--policy",self.rule,"--verify-receipt",self.receipt,"--expected-sha256","0"*64).returncode,2)
        if hasattr(os,"mkfifo"):
            fifo=self.dir/"blocked"
            os.mkfifo(fifo)
            result=self.invoke("--policy",fifo)
            self.assertEqual(result.returncode,2)
            self.assertIn("regular file",result.stderr)
            self.assertEqual(result.stdout.strip(),"")

    def test_denial_receipt_binds_policy_bytes_and_replays(self):
        self.setup_case([row("a",10)],[row("a",0)],policy(0,changed=1))
        denied=self.invoke("--policy",self.rule,"--receipt")
        self.assertEqual(denied.returncode,3,denied.stderr)
        receipt=json.loads(denied.stdout)
        self.assertEqual(receipt["format"],"siftmark-policy-receipt-v1")
        self.assertEqual(receipt["sources"]["policy"]["sha256"],hashlib.sha256(self.rule.read_bytes()).hexdigest())
        self.assertIn("modules/policy.nu",receipt["implementation"])
        digest=receipt.pop("receipt_sha256")
        self.assertEqual(digest,hashlib.sha256(encode(receipt)).hexdigest())
        self.receipt.write_text(denied.stdout)
        verified=self.invoke("--policy",self.rule,"--verify-receipt",self.receipt,"--expected-sha256",digest)
        self.assertEqual(verified.returncode,3,verified.stderr)
        self.assertFalse(json.loads(verified.stdout)["policy_passed"])
        # A valid-looking rehashed false policy verdict cannot be replayed.
        forged=json.loads(denied.stdout)
        forged["policy"]["passed"]=True
        forged.pop("receipt_sha256")
        forged["receipt_sha256"]=hashlib.sha256(encode(forged)).hexdigest()
        self.receipt.write_bytes(encode(forged)+b"\n")
        altered=self.invoke("--policy",self.rule,"--verify-receipt",self.receipt)
        self.assertEqual(altered.returncode,2,altered.stderr)
        self.assertEqual(altered.stdout.strip(),"")
        self.receipt.write_text(denied.stdout)
        self.rule.write_bytes(self.rule.read_bytes()+b"\n")
        modified=self.invoke("--policy",self.rule,"--verify-receipt",self.receipt)
        self.assertEqual(modified.returncode,2,modified.stderr)
        self.assertEqual(modified.stdout.strip(),"")
