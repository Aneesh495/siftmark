"""Build the static walkthrough from fixed, reviewed synthetic fixture bytes."""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PINNED = {
    "invoices.json": "ebd2ea14c0505134bcc49105a5b3cea49ff4963cac49df58747521678eb3df67",
    "settlements.json": "b8a38c7dcd4084f3bc1e7879abeddda6d2899f5fc66010a0aa14e5848df5d2d9",
    "split-invoices.json": "e50be3d2c8a6796731da24fefed16aaffc3b4c2eb5e648b31888b9714e9ae738",
    "split-settlements.json": "2ffc54b9c307e53d00ee22eed7b98583ae2b3e81cc38f653225e56b112085cd3",
    "mapped-invoices.csv": "eec6cac536264cfe23a04a97e106a594e42b31bb6dfc400752574722af141701",
    "mapped-settlements.json": "812192bddf1ce7c9346dda99c21e08d2929b6b25decd52404aa5804668534d0f",
    "mapped-schema.json": "281a81360eecc950aa54e8b4529bd7e286856f7ae5373dd32a774303fbf0fc8c",
    "policy-review.json": "226b8157123256a8766ef9e50201594947a258be85df39cc1ac489ec5ab20732",
}
CASES = (
    ("strict", "Exact-key comparison", ("invoices.json", "settlements.json"), (), 0),
    ("grouped", "Grouped comparison", ("split-invoices.json", "split-settlements.json"), ("--grouped",), 0),
    ("mapped", "Mapped CSV and JSON", ("mapped-invoices.csv", "mapped-settlements.json"), ("--schema", "fixtures/mapped-schema.json"), 0),
    ("review", "Denied synthetic review", ("invoices.json", "settlements.json"), ("--policy", "fixtures/policy-review.json"), 3),
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pin_fixtures(root=ROOT):
    for name, expected in PINNED.items():
        data = (root / "fixtures" / name).read_bytes()
        if sha(data) != expected:
            raise ValueError(f"Public fixture {name} changed; review exact contents before updating its pin")


def native(args, exit_code):
    run = subprocess.run(
        [str(ROOT / ".build/nu"), "--no-config-file", "siftmark.nu", *args],
        cwd=ROOT,
        capture_output=True,
    )
    if run.returncode != exit_code:
        raise RuntimeError("Unexpected native exit: " + str(run.returncode))
    return run.stdout


def build(output):
    pin_fixtures()
    output.mkdir(parents=True, exist_ok=True)
    for filename in ("index.html", "style.css", "app.js"):
        shutil.copyfile(ROOT / "pages-demo" / filename, output / filename)
    entries = []
    for key, title, operands, flags, code in CASES:
        args = [f"fixtures/{name}" for name in operands] + list(flags)
        record = native([*args, "--receipt"], code)
        receipt = json.loads(record)
        filename = f"{key}.json"
        destination = (output / filename).resolve()
        destination.write_bytes(record)
        proof = json.loads(native([*args, "--verify-receipt", str(destination),
                                   "--expected-sha256", receipt["receipt_sha256"]], code))
        assert proof["verified"] and proof["group_count"] == len(receipt["report"])
        if code == 3:
            assert receipt["policy"]["passed"] is False and proof["policy_passed"] is False
        entries.append({"key": key, "title": title, "file": filename,
                        "exit_code": code, "file_sha256": sha(record),
                        "receipt_sha256": receipt["receipt_sha256"], "group_count": len(receipt["report"])})
    pin_fixtures()
    source = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    (output / "index.json").write_text(json.dumps({"source": source, "cases": entries}, indent=2) + "\n")


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
