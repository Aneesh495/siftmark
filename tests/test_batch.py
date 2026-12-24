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
