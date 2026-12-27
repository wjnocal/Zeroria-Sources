"""Use only the current checkout's public, signed fixtures. No signing key required."""
import contextlib
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import catalog
import export_bundle
from rules import MAX_API


class BundleTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.out = self.root / "bundle"
        for folder in ("schema", "novels"):
            shutil.copytree(ROOT / folder, self.root / folder)
        for filename in ("index.json", "index.sig", "public.pem"):
            shutil.copyfile(ROOT / filename, self.root / filename)

    def test_verified_bundle(self):
        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            export_bundle.export(self.root, self.out)
        self.assertRegex(log.getvalue(), r"SPKI DER\): [0-9a-f]{64}")
        self.assertEqual({p.name for p in self.out.iterdir()},
                         {"source_versions.json", "source_versions.sig", "online_sources.json"})
        manifest = (self.root / "index.json").read_bytes()
        self.assertEqual((self.out / "source_versions.json").read_bytes(), manifest)
        self.assertEqual((self.out / "source_versions.sig").read_bytes(),
                         (self.root / "index.sig").read_bytes())
        expected = [catalog.parse((self.root / "novels" / (entry["id"] + ".json")).read_bytes())["rule"]
                    for entry in catalog.index(manifest)["novels"]]
        self.assertEqual(catalog.parse((self.out / "online_sources.json").read_bytes()), expected)

    def test_no_overwrite(self):
        self.out.mkdir()
        with self.assertRaises(FileExistsError):
            export_bundle.export(self.root, self.out)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_signed_index_tamper(self):
        with (self.root / "index.json").open("ab") as output:
            output.write(b" ")
        with self.assertRaises(subprocess.CalledProcessError):
            export_bundle.export(self.root, self.out)
        self.assertFalse(self.out.exists())

    def test_rule_digest_tamper(self):
        with (self.root / "novels/d8zw.json").open("ab") as output:
            output.write(b" ")
        with self.assertRaises(ValueError):
            export_bundle.export(self.root, self.out)
        self.assertFalse(self.out.exists())

    def test_export_separate_client_capabilities(self):
        sample = catalog.parse((ROOT / "tests/browser-profile.json").read_bytes())["baseRule"]
        files = []
        for key, api in (("legacyreader", 1), ("desktopreader", 2)):
            rule = dict(sample, id=key)
            if api == 2:
                rule["browserProfile"] = "desktop"
            data = dict(version=1, api=api, rule=rule)
            (self.root / "novels" / (key + ".json")).write_bytes(catalog.encode(data))
            files.append(rule)
        rows = catalog.entries(self.root)
        mixed = [rows[r["id"]] for r in files]
        self.assertEqual(export_bundle.extract_rules(self.root, mixed[:1], 1), files[:1])
        with self.assertRaisesRegex(ValueError, "desktopreader: unsupported rule API 2"):
            export_bundle.extract_rules(self.root, mixed, 1)
        self.assertEqual(export_bundle.extract_rules(self.root, mixed), files)
        for unsupported in [True, 0, MAX_API + 1]:
            with self.subTest(api=unsupported), self.assertRaisesRegex(ValueError, "unsupported client"):
                export_bundle.extract_rules(self.root, mixed, unsupported)

    def test_reject_future_api(self):
        entry = catalog.index((self.root / "index.json").read_bytes())["novels"][0]
        with self.assertRaisesRegex(ValueError, "unsupported rule API"):
            export_bundle.extract_rules(self.root, [dict(entry, api=MAX_API + 1)])


if __name__ == "__main__":
    unittest.main()
