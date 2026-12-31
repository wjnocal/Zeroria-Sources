"""Local Git fixtures for the read-only go-novel-dl checker. No Go or network needed."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import upstream_go as check

REGISTRY = '''package site
func NewDefaultRegistry() *Registry {
    registry := NewRegistry()
    // registry.Register("old", oldFactory)
    /* registry.RegisterWithHosts("other", nil, otherFactory) */
    registry.RegisterWithHosts(
        "sample", []string{"one.example", "two.example",},
        func() Site { return build(")", `registry.Register("fake", nil)`) },
    )
    registry.Register("plain", newPlain)
    return registry
}
'''
DEFAULTS = '''package site
var defaultAvailableSiteKeys = []string{
    // "old",
    "sample",
}
'''


class UpstreamGoTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.site = self.repo / check.SITE
        self.site.mkdir(parents=True)
        self.git("init", "-q")
        self.write("registry.go", REGISTRY)
        self.write("defaults.go", DEFAULTS)
        self.write("plain.go", "package site\n")
        self.base = self.commit()

    def git(self, *args):
        return subprocess.check_output([
            "git", "-C", str(self.repo), "-c", "user.name=Fixtures",
            "-c", "user.email=fixtures@example.org", "-c", "core.hooksPath=/dev/null",
            "-c", "commit.gpgsign=false", *args]).decode().strip()

    def write(self, name, text):
        (self.site / name).write_text(text, encoding="utf-8")

    def commit(self):
        self.git("add", "--", check.SITE)
        self.git("commit", "-qm", "Fixture")
        return self.git("rev-parse", "HEAD")

    def run_check(self, expected=0):
        output = io.StringIO()
        with patch.object(check, "BASE", self.base), contextlib.redirect_stdout(output):
            self.assertEqual(check.main(self.repo), expected)
        return output.getvalue()

    def test_snapshot_ignores_comments_strings_and_dirty_worktree(self):
        self.write("registry.go", "not committed")
        sites, defaults = check.snapshot(self.repo, self.base)
        self.assertEqual(sites, {"plain": set(), "sample": {"one.example", "two.example"}})
        self.assertEqual(defaults, ["sample"])
        report = self.run_check()
        self.assertIn("上游新增 0 次提交", report)
        self.assertIn("注册站点 2 → 2", report)
        self.assertIn("适配目录未变", report)
        self.assertEqual((self.site / "registry.go").read_text(), "not committed")

    def test_registration_hosts_defaults_and_file_status(self):
        self.write("registry.go", REGISTRY.replace("plain", "added").replace("two.", "three."))
        self.write("defaults.go", DEFAULTS.replace('"sample"', '"added"'))
        self.write("added.go", "package site\n")
        (self.site / "plain.go").unlink()
        self.commit()
        report = self.run_check()
        for change in ("新增注册　added", "取消注册　plain", "注册域名变化　sample",
                       "移出默认列表　sample", "加入默认列表　added", "新增　`added.go`",
                       "删除　`plain.go`", "修改　`defaults.go`"):
            self.assertIn(change, report)

    def test_adapter_resource_and_test_only_changes(self):
        (self.site / "resources").mkdir()
        self.write("resources/sample.json", "[]")
        self.write("sample_test.go", "package site")
        self.write("sample.go", 'package site\n// ::warning::private source text')
        self.commit()
        report = self.run_check()
        self.assertIn("注册表与默认列表未变", report)
        self.assertIn("适配目录变更（3）", report)
        for path in ("sample.go", "sample_test.go", "resources/sample.json"):
            self.assertIn(path, report)
        self.assertNotIn("::warning::", report)

    def test_invalid_or_ambiguous_registration_stops_review(self):
        for invalid in (REGISTRY.replace('"plain"', '"sample"'),
                        REGISTRY.replace('"sample"', 'dynamicID'),
                        REGISTRY.replace('"plain"', '"::error::"'),
                        REGISTRY.replace("registry.Register(", "helper.Register("),
                        REGISTRY.replace("NewDefaultRegistry", "NewDynamicRegistry")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                check.registry(invalid)
        self.write("defaults.go", DEFAULTS.replace('"sample"', '"unknown"'))
        self.commit()
        self.assertIn("请人工检查", self.run_check(expected=1))

    def test_duplicate_defaults_and_changed_shape_fail_closed(self):
        for invalid in (DEFAULTS.replace('"sample"', '"sample", "sample"'),
                        DEFAULTS.replace('"sample"', 'runtimeKey'),
                        DEFAULTS.replace("defaultAvailableSiteKeys", "allKeys")):
            self.write("defaults.go", invalid)
            self.commit()
            self.run_check(expected=1)

    def test_non_adapter_changes_and_order(self):
        (self.repo / "README.md").write_text("example")
        self.git("add", "README.md")
        self.commit()
        report = self.run_check()
        self.assertIn("上游新增 1 次提交", report)
        self.assertIn("适配目录未变", report)
        old = ({"one": set(), "two": set()}, ["one", "two"])
        new = (old[0], ["two", "one"])
        self.assertIn("- 默认列表顺序调整", list(check.table_changes(old, new)))

    def test_untrusted_path_and_oversized_input(self):
        self.write("`bad`[link]@admin.go", "package site")
        self.write("defaults.go", " " * (check.MAX_BYTES + 1))
        self.commit()
        report = self.run_check(expected=1)
        self.assertIn("admin.go", report)
        self.assertNotIn("`bad`", report)
        self.assertNotIn("[link]", report)
        self.assertNotIn("@admin", report)


if __name__ == "__main__":
    unittest.main()
