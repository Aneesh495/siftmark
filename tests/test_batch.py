"""Native ordered batch receipts and all-or-nothing replay boundaries."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
NU=os.environ.get("NU",str(ROOT/".build/nu"))

def row(key,amount,currency="USD"):
    return {"id":key,"currency":currency,"amount_minor":amount}

def job(id,left,right,*,schema=None,grouped=False,policy=None):
    return {"id":id,"left":left,"right":right,"schema":schema,"grouped":grouped,"policy":policy}

class BatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir=Path(self.tmp.name)
        self.manifest=self.dir/"manifest.json"
        self.sealed=self.dir/"batch.json"
        self.write("a.json",[row("x",10)])
        self.write("b.json",[row("x",10)])
        self.write("c.json",[row("x",20)])
        self.write("policy.json",{"version":1,"status_budgets":
            dict.fromkeys(["ambiguous","changed","group-mismatch","left-only","right-only"],0),
            "currency_budgets_minor":{"USD":0}})
    def write(self,name,value):
        p=self.dir/name;p.write_text(json.dumps(value));return p
    def plan(self,jobs):
        self.write("manifest.json",{"version":1,"jobs":jobs})
    def cli(self,*args):
        return subprocess.run([NU,"--no-config-file",str(ROOT/"siftmark.nu"),*map(str,args)],
                              cwd="/tmp",capture_output=True,text=True,timeout=20)
    def reject(self,*args):
        result=self.cli("batch",self.manifest,*args)
        self.assertEqual(result.returncode,2,result.stderr)
        self.assertEqual(result.stdout.strip(),"")
    def test_ordered_batch_matches_independent_receipt_and_denial(self):
        self.plan([job("z","a.json","b.json"),job("a","a.json","c.json",policy="policy.json")])
        result=self.cli("batch",self.manifest)
        self.assertEqual(result.returncode,3,result.stderr)
        value=json.loads(result.stdout)
        self.assertEqual(value["format"],"siftmark-batch-v1")
        self.assertEqual([r["id"] for r in value["jobs"]],["z","a"])
        self.assertFalse(value["passed"])
        self.assertEqual(value["denied_ids"],["a"])
        for entry, right, flags in zip(value["jobs"],["b.json","c.json"],[(),("--policy",self.dir/"policy.json")]):
            independent=self.cli(self.dir/"a.json",self.dir/right,*flags,"--receipt")
            self.assertIn(independent.returncode,(0,3),independent.stderr)
            self.assertEqual(entry["receipt"],json.loads(independent.stdout))
        self.sealed.write_text(result.stdout)
        replay=self.cli("batch",self.manifest,"--verify-batch",self.sealed,
                        "--expected-sha256",value["batch_sha256"])
        self.assertEqual(replay.returncode,3,replay.stderr)
        self.assertEqual(json.loads(replay.stdout),{"verified":True,"batch_sha256":value["batch_sha256"],
                               "job_count":2,"passed":False,"denied_ids":["a"]})
        self.reject("--verify-batch",self.sealed,"--expected-sha256","0"*64)
        self.write("c.json",[row("x",30)])
        self.reject("--verify-batch",self.sealed)
    def test_invalid_second_job_produces_no_partial_output(self):
        self.plan([job("first","a.json","b.json"),job("bad","a.json","missing.json")])
        self.reject()
        self.plan([job("same","a.json","b.json"),job("same","a.json","c.json")])
        self.reject()
        self.plan([job("bad","../x","b.json")])
        self.reject()
        self.plan([job("absolute",str(self.dir/"a.json"),"b.json")])
        self.reject()
        self.manifest.write_text('{"version":1,"version":1,"jobs":[]}')
        self.reject()
    def test_empty_is_explicit_and_invalid_manifest_bounds(self):
        self.plan([])
        result=self.cli("batch",self.manifest)
        self.assertEqual(result.returncode,0,result.stderr)
        data=json.loads(result.stdout)
        self.assertTrue(data["passed"])
        self.assertEqual(data["jobs"],[])
        self.plan([job(str(i),"a.json","b.json") for i in range(65)])
        self.reject()
    def test_relative_symlink_escape_is_rejected(self):
        with tempfile.TemporaryDirectory() as other:
            outside=Path(other)/"secret.json";outside.write_text("[]")
            (self.dir/"link.json").symlink_to(outside)
            self.plan([job("bad","link.json","b.json")])
            self.reject()

    def test_mapped_and_grouped_batch_matches_independent_native_receipts(self):
        fixtures=ROOT/"fixtures"
        for name in ("mapped-invoices.csv","mapped-settlements.json","mapped-schema.json",
                     "split-invoices.json","split-settlements.json"):
            (self.dir/name).write_bytes((fixtures/name).read_bytes())
        self.plan([job("mapped","mapped-invoices.csv","mapped-settlements.json",schema="mapped-schema.json"),
                   job("grouped","split-invoices.json","split-settlements.json",grouped=True)])
        result=self.cli("batch",self.manifest)
        self.assertEqual(result.returncode,0,result.stderr)
        value=json.loads(result.stdout)
        for entry, left, right, flags in [
            (value["jobs"][0],"mapped-invoices.csv","mapped-settlements.json",("--schema",self.dir/"mapped-schema.json")),
            (value["jobs"][1],"split-invoices.json","split-settlements.json",("--grouped",))]:
            independent=self.cli(self.dir/left,self.dir/right,*flags,"--receipt")
            self.assertEqual(independent.returncode,0,independent.stderr)
            self.assertEqual(entry["receipt"],json.loads(independent.stdout))
        self.sealed.write_text(result.stdout)
        self.manifest.write_text(self.manifest.read_text()+"\n")
        self.reject("--verify-batch",self.sealed)

    def test_manifest_rejects_duplicate_job_fields_and_bad_flags(self):
        item=job("x","a.json","b.json")
        for malformed in (dict(item,grouped="false"),dict(item,left=None),dict(item,id=" "),dict(item,schema=3)):
            self.plan([malformed])
            self.reject()
        self.plan([item])
        raw=self.manifest.read_text().replace('"id": "x"','"id": "x", "id": "duplicate"')
        self.manifest.write_text(raw)
        self.reject()
        self.reject("--expected-sha256","0"*64)

    def test_portfolio_review_pages_are_verified_and_job_qualified(self):
        self.write("a.json",[row("x",10),row("amb",1),row("amb",2),row("gone",7,"EUR")])
        self.write("b.json",[row("x",20),row("new",2,"GBP")])
        self.plan([job("z","a.json","b.json"),job("a","a.json","b.json",policy="policy.json")])
        sealed=self.cli("batch",self.manifest)
        self.assertEqual(sealed.returncode,3,sealed.stderr)
        self.sealed.write_text(sealed.stdout)
        batch=json.loads(sealed.stdout)
        expected=[]
        for status in ["ambiguous","group-mismatch","changed","left-only","right-only"]:
            for item in batch["jobs"]:
                for group in sorted(item["receipt"]["report"],key=lambda g:(g["id"],g["currency"])):
                    if group["status"]==status:
                        expected.append((item["id"],item["receipt"]["receipt_sha256"],group))
        found=[]
        offset=0
        while offset is not None:
            replay=self.cli("batch-review",self.manifest,"--verify-batch",self.sealed,
                            "--expected-sha256",batch["batch_sha256"],"--limit",2,"--offset",offset)
            self.assertEqual(replay.returncode,3,replay.stderr)
            page=json.loads(replay.stdout)
            self.assertEqual(page["batch_sha256"],batch["batch_sha256"])
            self.assertEqual(page["total"],len(expected))
            self.assertEqual(page["denied_ids"],["a"])
            found.extend((e["job_id"],e["receipt_sha256"],e["evidence"]) for e in page["entries"])
            offset=page["next_offset"]
        self.assertEqual(found,expected)
        filtered=self.cli("batch-review",self.manifest,"--verify-batch",self.sealed,
                          "--job-id","z","--currency","USD","--status","changed")
        self.assertEqual(filtered.returncode,3,filtered.stderr) # Full batch denial stays visible.
        self.assertEqual([(x["job_id"],x["evidence"]["id"]) for x in json.loads(filtered.stdout)["entries"]],[("z","x")])

    def test_batch_review_rejects_bad_receipts_filters_and_source_drift(self):
        self.plan([job("a","a.json","c.json")])
        result=self.cli("batch",self.manifest);self.assertEqual(result.returncode,0,result.stderr)
        self.sealed.write_text(result.stdout)
        for args in (("--job-id","missing"),("--currency","usd"),("--status","matched"),
                     ("--offset",100),("--limit",0),("--expected-sha256","0"*64)):
            with self.subTest(args=args):
                wrong=self.cli("batch-review",self.manifest,"--verify-batch",self.sealed,*args)
                self.assertEqual(wrong.returncode,2,wrong.stderr);self.assertEqual(wrong.stdout.strip(),"")
        self.write("c.json",[row("x",31)])
        drift=self.cli("batch-review",self.manifest,"--verify-batch",self.sealed)
        self.assertEqual(drift.returncode,2,drift.stderr);self.assertEqual(drift.stdout.strip(),"")

    def test_empty_batch_review_is_empty_and_verified(self):
        self.plan([])
        batch=self.cli("batch",self.manifest);self.assertEqual(batch.returncode,0,batch.stderr)
        self.sealed.write_text(batch.stdout)
        review=self.cli("batch-review",self.manifest,"--verify-batch",self.sealed)
        self.assertEqual(review.returncode,0,review.stderr)
        data=json.loads(review.stdout)
        self.assertEqual(data["total"],0);self.assertEqual(data["entries"],[])
        self.assertIsNone(data["next_offset"])

    def test_two_character_nested_directory_is_valid(self):
        # Two-character names are ordinary subdirectories, not a parent escape.
        directory=self.dir/"ab"
        directory.mkdir()
        (directory/"left.json").write_text(json.dumps([row("x",10)]))
        self.plan([job("nested","ab/left.json","b.json")])
        result=self.cli("batch",self.manifest)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)["jobs"][0]["receipt"]["report"][0]["status"],"matched")

    def test_batch_summary_counts_job_qualified_groups_without_row_contents(self):
        self.write("a.json",[row("private-key",10),row("dup",1),row("dup",2)])
        self.write("b.json",[row("private-key",10)])
        self.write("c.json",[row("private-key",20)])
        self.plan([job("matched","a.json","b.json"),job("denied","a.json","c.json",policy="policy.json")])
        sealed=self.cli("batch",self.manifest)
        self.assertEqual(sealed.returncode,3,sealed.stderr)
        self.sealed.write_text(sealed.stdout)
        batch=json.loads(sealed.stdout)
        result=self.cli("batch-summary",self.manifest,"--verify-batch",self.sealed,
                        "--expected-sha256",batch["batch_sha256"])
        self.assertEqual(result.returncode,3,result.stderr)
        summary=json.loads(result.stdout)
        self.assertEqual(summary["batch_sha256"],batch["batch_sha256"])
        self.assertEqual(summary["job_count"],2)
        self.assertEqual(summary["group_count"],4) # same exact keys in different jobs stay separate
        self.assertEqual(summary["source_rows"],{"left":6,"right":2})
        self.assertEqual(summary["status_counts"]["ambiguous"],2)
        self.assertEqual(summary["status_counts"]["matched"],1)
        self.assertEqual(summary["status_counts"]["changed"],1)
        self.assertEqual(summary["denied_ids"],["denied"])
        self.assertEqual([j["policy_passed"] for j in summary["jobs"]],[None,False])
        self.assertEqual([j["group_count"] for j in summary["jobs"]],[2,2])
        self.assertNotIn("private-key",result.stdout)
        self.assertNotIn("amount_minor",result.stdout)
        self.write("c.json",[row("private-key",21)])
        invalid=self.cli("batch-summary",self.manifest,"--verify-batch",self.sealed)
        self.assertEqual(invalid.returncode,2,invalid.stderr)
        self.assertEqual(invalid.stdout.strip(),"")

    def test_batch_summary_empty_counts_and_independent_digest(self):
        self.plan([])
        sealed=self.cli("batch",self.manifest)
        self.assertEqual(sealed.returncode,0,sealed.stderr)
        self.sealed.write_text(sealed.stdout)
        result=self.cli("batch-summary",self.manifest,"--verify-batch",self.sealed)
        self.assertEqual(result.returncode,0,result.stderr)
        summary=json.loads(result.stdout)
        self.assertEqual(summary["jobs"],[])
        self.assertEqual(summary["currencies"],[])
        self.assertEqual(summary["group_count"],0)
        self.assertEqual(summary["source_rows"],{"left":0,"right":0})
        self.assertTrue(all(v==0 for v in summary["status_counts"].values()))
        self.assertTrue(summary["passed"])
        invalid=self.cli("batch-summary",self.manifest,"--verify-batch",self.sealed,
                         "--expected-sha256","0"*64)
        self.assertEqual(invalid.returncode,2,invalid.stderr)
        self.assertEqual(invalid.stdout.strip(),"")

    def test_batch_explain_exact_job_group_and_denial(self):
        self.plan([job("free","a.json","b.json"),
                   job("review","a.json","c.json",policy="policy.json")])
        batch=self.cli("batch",self.manifest)
        self.assertEqual(batch.returncode,3,batch.stderr)
        self.sealed.write_text(batch.stdout)
        data=json.loads(batch.stdout)
        for jid, status in (("free","matched"),("review","changed")):
            with self.subTest(jid=jid):
                out=self.cli("batch-explain",self.manifest,"--verify-batch",self.sealed,
                    "--expected-sha256",data["batch_sha256"],"--job-id",jid,"--id","x","--currency","USD")
                self.assertEqual(out.returncode,3,out.stderr)
                record=json.loads(out.stdout)
                self.assertEqual(record["job_id"],jid)
                self.assertEqual(record["batch_sha256"],data["batch_sha256"])
                self.assertEqual(record["job_receipt_sha256"],next(j["receipt"]["receipt_sha256"] for j in data["jobs"] if j["id"]==jid))
                self.assertEqual(record["evidence"]["status"],status)
                self.assertTrue(record["found"])
        absent=self.cli("batch-explain",self.manifest,"--verify-batch",self.sealed,
                        "--job-id","free","--id","not-here","--currency","USD")
        self.assertEqual(absent.returncode,3,absent.stderr)
        self.assertFalse(json.loads(absent.stdout)["found"])
        self.assertIsNone(json.loads(absent.stdout)["evidence"])

    def test_batch_explain_rejects_unknown_job_and_incomplete_replay(self):
        self.plan([job("a","a.json","c.json")])
        batch=self.cli("batch",self.manifest)
        self.assertEqual(batch.returncode,0,batch.stderr)
        self.sealed.write_text(batch.stdout)
        for jid,key,currency in (("missing","x","USD"),("a"," ","USD"),("a","x","usd")):
            result=self.cli("batch-explain",self.manifest,"--verify-batch",self.sealed,
                        "--job-id",jid,"--id",key,"--currency",currency)
            self.assertEqual(result.returncode,2,result.stderr)
            self.assertEqual(result.stdout.strip(),"")
        self.write("c.json",[row("x",31)])
        result=self.cli("batch-explain",self.manifest,"--verify-batch",self.sealed,
                         "--job-id","a","--id","x","--currency","USD")
        self.assertEqual(result.returncode,2,result.stderr)
        self.assertEqual(result.stdout.strip(),"")

    def test_batch_compare_replays_both_and_keeps_job_changes_distinct(self):
        self.plan([job("common","a.json","b.json"), job("retired","a.json","b.json")])
        earlier=self.cli("batch",self.manifest)
        self.assertEqual(earlier.returncode,0,earlier.stderr)
        self.sealed.write_text(earlier.stdout)
        current_manifest=self.dir/"current.json"
        current_manifest.write_text(json.dumps({"version":1,"jobs":[
            job("new","a.json","b.json",policy="policy.json"),
            job("common","a.json","c.json")]}))
        later=self.cli("batch",current_manifest)
        self.assertEqual(later.returncode,0,later.stderr)
        current_receipt=self.dir/"current-receipt.json"
        current_receipt.write_text(later.stdout)
        args=("batch-compare",self.manifest,self.sealed,current_manifest,current_receipt)
        result=self.cli(*args)
        self.assertEqual(result.returncode,0,result.stderr)
        value=json.loads(result.stdout)
        self.assertEqual(value["previous_batch_sha256"],json.loads(earlier.stdout)["batch_sha256"])
        self.assertEqual(value["current_batch_sha256"],json.loads(later.stdout)["batch_sha256"])
        by_id={j["job_id"]:j for j in value["jobs"]}
        self.assertEqual(list(by_id),["common","new","retired"])
        self.assertEqual(by_id["new"]["change"],"added")
        self.assertEqual(by_id["retired"]["change"],"removed")
        self.assertEqual(by_id["common"]["change"],"changed")
        changes=by_id["common"]["comparison"]["changes"]
        self.assertEqual(len(changes),1)
        self.assertEqual(changes[0]["id"],"x")
        self.assertEqual(changes[0]["current"]["status"],"changed")
        self.write("c.json",[row("x",25)])
        invalid=self.cli(*args)
        self.assertEqual(invalid.returncode,2,invalid.stderr)
        self.assertEqual(invalid.stdout.strip(),"")

    def test_batch_compare_preserves_denials_and_rejects_incompatible_job_definition(self):
        self.plan([job("a","a.json","c.json",policy="policy.json")])
        earlier=self.cli("batch",self.manifest)
        self.assertEqual(earlier.returncode,3,earlier.stderr)
        self.sealed.write_text(earlier.stdout)
        # Self comparison of denied evidence is complete and remains denied.
        result=self.cli("batch-compare",self.manifest,self.sealed,self.manifest,self.sealed)
        self.assertEqual(result.returncode,3,result.stderr)
        records=json.loads(result.stdout)["jobs"]
        self.assertEqual(records[0]["change"],"unchanged")
        self.assertEqual(records[0]["comparison"]["changes"],[])
        current=self.dir/"other.json"
        current.write_text(json.dumps({"version":1,"jobs":[job("a","a.json","c.json")]}))
        later=self.cli("batch",current)
        self.assertEqual(later.returncode,0,later.stderr)
        second=self.dir/"other-receipt.json";second.write_text(later.stdout)
        mismatch=self.cli("batch-compare",self.manifest,self.sealed,current,second)
        self.assertEqual(mismatch.returncode,2,mismatch.stderr)
        self.assertEqual(mismatch.stdout.strip(),"")

    def test_batch_compare_handles_empty_batch_and_independent_digest(self):
        self.plan([])
        batch=self.cli("batch",self.manifest)
        self.assertEqual(batch.returncode,0,batch.stderr)
        self.sealed.write_text(batch.stdout)
        args=("batch-compare",self.manifest,self.sealed,self.manifest,self.sealed)
        good=self.cli(*args)
        self.assertEqual(good.returncode,0,good.stderr)
        self.assertEqual(json.loads(good.stdout)["jobs"],[])
        bad=self.cli(*args,"--current-sha256","0"*64)
        self.assertEqual(bad.returncode,2,bad.stderr)
        self.assertEqual(bad.stdout.strip(),"")

    def test_batch_summary_preserves_currency_dimensions_across_jobs(self):
        self.write("a.json",[row("same",10,"USD"),row("same",100,"EUR"),row("dup",1,"USD"),row("dup",2,"USD")])
        self.write("b.json",[row("same",10,"USD"),row("same",101,"EUR")])
        self.write("c.json",[row("same",20,"USD"),row("same",100,"EUR"),row("extra",55,"JPY")])
        self.plan([job("first","a.json","b.json"),job("second","a.json","c.json")])
        sealed=self.cli("batch",self.manifest)
        self.assertEqual(sealed.returncode,0,sealed.stderr)
        self.sealed.write_text(sealed.stdout)
        summary=self.cli("batch-summary",self.manifest,"--verify-batch",self.sealed)
        self.assertEqual(summary.returncode,0,summary.stderr)
        data=json.loads(summary.stdout)
        by={entry["currency"]:entry for entry in data["currencies"]}
        self.assertEqual(list(by),["EUR","JPY","USD"])
        self.assertEqual(by["EUR"]["groups"],2)
        self.assertEqual(by["EUR"]["status_counts"]["changed"],1)
        self.assertEqual(by["EUR"]["status_counts"]["matched"],1)
        self.assertEqual(by["USD"]["status_counts"]["ambiguous"],2)
        self.assertEqual(by["JPY"]["status_counts"]["right-only"],1)
        self.assertEqual(sum(v["groups"] for v in by.values()),data["group_count"])
        self.assertEqual(sum(v["left_rows"] for v in by.values()),data["source_rows"]["left"])
        self.assertEqual(sum(v["right_rows"] for v in by.values()),data["source_rows"]["right"])
        self.assertNotIn("amount_minor",summary.stdout)
