#!/usr/bin/env python3
"""Create a portable, deterministic source distribution without Git or runtime binaries."""
import argparse
import gzip
import io
from pathlib import Path
import tarfile
import tempfile
import os

ROOT = Path(__file__).resolve().parents[1]
# Explicit source-only directories and formats. Do not sweep up a checkout's
# untracked credentials, cached runtime, generated receipts, or VCS metadata.
# Fixed manifest intentionally excludes even untracked files with valid
# source extensions (e.g. private JSON ledger accidentally placed in fixtures).
MANIFEST = (
    ".github/workflows/verify.yml", ".github/workflows/native-demo-pages.yml", ".gitignore", "Makefile", "README.md",
    "bin/siftmark", "siftmark.nu", "docs/acceptance.md", "docs/architecture.md",
    "fixtures/assignment-policy-review.json", "fixtures/batch.json", "fixtures/invoices.json", "fixtures/mapped-invoices.csv",
    "fixtures/mapped-schema.json", "fixtures/mapped-settlements.json",
    "fixtures/policy-review.json", "fixtures/settlements.json",
    "fixtures/split-invoices.json", "fixtures/split-settlements.json",
    "modules/core.nu", "modules/candidates.nu", "modules/assignment.nu", "modules/change.nu", "modules/ingest.nu", "modules/policy.nu", "modules/summary.nu",
    "scripts/benchmark_reconcile.py", "scripts/profile_assignment.nu", "scripts/profile_candidate_ranges.nu", "scripts/bootstrap-nu.sh",
    "scripts/package_source.py", "scripts/build_pages_demo.py", "pages-demo/index.html", "pages-demo/style.css", "pages-demo/app.js", "pages-demo/check.mjs", "tests/test_pages_demo.py", "tests/test_compare.py", "tests/test_grouped.py",
    "tests/test_package.py", "tests/test_policy.py", "tests/test_receipts.py", "tests/test_audit.py", "tests/test_batch.py",
    "tests/test_reconcile.py", "tests/test_schema.py", "tests/native-summary.nu", "tests/native-ingest-policy.nu",
    "tests/test_candidates.py", "tests/test_candidate_windows.py", "tests/native-candidates.nu", "tests/test_assignment.py", "tests/test_assignment_change.py", "tests/native-assignment.nu", "tests/native-assignment-change.nu", "tests/native-closure-work.nu",
)
EXECUTABLE = {"bin/siftmark", "scripts/bootstrap-nu.sh"}


def sources():
    for name in sorted(MANIFEST):
        path = ROOT / name
        if any(p.is_symlink() for p in (path, *path.parents) if p != ROOT and ROOT in p.parents):
            raise ValueError(f"Symlink in source distribution: {name}")
        if not path.is_file():
            raise ValueError(f"Missing regular source file: {name}")
        yield name, path.read_bytes()


def build(destination):
    # Capture all inputs before writing; reject invalid sources without leaving
    # a partial destination. USTAR metadata, member order and gzip header are fixed.
    members = list(sources())
    destination = destination.resolve()
    if ROOT == destination or (ROOT in destination.parents and destination.parent != ROOT / "dist"):
        raise ValueError("Use an external destination or the dist directory")
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as raw:
            tmp = Path(raw.name)
            with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0, compresslevel=9) as zipped:
                with tarfile.open(fileobj=zipped, mode="w", format=tarfile.USTAR_FORMAT) as tf:
                    for name, data in members:
                        info = tarfile.TarInfo("siftmark/" + name)
                        info.size = len(data)
                        info.mode = 0o755 if name in EXECUTABLE else 0o644
                        tf.addfile(info, io.BytesIO(data))
        os.chmod(tmp, 0o644)
        os.replace(tmp, destination)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        build(args.destination)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"Cannot package: {exc}\n")
