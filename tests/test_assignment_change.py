"""Independent union-graph oracle for stable source-capture changes."""
import json
from pathlib import Path
import random
import subprocess
import tempfile
import unittest
from test_candidates import NU, ROOT


SCHEMA = {"version": 1, **{s: {"format": "json", "id": "id", "currency": "currency",
                                "amount_minor": "amount_minor", "extra": ["stable", "memo"]}
                            for s in ("left", "right")}}


def row(stable, identifier="p", amount=0, currency="USD", memo=""):
    return dict(stable=stable, id=identifier, amount_minor=amount, currency=currency, memo=memo)


def key(side, r):
    return (side, r["currency"], r["stable"])


def independent(before, after, gap):
    def snapshot(inputs):
        vertices = {key(s, r): r for s, rows in zip(("left", "right"), inputs) for r in rows}
        edges = {(key("left", a), key("right", b)): abs(a["amount_minor"]-b["amount_minor"])
                 for a in inputs[0] for b in inputs[1]
                 if a["currency"] == b["currency"] and a["id"] == b["id"]
                 and abs(a["amount_minor"]-b["amount_minor"]) <= gap}
        return vertices, edges
    av, ae = snapshot(before)
    bv, be = snapshot(after)
    affected = {k for k in av.keys() | bv.keys() if av.get(k) != bv.get(k)}
    for e in ae.keys() | be.keys():
        if ae.get(e) != be.get(e):
            affected.update(e)
    union = ae.keys() | be.keys()
    while True:
        expanded = affected | {v for e in union if affected.intersection(e) for v in e}
        if expanded == affected:
            return affected
        affected = expanded


class AssignmentChangeTests(unittest.TestCase):
    def scenario(self, before, after, gap=1, tamper=False, keys=("stable", "stable")):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            schema = root / "schema.json"
            schema.write_text(json.dumps(SCHEMA))
            args = ["--schema", str(schema), "--max-gap", str(gap)]
            cli = [NU, "--no-config-file", str(ROOT/"siftmark.nu")]
            captures = []
            for i, inputs in enumerate((before, after)):
                a, b, receipt = (root/f"{i}-{name}.json" for name in ("a", "b", "receipt"))
                for p, rows in zip((a,b),inputs):
                    p.write_text(json.dumps(rows))
                r = subprocess.run([*cli,"assignment",str(a),str(b),*args,"--receipt"],
                                   capture_output=True,text=True,timeout=30)
                self.assertEqual(r.returncode,0,r.stderr)
                receipt.write_text(r.stdout)
                captures += [str(a),str(b),str(receipt)]
            if tamper:
                p=Path(captures[-1])
                value=json.loads(p.read_text())
                value["result"]["objective"]["cardinality"]+=1
                p.write_text(json.dumps(value))
            return subprocess.run([*cli,"assignment-change",*captures,*args,
                                   "--left-key",keys[0],"--right-key",keys[1]],
                                  capture_output=True,text=True,timeout=30)

    def check(self, before, after, gap=1):
        r=self.scenario(before,after,gap)
        self.assertEqual(r.returncode,0,r.stderr)
        result=json.loads(r.stdout)
        self.assertEqual(result["format"],"siftmark-assignment-change-v1")
        e=result["evidence"]
        actual={tuple(json.loads(k)) for k in e["affected_keys"]}
        self.assertEqual(actual,independent(before,after,gap))
        return e

    def test_reordering_does_not_invent_changes_and_keys_are_qualified(self):
        a=[row("same","m",0),row("same","m",0,"EUR"),row("a.b/\"","n",0)]
        b=[row("same","m",0),row("same","m",0,"EUR"),row("q","n",0)]
        e=self.check((a,b),(a[::-1],b[::-1]))
        self.assertEqual(e["row_changes"],[])
        self.assertEqual(e["edge_changes"],[])
        self.assertEqual(e["affected_keys"],[])
        self.assertEqual(e["before_untouched_component_count"],3)

    def test_new_bridge_and_old_bridge_closure_and_modified_source(self):
        a=[row("a",amount=0),row("b",amount=3),row("untouched","other")]
        b=[row("x",amount=0),row("y",amount=3),row("fixed","other")]
        new=[*a,row("bridge",amount=1)]
        # gap 2: new bridge connects both old components.
        e=self.check((a,b),(new,b),gap=2)
        self.assertEqual(len(e["affected_keys"]),5)
        self.assertEqual(len(e["before_affected_components"]),2)
        self.assertEqual(len(e["after_affected_components"]),1)
        self.assertEqual(e["after_untouched_component_count"],1)
        self.check((new,b),(a,b),gap=2)
        changed=[dict(a[0],memo="corrected"),*a[1:]]
        e=self.check((a,b),(changed,b),gap=2)
        self.assertEqual(len(e["affected_keys"]),2)
        self.assertEqual(e["edge_changes"],[])

    def test_missing_duplicate_identity_and_tampered_receipt_fail(self):
        before=([row("a")],[row("x")])
        for after, flags in [
            (([row("a"),row("a")],[row("x")]),{}),
            (([row("")],[row("x")]),{}),
            (([row(None)],[row("x")]),{}),
            (before,{"keys":("id","stable")}),
            (before,{"tamper":True}),
        ]:
            r=self.scenario(before,after,**flags)
            self.assertEqual(r.returncode,2,r.stderr)
            self.assertEqual(r.stdout.strip(),"")

    def test_random_small_change_closure_matches_independent_union_graph(self):
        rng=random.Random(175001)
        for _ in range(16):
            old=tuple([row(str(i),rng.choice("ab"),rng.randrange(7),rng.choice(["USD","EUR"]))
                       for i in range(5)] for s in range(2))
            new=tuple([dict(r) for r in rows] for rows in old)
            for rows in new:
                rng.shuffle(rows)
                rows.pop()
                rows.append(row("new",rng.choice("ab"),rng.randrange(7)))
                rows[0]["amount_minor"]+=1
            self.check(old,new,gap=rng.randrange(3))
