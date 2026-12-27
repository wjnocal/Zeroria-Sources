"""Protocol regressions. No network calls or signing keys required."""
import copy
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import catalog
from rules import check_rule, validate, MAX_API, NOVEL
from upstream import changes


class CatalogTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        shutil.copytree(ROOT / "novels", self.root / "novels")
        shutil.copytree(ROOT / "schema", self.root / "schema")
        self.before = (ROOT / "index.json").read_bytes()
        (self.root / "index.json").write_bytes(self.before)
        self.old = catalog.index(self.before)
        self.source = self.root / "novels/d8zw.json"
        self.data = catalog.parse(self.source.read_bytes())

    def test_reproducible(self):
        self.assertEqual(self.before, catalog.generate(self.root, self.old))
        self.assertEqual(self.before, catalog.check_content(self.root))

    def test_incremental_update(self):
        self.data["rule"]["comment"] = "测试文案"
        self.data["version"] += 1
        self.source.write_bytes(catalog.encode(self.data))
        raw = catalog.generate(self.root, self.old)
        new = catalog.index(raw)
        self.assertEqual(new["revision"], self.old["revision"] + 1)
        self.assertEqual([a["id"] for a, b in zip(self.old["novels"], new["novels"]) if a != b],
                         ["d8zw"])
        with self.assertRaises(ValueError):
            catalog.generate(self.root, self.old, self.old["revision"])
        (self.root / "index.json").write_bytes(raw)
        self.assertEqual(raw, catalog.check_content(self.root, ROOT / "index.json"))

    def test_raw_byte_change_requires_bump(self):
        self.source.write_bytes(self.source.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            catalog.generate(self.root, self.old)
        with self.assertRaises(ValueError):
            catalog.check_content(self.root)

    def test_revision_or_version_regression(self):
        with self.assertRaises(ValueError):
            catalog.generate(self.root, self.old, 0)
        newer = copy.deepcopy(self.old)
        newer["novels"][-1]["version"] += 1
        with self.assertRaises(ValueError):
            catalog.generate(self.root, newer)

    def test_removal_and_wrong_id(self):
        renamed = self.source.with_name("renamed.json")
        self.source.rename(renamed)
        with self.assertRaises(ValueError):
            catalog.entries(self.root)
        renamed.unlink()
        with self.assertRaises(ValueError):
            catalog.generate(self.root, self.old)

    def test_locked_builtin(self):
        p = self.root / "novels/fanqie.json"
        p.write_bytes(p.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            catalog.entries(self.root)

    def test_strict_json(self):
        with self.assertRaises(ValueError):
            catalog.parse(b'{"version":1,"version":2}')
        self.old["novels"].append(self.old["novels"][0])
        with self.assertRaises(ValueError):
            catalog.index(catalog.encode(self.old))
        for field, value in [("version", True), ("api", 0), ("version", 2147483648)]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                validate({**self.data, field: value}, NOVEL, "entry")

    def test_profile_vectors(self):
        vectors = catalog.parse((ROOT / "tests/browser-profile.json").read_bytes())
        for case in vectors["cases"]:
            with self.subTest(case=case):
                rule = {**vectors["baseRule"], **case["fields"]}
                wrapper = dict(version=1, api=case["api"], rule=rule)
                if case["expect"] == "reject":
                    with self.assertRaises(ValueError):
                        validate(wrapper, NOVEL, "entry")
                        check_rule(rule)
                else:
                    validate(wrapper, NOVEL, "entry")
                    check_rule(rule)
                    self.assertEqual(rule.get("browserProfile", "mobile"), case["expect"])

    def test_index_advertises_unknown_capabilities_but_cannot_publish_them(self):
        future = copy.deepcopy(self.old)
        row = next(row for row in future["novels"] if row["id"] == "d8zw")
        row["api"] = MAX_API + 1
        self.assertEqual(catalog.index(catalog.encode(future)), future)
        self.data["api"] = MAX_API + 1
        self.source.write_bytes(catalog.encode(self.data))
        with self.assertRaisesRegex(ValueError, "api"):
            catalog.entries(self.root)

    def test_profile_upgrade_and_rollback(self):
        rule = self.data["rule"]
        self.data["version"] += 1
        self.data["api"] = 2
        rule["browserProfile"] = "desktop"
        self.source.write_bytes(catalog.encode(self.data))
        upgraded = catalog.index(catalog.generate(self.root, self.old))
        self.assertEqual(upgraded["schema"], 1)
        self.assertEqual(upgraded["revision"], self.old["revision"] + 1)
        self.assertEqual(next(r for r in upgraded["novels"] if r["id"] == "d8zw")["api"], 2)
        self.data["version"] += 1
        del rule["browserProfile"]
        self.data["api"] = 1
        self.source.write_bytes(catalog.encode(self.data))
        with self.assertRaisesRegex(ValueError, "api downgrade"):
            catalog.generate(self.root, upgraded)
        self.data["api"] = 2
        self.source.write_bytes(catalog.encode(self.data))
        self.assertEqual(catalog.index(catalog.generate(self.root, upgraded))["revision"],
                         upgraded["revision"] + 1)

    def test_bad_rules(self):
        for path, value in [
                ("name", "🪐" * 41), ("id", "../extra"), ("baseUrl", "https://localhost/"),
                ("baseUrl", "https://127.0.0.1/"), ("baseUrl", "https://a@walls.example/"),
                ("baseUrl", "http://example.org/"), ("search.url", "https://elsewhere.org/?q=%s"),
                ("search.url", "javascript:foo()"), ("search.cookies", "auth=abc"),
                ("search.data", {"q": "%s"}), ("comment", "x@JS :alert(1)"),
                ("chapter.content", "div<script>"), ("crawl", {"minIntervalMillis": 1300}),
                ("toc.url", "https://www.d8zw.com/%s/%x/"),
                ("search.credential", "unused"), ("toc.item", ""), ("chapter.content", "#x@js:1"),
                ("chapter.nextPageInJs", "script()"), ("crawl.concurrency", 6),
                ("crawl.timeoutMillis", -1), ("crawl.maxRetries", 8),
                ("toc.url", "https://www.d8zw.com/%s/%s/"), ("toc.baseUri", "file:///%s")]:
            item = copy.deepcopy(self.data)
            obj = item["rule"]
            keys = path.split(".")
            for key in keys[:-1]:
                obj = obj[key]
            obj[keys[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                validate(item, NOVEL, "entry")
                check_rule(item["rule"])

    def test_upstream_summary(self):
        report = list(changes({"A": {"url": "old"}, "B": {}},
                              {"A": {"url": "new"}, "C": {"search": "remote script"}}))
        self.assertEqual(len(report), 3)
        self.assertIn("url", report[0])
        self.assertNotIn("remote script", str(report))


if __name__ == "__main__":
    unittest.main()
