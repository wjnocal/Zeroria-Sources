"""Publisher, client wire format and local-only upgrade regression tests."""
import base64
from dataclasses import replace
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import comic_vectors
from test_comic_rules import sample_rule
import catalog
import comics

ROOT = Path(__file__).resolve().parents[1]


class ComicCatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sandbox = tempfile.TemporaryDirectory()
        cls.addClassCleanup(sandbox.cleanup)
        cls.vectors = Path(sandbox.name) / "vectors"
        comic_vectors.generate(cls.vectors)
        cls.first = comics.load(cls.vectors / "v1")
        cls.second = comics.load(cls.vectors / "v2")
        cls.third = comics.load(cls.vectors / "v3")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name)
        self.base = self.temp / "base"
        shutil.copytree(self.vectors / "v1", self.base)
        self.tree = self.base / "comics" / "v1"
        self.inputs = self.temp / "inputs"
        self.inputs.mkdir()

    def test_schema_and_strict_index(self):
        self.assertEqual(comics.INDEX_SCHEMA,
                         catalog.parse((ROOT / "schema/comic-index.schema.json").read_bytes()))
        raw = self.first.raw
        entry = comics.index(raw)["entries"][0]
        for bad in (raw.replace(b'"schema":', b'"schema":1,"schema":'),
                    raw + b" " * comics.MAX_INDEX, (ROOT / "index.json").read_bytes(),
                    raw.replace(b'"revision": 1', b'"revision": true'), b"\xef\xbb\xbf" + raw):
            with self.assertRaises(ValueError):
                comics.index(bad)
        for row in [dict(entry, **{k: v}) for k, v in (
                ("version", 0), ("api", 2), ("api", True), ("version", 2147483648),
                ("id", "A"), ("sha256", "f" * 63), ("adapter", "script"),
                ("id", "../../a"), ("id", "a\n"), ("extra", 1))]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                comics.index(catalog.encode(dict(comics.index(raw), entries=[row])))
        for rows in ([], [entry, entry], [dict(entry, id=f"s{i}") for i in range(65)]):
            with self.assertRaises(ValueError):
                comics.index(catalog.encode(dict(comics.index(raw), entries=rows)))

    def test_partial_update_order_and_unchanged_bytes(self):
        self.assertEqual(list(self.second.payloads), ["alpha", "beta"])
        self.assertEqual(self.first.payloads["beta"], self.third.payloads["beta"])
        self.assertEqual(comics.compare(self.first, self.second), ["alpha: v1 -> v2"])
        self.assertIn("manual confirmation", comics.compare(self.second, self.third)[0])
        (self.inputs / "alpha.json").write_bytes(self.second.payloads["alpha"])
        self.assertEqual(comics.prepare(self.first, self.inputs)[0].raw, self.second.raw)
        self.assertEqual(comics.prepare(self.second, self.inputs), (self.second, []))
        (self.inputs / "aaa.json").write_bytes(catalog.encode(sample_rule(key="aaa")))
        result, _ = comics.prepare(self.second, self.inputs)
        self.assertEqual(list(result.payloads), ["alpha", "beta", "aaa"])
        self.assertEqual(result.revision, 3)

    def test_optional_image_hosts_and_origin_consent(self):
        a = sample_rule()
        a.pop("imageHosts")
        old = {"sample": catalog.encode(a)}
        for kwargs, prompt in [({}, False), ({"imageHosts": ["reader.example"]}, False),
                               ({"origin": "https://moved.example"}, True)]:
            new = {"sample": catalog.encode(dict(a, version=2, **kwargs))}
            self.assertEqual("manual" in comics.changes(old, new)[0], prompt)

    def test_unpublished_only_when_directory_absent(self):
        shutil.rmtree(self.base / "comics")
        empty = comics.load(self.base, allow_unpublished=True)
        self.assertEqual(empty.revision, 0)
        with self.assertRaises(ValueError):
            comics.load(self.base)
        with self.assertRaises(ValueError):
            comics.compare(self.first, empty)
        self.tree.mkdir(parents=True)
        with self.assertRaises(ValueError):
            comics.load(self.base, allow_unpublished=True)

    def test_never_overwrite_or_orphan_collections(self):
        alpha = catalog.parse(self.second.payloads["alpha"])
        for change in (dict(idSchema="next"), {"adapter": "htmlV1"}):
            with self.assertRaises(ValueError):
                comics.changes(self.first.payloads,
                               dict(self.first.payloads, alpha=catalog.encode(dict(alpha, **change))))
        for part in ("search", "chapters"):
            edited = catalog.parse(self.second.payloads["alpha"])
            edited[part]["fields"]["id"] = "/work_id"
            with self.assertRaisesRegex(ValueError, "identity"):
                comics.changes(self.first.payloads,
                               dict(self.first.payloads, alpha=catalog.encode(edited)))
        with self.assertRaises(ValueError):
            comics.changes(self.first.payloads, {})
        with self.assertRaises(ValueError):
            comics.compare(self.second, self.first)
        with self.assertRaises(ValueError):
            comics.compare(self.first, replace(self.first, raw=self.first.raw + b" "))
        with self.assertRaises(ValueError):
            comics.compare(self.first, replace(self.second, public=b"replaced"))
        for data in (self.first.payloads["alpha"], self.second.payloads["alpha"] + b"\n"):
            (self.inputs / "alpha.json").write_bytes(data)
            with self.assertRaisesRegex(ValueError, "increment"):
                comics.prepare(self.second, self.inputs)

    def test_integrity_protection(self):
        entry = comics.index(self.first.raw)["entries"][0]
        for path in (self.tree / "index.json", self.tree / "index.sig",
                     self.tree / "rules" / (entry["sha256"] + ".json")):
            data = path.read_bytes()
            path.write_bytes(data + b" ")
            with self.subTest(path=path), self.assertRaises((ValueError, subprocess.CalledProcessError)):
                comics.load(self.base)
            path.write_bytes(data)
        (self.tree / "index.sig").write_bytes(b"x" * 1025)
        with self.assertRaises(ValueError):
            comics.load(self.base)

    def test_reject_inconsistent_even_when_signed(self):
        key = self.temp / "key"
        blank = self.temp / "blank"
        comic_vectors.generate_key(blank, key)
        shutil.copyfile(blank / "public.pem", self.base / "public.pem")
        obj = comics.index(self.first.raw)
        obj["entries"][0]["version"] += 1
        raw = catalog.encode(obj)
        (self.tree / "index.json").write_bytes(raw)
        signature = subprocess.check_output(["openssl", "dgst", "-sha256", "-sign", str(key)], input=raw)
        (self.tree / "index.sig").write_bytes(base64.b64encode(signature))
        with self.assertRaisesRegex(ValueError, "disagree"):
            comics.load(self.base)

    def test_no_unlisted_missing_or_symlinked_payloads(self):
        directory = self.tree / "rules"
        extra = directory / "unlisted.json"
        extra.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            comics.load(self.base)
        extra.unlink()
        selected = next(directory.iterdir())
        other = self.temp / "copy"
        selected.rename(other)
        with self.assertRaises(ValueError):
            comics.load(self.base)
        selected.symlink_to(other)
        with self.assertRaises(ValueError):
            comics.load(self.base)
        directory.rename(self.temp / "other")
        directory.symlink_to(self.temp / "other", target_is_directory=True)
        with self.assertRaises(ValueError):
            comics.load(self.base)

    def test_strict_input_directory(self):
        with self.assertRaises(ValueError):
            comics.prepare(self.first, self.inputs)
        path = self.inputs / "wrong.json"
        path.write_bytes(self.second.payloads["alpha"])
        with self.assertRaises(ValueError):
            comics.prepare(self.first, self.inputs)
        (self.inputs / "alpha.json").symlink_to(path)
        with self.assertRaises(ValueError):
            comics.prepare(self.first, self.inputs)

    def test_payload_and_export_sizes(self):
        for i in range(33):
            rule = sample_rule(key=f"large{i}")
            (self.inputs / f"large{i}.json").write_bytes(catalog.encode(rule).ljust(65536))
        with self.assertRaisesRegex(ValueError, "2 MiB"):
            comics.prepare(self.first, self.inputs)
        for i in range(25, 33):
            (self.inputs / f"large{i}.json").unlink()
        valid, _ = comics.prepare(self.first, self.inputs)
        with self.assertRaisesRegex(ValueError, "after Base64"):
            comics.bundle(replace(valid, signature=self.first.signature))

    def test_signed_comics_bytes_and_vectors(self):
        expected = catalog.parse((self.vectors / "expected.json").read_bytes())
        self.assertEqual(comics.digest(self.first.public), expected["spkiSha256"])
        for current, case in zip([self.first, self.second, self.third], expected["cases"]):
            self.assertEqual(comics.digest(current.raw), case["indexSha256"])
            self.assertEqual(current.revision, case["revision"])
            blob = comics.bundle(current)
            self.assertEqual(blob, (self.vectors / case["directory"] / "bundle.json").read_bytes())
            obj = catalog.parse(blob)
            self.assertEqual(len(obj), 5)
            self.assertEqual(obj["kind"], "signedComics")
            for name, raw in (("index", current.raw), ("signature", current.signature),
                              ("publicKey", current.public)):
                self.assertEqual(base64.b64decode(obj[name], validate=True), raw)
            for key, payload in current.payloads.items():
                sha = case["rules"][key]
                self.assertEqual(comics.digest(payload), sha)
                self.assertEqual(base64.b64decode(obj["rules"][sha], validate=True), payload)

    def test_portable_playback_cases(self):
        playback = catalog.parse((self.vectors / "expected.json").read_bytes())["playback"]
        for current in (self.first, self.second, self.third):
            root = self.vectors / f"v{current.revision}"
            responses = catalog.parse((root / "responses.json").read_bytes())
            self.assertEqual(set(responses), {"alpha", "beta"})
            for key, data in current.payloads.items():
                rule = catalog.parse(data)
                fixtures = responses[key]
                self.assertEqual(len(fixtures), 5)
                for number, ids in enumerate(playback["searchPages"], 1):
                    path = rule["search"]["path"].format(query="%E6%B5%8B%E8%AF%95%20%26%3F%23", page=number)
                    for work in ids:
                        self.assertIn(work, fixtures[path])
                self.assertIn(playback["title"], fixtures["/works/b2"])
                self.assertIn(playback["chapter"], fixtures["/works/b2/chapters"])
                self.assertIn(playback["pages"][0], fixtures["/chapters/c2"])

    def test_build_safety(self):
        key, out = self.temp / "key", self.temp / "candidate"
        comic_vectors.generate_key(self.temp / "other", key)
        (self.inputs / "alpha.json").write_bytes(self.second.payloads["alpha"])
        with self.assertRaises(subprocess.CalledProcessError):
            comics.build(self.base, self.inputs, key, out)
        self.assertFalse(out.exists())
        key.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "owner-only"):
            comics.build(self.base, self.inputs, key, out)
        key.chmod(0o600)
        with self.assertRaisesRegex(ValueError, "already exists"):
            comics.build(self.base, self.inputs, key, self.base)
        key.rename(self.base / "test.pem")
        with self.assertRaisesRegex(ValueError, "outside"):
            comics.build(self.base, self.inputs, self.base / "test.pem", out)
        self.assertEqual(comics.load(self.base), self.first)

    def test_cli_verify_preview_export(self):
        cmd = [sys.executable, str(ROOT / "tools/comics.py"), "--root", str(self.base)]
        subprocess.run(cmd + ["verify", "--base", str(self.base)], check=True, capture_output=True)
        path = self.temp / "preview.json"
        (self.inputs / "alpha.json").write_bytes(self.second.payloads["alpha"])
        subprocess.run(cmd + ["preview", "--input", str(self.inputs), "--output", str(path)],
                       check=True, capture_output=True)
        self.assertEqual(path.read_bytes(), self.second.raw)
        duplicate = subprocess.run(cmd + ["export", "--output", str(path)], capture_output=True)
        self.assertNotEqual(duplicate.returncode, 0)
        self.assertEqual(path.read_bytes(), self.second.raw)
        dst = self.temp / "bundle.json"
        subprocess.run(cmd + ["export", "--output", str(dst)], check=True, capture_output=True)
        self.assertEqual(dst.read_bytes(), comics.bundle(self.first))
