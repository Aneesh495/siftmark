"""Independent audit-view oracles against the source-derived report."""
import json
import os
import random
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NU = os.environ.get("NU", str(ROOT / ".build/nu"))
STATES = ("ambiguous", "changed", "group-balanced", "group-mismatch", "left-only", "matched", "right-only")

def row(key, amount, currency="USD"):
    return {"id": key, "currency": currency, "amount_minor": amount}

class AuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.a, self.b = self.root/"left.json", self.root/"right.json"

    def sources(self, a, b):
        self.a.write_text(json.dumps(a))
        self.b.write_text(json.dumps(b))

    def cli(self, command=None, *flags):
        args = [command] if command else []
        return subprocess.run([NU, "--no-config-file", str(ROOT/"siftmark.nu"),
                               *args, str(self.a), str(self.b), *map(str,flags)],
                              capture_output=True, text=True, timeout=20)

    def check_summary(self, a, b, *flags):
        self.sources(a,b)
        normal = self.cli(None,*flags)
        self.assertEqual(normal.returncode,0,normal.stderr)
        groups=json.loads(normal.stdout)
        result=self.cli("summary",*flags)
        self.assertEqual(result.returncode,0,result.stderr)
        summary=json.loads(result.stdout)
        self.assertEqual(summary["format"],"siftmark-summary-v1")
        self.assertEqual(summary["mode"],"grouped" if "--grouped" in flags else "strict")
        self.assertEqual(summary["source_rows"],{"left":len(a),"right":len(b)})
        self.assertEqual(summary["group_count"],len(groups))
        self.assertEqual(summary["status_counts"],{
            s:sum(x["status"]==s for x in groups) for s in STATES})
        currencies=[]
        for c in sorted({r["currency"] for r in groups}):
            selected=[g for g in groups if g["currency"]==c]
            currencies.append({"currency":c,"groups":len(selected),
                "left_rows":sum(len(g["left"]) for g in selected),
                "right_rows":sum(len(g["right"]) for g in selected),
                "status_counts":{s:sum(g["status"]==s for g in selected) for s in STATES}})
        self.assertEqual(summary["currencies"],currencies)
        return summary

    def test_summary_empty_and_mixed_groups(self):
        self.check_summary([],[])
        a=[row("same",1),row("dup",2),row("dup",3),row("a",2,"EUR"),row("left",0)]
        b=[row("same",1),row("dup",5),row("a",3,"EUR"),row("right",0)]
        for flags in [(),("--grouped",)]:
            self.check_summary(a,b,*flags)

    def test_summary_independent_randomized_conservation(self):
        rng=random.Random(42)
        for _ in range(12):
            rows=lambda: [row(rng.choice(["a","b","a.b","é"]),rng.randint(-10,10),
                             rng.choice(["USD","EUR","JPY"])) for _ in range(rng.randrange(18))]
            a,b=rows(),rows()
            for flags in [(),("--grouped",)]:
                self.check_summary(a,b,*flags)

    def test_summary_rejects_malformed_without_partial_output(self):
        self.sources([row("x",1)],[])
        self.a.write_text('[{"id":"x","id":"y","currency":"USD","amount_minor":1}]')
        r=self.cli("summary")
        self.assertEqual(r.returncode,2,r.stderr)
        self.assertEqual(r.stdout.strip(),"")

    def test_explain_verified_exact_group_and_absence(self):
        self.sources([row("a.b",1),row("a.b",2),row("a.b",7,"EUR")],
                     [row("a.b",3),row("a.b",8,"EUR")])
        for flags in [(),("--grouped",)]:
            sealed=self.cli(None,*flags,"--receipt")
            self.assertEqual(sealed.returncode,0,sealed.stderr)
            receipt=self.root/"receipt.json"
            receipt.write_text(sealed.stdout)
            report=json.loads(sealed.stdout)
            for key,currency in [("a.b","USD"),("a.b","EUR"),("a","USD")]:
                r=self.cli("explain",*flags,"--verify-receipt",receipt,
                           "--id",key,"--currency",currency)
                self.assertEqual(r.returncode,0,r.stderr)
                expected=next((g for g in report["report"] if (g["id"],g["currency"])==(key,currency)),None)
                answer=json.loads(r.stdout)
                self.assertEqual(answer,{"format":"siftmark-explanation-v1",
                    "receipt_sha256":report["receipt_sha256"],"found":expected is not None,
                    "id":key,"currency":currency,"evidence":expected})
            self.b.write_text(json.dumps([row("a.b",999)]))
            denied=self.cli("explain",*flags,"--verify-receipt",receipt,"--id","a.b","--currency","USD")
            self.assertEqual(denied.returncode,2,denied.stderr)
            self.assertEqual(denied.stdout.strip(),"")
            self.sources([row("a.b",1),row("a.b",2),row("a.b",7,"EUR")],
                         [row("a.b",3),row("a.b",8,"EUR")])

    def test_explain_policy_denial_and_digest_mismatch(self):
        self.sources([row("x",1)],[row("x",4)])
        policy=self.root/"policy.json"
        policy.write_text(json.dumps({"version":1,"status_budgets":{
            s:0 for s in ["ambiguous","changed","group-mismatch","left-only","right-only"]},
            "currency_budgets_minor":{"USD":0}}))
        r=self.cli(None,"--policy",policy,"--receipt")
        self.assertEqual(r.returncode,3,r.stderr)
        receipt=self.root/"receipt.json"; receipt.write_text(r.stdout)
        digest=json.loads(r.stdout)["receipt_sha256"]
        args=("explain","--policy",policy,"--verify-receipt",receipt,"--id","x","--currency","USD")
        good=self.cli(*args,"--expected-sha256",digest)
        self.assertEqual(good.returncode,3,good.stderr)
        self.assertEqual(json.loads(good.stdout)["evidence"]["status"],"changed")
        bad=self.cli(*args,"--expected-sha256","0"*64)
        self.assertEqual(bad.returncode,2,bad.stderr)
        self.assertEqual(bad.stdout.strip(),"")

    def test_review_queue_pagination_and_filters(self):
        self.sources([row("a",2),row("b",3),row("b",1),row("f",0,"EUR"),row("matched",2)],
                     [row("a",4),row("b",4),row("only",2),row("matched",2)])
        for flags in [(),("--grouped",)]:
            sealed=self.cli(None,*flags,"--receipt")
            self.assertEqual(sealed.returncode,0,sealed.stderr)
            receipt=self.root/"queue.json"; receipt.write_text(sealed.stdout)
            payload=json.loads(sealed.stdout)
            order={s:i for i,s in enumerate(["ambiguous","group-mismatch","changed","left-only","right-only"])}
            want=sorted([g for g in payload["report"] if g["status"] in order],
                        key=lambda g:(order[g["status"]],g["id"],g["currency"]))
            for filt, subset in [((),want),(("--currency","EUR"),[g for g in want if g["currency"]=="EUR"]),
                                (("--status","changed"),[g for g in want if g["status"]=="changed"])]:
                offset=0; collected=[]
                while True:
                    r=self.cli("review",*flags,*filt,"--verify-receipt",receipt,"--limit","1","--offset",offset)
                    self.assertEqual(r.returncode,0,r.stderr)
                    output=json.loads(r.stdout)
                    self.assertEqual(output["format"],"siftmark-review-v1")
                    self.assertEqual(output["receipt_sha256"],payload["receipt_sha256"])
                    self.assertEqual(output["total"],len(subset))
                    self.assertEqual(output["offset"],offset)
                    collected.extend(output["entries"])
                    if output["next_offset"] is None: break
                    self.assertGreater(output["next_offset"],offset)
                    offset=output["next_offset"]
                self.assertEqual(collected,subset)
            for extra in [("--limit","0"),("--offset","-1"),("--status","matched"),("--currency","usd"),("--offset","9223372036854775807")]:
                bad=self.cli("review",*flags,"--verify-receipt",receipt,*extra)
                self.assertEqual(bad.returncode,2,bad.stderr)
                self.assertEqual(bad.stdout.strip(),"")

    def test_review_empty_and_snapshot_drift(self):
        self.sources([],[])
        sealed=self.cli(None,"--receipt")
        self.assertEqual(sealed.returncode,0,sealed.stderr)
        receipt=self.root/"empty-receipt.json"; receipt.write_text(sealed.stdout)
        args=("review","--verify-receipt",receipt)
        result=self.cli(*args)
        self.assertEqual(result.returncode,0,result.stderr)
        data=json.loads(result.stdout)
        self.assertEqual((data["total"],data["entries"],data["next_offset"]),(0,[],None))
        self.sources([row("new",0)],[])
        drift=self.cli(*args)
        self.assertEqual(drift.returncode,2,drift.stderr)
        self.assertEqual(drift.stdout.strip(),"")

    def test_policy_diff_same_evidence_and_candidate_exit(self):
        self.sources([row("a",100),row("b",100),row("c",5,"EUR")],
                     [row("a",40),row("b",160),row("c",5,"EUR")])
        before,after=self.root/"before-policy.json",self.root/"after-policy.json"
        def rule(limit):
            return {"version":1,"status_budgets":{
                s:(2 if s=="changed" else 0) for s in ["ambiguous","changed","group-mismatch","left-only","right-only"]},
                "currency_budgets_minor":{"USD":limit,"EUR":0}}
        for x,y,code,label in [(100,120,0,"newly-allowed"),(120,100,3,"newly-denied"),
                               (100,100,3,"still-denied"),(120,120,0,"still-allowed")]:
            before.write_text(json.dumps(rule(x))); after.write_text(json.dumps(rule(y)))
            prior=self.cli(None,"--policy",before,"--receipt")
            candidate=self.cli(None,"--policy",after,"--receipt")
            a,b=json.loads(prior.stdout),json.loads(candidate.stdout)
            result=self.cli("policy-diff","--baseline-policy",before,"--candidate-policy",after)
            self.assertEqual(result.returncode,code,result.stderr)
            comparison=json.loads(result.stdout)
            self.assertEqual(comparison["format"],"siftmark-policy-diff-v1")
            self.assertEqual(comparison["transition"],label)
            self.assertEqual(comparison["group_count"],3)
            self.assertEqual(comparison["baseline"],{"receipt_sha256":a["receipt_sha256"],"decision":a["policy"]})
            self.assertEqual(comparison["candidate"],{"receipt_sha256":b["receipt_sha256"],"decision":b["policy"]})
            self.assertEqual(comparison["sources"],{k:a["sources"][k] for k in ("left","right","schema")})
        after.write_text('{"bad":true}')
        rejected=self.cli("policy-diff","--baseline-policy",before,"--candidate-policy",after)
        self.assertEqual(rejected.returncode,2,rejected.stderr)
        self.assertEqual(rejected.stdout.strip(),"")

    def test_policy_diff_grouped_and_unconfigured_currency(self):
        from test_policy import expected_decision
        self.sources([row("split",2),row("split",3),row("missing",1,"JPY")],
                     [row("split",4)])
        before,after=self.root/"before.json",self.root/"after.json"
        states=["ambiguous","changed","group-mismatch","left-only","right-only"]
        rules=[{"version":1,"status_budgets":dict.fromkeys(states,1),
                "currency_budgets_minor":{"USD":0}},
               {"version":1,"status_budgets":dict.fromkeys(states,1),
                "currency_budgets_minor":{"USD":1,"JPY":0}}]
        before.write_text(json.dumps(rules[0])); after.write_text(json.dumps(rules[1]))
        r=self.cli("policy-diff","--grouped","--baseline-policy",before,"--candidate-policy",after)
        self.assertEqual(r.returncode,0,r.stderr)
        report=json.loads(self.cli(None,"--grouped").stdout)
        data=json.loads(r.stdout)
        for key,rule in zip(["baseline","candidate"],rules):
            self.assertEqual(data[key]["decision"]["passed"],expected_decision(report,rule))
        self.assertEqual(data["transition"],"newly-allowed")
