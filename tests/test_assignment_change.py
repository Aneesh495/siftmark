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

    def test_change_receipt_binds_analysis_and_both_replayed_captures(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            schema = root / "schema.json"
            schema.write_text(json.dumps(SCHEMA))
            cli = [NU, "--no-config-file", str(ROOT/"siftmark.nu")]
            flags = ["--schema", str(schema), "--max-gap", "2"]
            before = ([row("a", amount=0), row("b", amount=3)],
                      [row("x", amount=0), row("y", amount=3)])
            after = ([*before[0], row("bridge", amount=1)], before[1])
            captures, digests = [], []
            for i, pair in enumerate((before, after)):
                left, right, receipt = (root/f"{i}-{name}.json" for name in ("left", "right", "receipt"))
                for file, rows in zip((left, right), pair):
                    file.write_text(json.dumps(rows))
                result = subprocess.run([*cli, "assignment", str(left), str(right), *flags, "--receipt"],
                                        capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                receipt.write_text(result.stdout)
                captures.extend(map(str, (left, right, receipt)))
                digests.append(json.loads(result.stdout)["receipt_sha256"])
            args = [*cli, "assignment-change", *captures, *flags, "--left-key", "stable",
                    "--right-key", "stable", "--previous-sha256", digests[0], "--current-sha256", digests[1]]

            def run(*extra):
                return subprocess.run([*args, *map(str, extra)], capture_output=True, text=True, timeout=30)

            plain = run()
            first = run("--receipt")
            second = run("--receipt")
            self.assertEqual(plain.returncode, 0, plain.stderr)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(second.stdout, first.stdout)
            data = json.loads(first.stdout)
            self.assertEqual(data["format"], "siftmark-assignment-change-receipt-v1")
            self.assertEqual(data["evidence"], json.loads(plain.stdout)["evidence"])
            self.assertEqual([data["previous"]["receipt_sha256"], data["current"]["receipt_sha256"]], digests)
            self.assertEqual(data["implementation"]["modules/change.nu"],
                             hashlib.sha256((ROOT/"modules/change.nu").read_bytes()).hexdigest())
            for label, files in (("previous_sources", captures[:2]), ("current_sources", captures[3:5])):
                for side, file in zip(("left", "right"), files):
                    raw = Path(file).read_bytes()
                    self.assertEqual(data[label][side], {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)})
            encoded, suffix = first.stdout.strip().rsplit(',"receipt_sha256":', 1)
            digest = hashlib.sha256((encoded+"}").encode()).hexdigest()
            self.assertEqual(digest, data["receipt_sha256"])
            path = root/"change.json"
            path.write_text(first.stdout)
            verified = run("--verify-receipt", path, "--expected-sha256", digest)
            self.assertEqual(verified.returncode, 0, verified.stderr)
            self.assertEqual(json.loads(verified.stdout), {"verified": True, "operation": "assignment-change",
                                                           "receipt_sha256": digest})
            for invalid in (("--verify-receipt", path, "--expected-sha256", "0"*64),
                            ("--receipt", "--verify-receipt", path),
                            ("--expected-sha256", digest)):
                failure = run(*invalid)
                self.assertEqual(failure.returncode, 2, failure.stderr)
                self.assertEqual(failure.stdout.strip(), "")
            # Difference in a reported objective/closure must not verify, even
            # with an independently supplied expected digest.
            data["evidence"]["affected_keys"] = []
            path.write_text(json.dumps(data, separators=(",", ":")))
            failure = run("--verify-receipt", path, "--expected-sha256", digest)
            self.assertEqual(failure.returncode, 2, failure.stderr)
            self.assertEqual(failure.stdout.strip(), "")

    def test_native_change_corpus_matches_independent_union_graph(self):
        rng = random.Random(185001)
        cases = []
        for _ in range(200):
            old = tuple([row(str(i), rng.choice("ab"), rng.randrange(7), rng.choice(["USD","EUR"]))
                         for i in range(4)] for side in range(2))
            new = tuple([dict(r) for r in rows] for rows in old)
            for rows in new:
                rng.shuffle(rows)
                if rng.choice([False, True]):
                    rows.pop()
                    rows.append(row("new", rng.choice("ab"), rng.randrange(7)))
                rows[0]["amount_minor"] += rng.choice([-1, 0, 1])
            cases.append(dict(before=old, after=new, gap=rng.randrange(3)))
        n = 1000
        old = ([row(f"l{i}", f"pair{i}", i) for i in range(n)],
               [row(f"r{i}", f"pair{i}", i) for i in range(n)])
        changed = [dict(x) for x in old[0]]
        changed[17]["memo"] = "changed source evidence"
        changed[999]["amount_minor"] += 1
        cases.append(dict(before=old, after=(changed, old[1]), gap=0))
        expected = [independent(case["before"], case["after"], case["gap"]) for case in cases]
        self.assertEqual(len(expected[-1]), 4)
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp)/"corpus.json"
            corpus.write_text(json.dumps(cases))
            output = subprocess.run([NU, "--no-config-file", str(ROOT/"tests/native-assignment-change.nu"),
                                     str(corpus)], capture_output=True,text=True,timeout=90)
        self.assertEqual(output.returncode, 0, output.stderr)
        actual = [{tuple(json.loads(k)) for k in keys} for keys in json.loads(output.stdout)]
        self.assertEqual(actual, expected)
        print("Native change closure: 200 generated controls and 1,000 sparse components")


class ComponentMembershipTraversalTests(unittest.TestCase):
    def test_native_component_expansion_matches_literal_union(self):
        rng = random.Random(1135)
        corpus = []
        for _ in range(96):
            groups = [{"members": sorted(set(rng.randrange(12) for _ in range(rng.randrange(1, 8))))}
                      for _ in range(rng.randrange(8))]
            corpus.append({"seeds": sorted(set(rng.randrange(14) for _ in range(3))), "components": groups})
        # Three overlapping 40-member sets, one isolated group and a duplicate
        # member are actual membership records, not financial transactions.
        corpus.append({"seeds": [0], "components": [
            {"members": list(range(40))}, {"members": list(range(39, 79))},
            {"members": list(range(78, 118))}, {"members": [200, 201]}]})
        # Use strings like the real stable keys (including an escaped delimiter).
        for case in corpus:
            case["seeds"] = [f"k.{v}" for v in case["seeds"]]
            for part in case["components"]:
                part["members"] = [f"k.{v}" for v in part["members"]]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "corpus.json"
            path.write_text(json.dumps(corpus))
            run = subprocess.run([NU, "--no-config-file", str(ROOT/"tests/native-closure-work.nu"), str(path)],
                                 text=True, capture_output=True, timeout=35)
        self.assertEqual(run.returncode, 0, run.stderr)
        actual = json.loads(run.stdout)
        self.assertEqual(len(actual), len(corpus))
        for case, got in zip(corpus, actual):
            keys = set(case["seeds"])
            while True:
                expanded = keys | {member for part in case["components"] if keys.intersection(part["members"])
                                   for member in part["members"]}
                if expanded == keys:
                    break
                keys = expanded
            reached = [p["members"] for p in case["components"] if keys.intersection(p["members"])]
            self.assertEqual(got["keys"], sorted(keys))
            self.assertEqual(got["component_expansions"], len(reached))
            self.assertEqual(got["member_visits"], sum(map(len, reached)))
        self.assertEqual(actual[-1]["component_expansions"], 3)
        self.assertEqual(len(actual[-1]["keys"]), 118)
        self.assertEqual(actual[-1]["member_visits"], 120)
