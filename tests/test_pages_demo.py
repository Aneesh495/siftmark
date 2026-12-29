import importlib.util
from pathlib import Path
import shutil
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_pages_demo", ROOT / "scripts/build_pages_demo.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PublicFixtureTests(unittest.TestCase):
    def test_only_reviewed_public_bytes_are_accepted(self):
        module.pin_fixtures(ROOT)
        with tempfile.TemporaryDirectory() as temporary:
            copy = Path(temporary)
            shutil.copytree(ROOT / "fixtures", copy / "fixtures")
            (copy / "fixtures/invoices.json").write_text("[]")
            with self.assertRaisesRegex(ValueError, "Public fixture invoices.json changed"):
                module.pin_fixtures(copy)
