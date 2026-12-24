"""Measure the native reconciliation entry point and independently check output."""
import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_reconcile import expected


def fixture(size):
    make = lambda i: {"id": f"key-{i:07}", "currency": "USD", "amount_minor": i - size}
    left = [make(i) for i in range(size)]
    right = [make(i) for i in range(size // 2, size // 2 + size)]
    left.append(dict(left[0]))
    right.append(dict(right[-1]))
    return left, right


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sizes", type=int, nargs="+", default=[250, 500, 1000])
    p.add_argument("--repetitions", type=int, default=3)
    p.add_argument("--timeout", type=float, default=45.0)
    args = p.parse_args()
    if not all(1 <= n <= 10000 for n in args.sizes) or not 1 <= args.repetitions <= 10:
        p.error("sizes must be 1..10000, repetitions 1..10")
    if not 0 < args.timeout <= 120:
        p.error("timeout must be positive and at most 120 seconds")
    runtime = os.environ.get("NU", "nu")
    version = subprocess.check_output([runtime, "--version"], text=True).strip()
    records = []
    for size in args.sizes:
        a, b = fixture(size)
        oracle = expected(a, b)
        with tempfile.TemporaryDirectory() as tmp:
            left, right = Path(tmp) / "left.json", Path(tmp) / "right.json"
            left.write_text(json.dumps(a))
            right.write_text(json.dumps(b))
            timings = []
            for _ in range(args.repetitions):
                start = time.perf_counter()
                result = subprocess.run(
                    [runtime, "--no-config-file", str(ROOT / "siftmark.nu"), str(left), str(right)],
                    cwd=ROOT, capture_output=True, text=True, timeout=args.timeout, check=True,
                )
                timings.append(time.perf_counter() - start)
                if json.loads(result.stdout) != oracle:
                    raise RuntimeError("Native CLI output differs from independent oracle")
        records.append({"rows_per_side_without_duplicates": size, "input_rows": len(a) + len(b),
                        "groups": len(oracle), "seconds": timings,
                        "median_seconds": statistics.median(timings)})
    print(json.dumps({"nushell": version, "repetitions": args.repetitions,
                      "verified_against_oracle": True, "measurements": records}, indent=2))


if __name__ == "__main__":
    main()
