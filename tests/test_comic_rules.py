"""Conformance checks using reserved .example domains only. No network access."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from catalog import encode
from comic_rules import MAX_BYTES, RESERVED_IDS, SCHEMA, identity, parse_rule


def sample_rule(adapter="jsonV1", key="sample", version=1):
    """One synthetic searchable collection with two interchangeable wire formats."""
    html = adapter == "htmlV1"
    title = "h1" if html else "/title"
    return {
        "kind": "comicRule", "api": 1, "id": key, "version": version, "adapter": adapter,
        "origin": "https://reader.example", "imageHosts": ["images.example"],
        "label": {"zh-Hans": "测试漫画", "en": "Test comics"},
        "capabilities": ["search", "details", "chapters", "read"],
        "search": {"path": "/search?q={query}&page={page}",
                   "items": "article.item" if html else "/items",
                   "fields": {"id": "@data-id" if html else "/id", "title": title}},
        "details": {"path": "/works/{work}", "fields": {"title": title}},
        "chapters": {"path": "/works/{work}/chapters", "items": "li" if html else "/chapters",
                     "fields": {"id": "@data-id" if html else "/id",
                                "title": "a" if html else "/title"}},
        "pages": {"path": "/chapters/{chapter}", "items": ".pages > img" if html else "/pages",
                  "fields": {"url": "@src" if html else ""}},
    }


class ComicRuleTest(unittest.TestCase):
    def test_schema_matches_publisher(self):
        self.assertEqual(json.loads((ROOT / "schema/comic-rule.schema.json").read_bytes()), SCHEMA)

    def reject(self, field, values, adapter="jsonV1"):
        keys = field.split(".")
        for value in values:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                obj = section = sample_rule(adapter)
                for k in keys[:-1]:
                    section = section[k]
                section[keys[-1]] = value
                parse_rule(encode(obj))

    def test_json_and_html(self):
        for adapter in ("jsonV1", "htmlV1"):
            obj = sample_rule(adapter)
            obj.update(minIntervalMs=100, probePath="/ping", idSchema="v1")
            obj["search"].update(firstPage=0, pageSize=100, path="/search?q={query}&from={cursor}",
                                 next="/next" if adapter == "jsonV1" else "nav > a.next@href")
            obj["chapters"]["fields"]["title"] = "/a~1b/~0" if adapter == "jsonV1" else "#title"
            self.assertEqual(parse_rule(encode(obj)), obj)

    def test_immutable_identity(self):
        obj = sample_rule()
        previous = identity(obj)
        obj.update(idSchema="v1", version=2, origin="https://new.example")
        obj["search"]["fields"]["title"] = "/name"
        self.assertEqual(identity(obj), previous)
        for field in ("id", "idSchema", "adapter"):
            self.assertNotEqual(previous, identity(dict(obj, **{field: "new"})))
        for section in ("search", "chapters"):
            obj = sample_rule()
            obj[section]["fields"]["id"] = "/slug"
            self.assertNotEqual(previous, identity(obj))

    def test_strict_json_and_bytes(self):
        raw = encode(sample_rule())
        padded = raw.ljust(MAX_BYTES)
        self.assertEqual(parse_rule(padded), sample_rule())
        for blob in (b"", padded + b" ", b"\xef\xbb\xbf" + raw, b"\xff", raw + b"{}",
                     raw.replace(b'"api": 1', b'"api": 1, "\\u0061pi": 2'),
                     raw.replace(b'"version": 1', b'"version": NaN'),
                     raw.replace(b'"version": 1', b'"version": 1.0'),
                     raw.replace(b'"version": 1', b'"version": 1e0'),
                     raw.replace(b'"Test comics"', br'"\ud800"'),
                     b"[" * 1200 + b"]" * 1200):
            with self.subTest(size=len(blob)), self.assertRaises(ValueError):
                parse_rule(blob)

    def test_reserved_ids_and_versions(self):
        self.reject("id", ["../mine", "", "X", "a" * 49, *RESERVED_IDS])
        self.reject("api", [True, False, "1", 2, -1])
        self.reject("version", [True, 0, -1, 2147483648])
        self.reject("adapter", ["pepperEpisodesV1", "xkcdV1", "ndlV1", "js"])
        self.reject("idSchema", ["", "x:y", "x" * 33])
        self.reject("label", [{}, {"": "x"}, {"zh": " x"}, {"en": "x\u202e"},
                              {"zh-Hans": "😀" * 33}, {f"k{i}": "x" for i in range(17)}])
        self.reject("minIntervalMs", [99, 5001, None])
        self.reject("capabilities", [["search", "details", "read", "read"],
                                     ["search", "details", "chapters", "offline"]])

    def test_hosts(self):
        for bad in ("user@reader.example", "reader.example/", "reader.example:443",
                    "localhost", "home.arpa", "site.lan", "foo.internal", "hidden.onion",
                    "127.0.0.1", "0x7f000001", "[::1]", "*.example", "A.example",
                    "-a.example", "a-.example", "a..example", "x" * 64 + ".example"):
            self.reject("origin", ["https://" + bad])
            self.reject("imageHosts", [[bad]])
        self.reject("origin", ["http://reader.example", "file:///a/b"])
        self.reject("imageHosts", [["a.example", "a.example"], [f"i{i}.example" for i in range(13)]])

    def test_templates(self):
        self.reject("search.path", ["/", "//site.example/{query}", "/{query}#x", "/{query}/../",
                                    "/{query}/%2e%2e/", "/{query}\\", "/{query}/{work}",
                                    "/{query}/{bad1}", "/{query}/%ff", "/{query}/%",
                                    "/{query}?api%4Bey=a", "/{query}?access_token=x",
                                    "/{query}?a=1&Authori-zation=x", "/{query}?sessionId=x"])
        self.reject("probePath", ["/{query}", "/{work}", "https://reader.example"])
        self.reject("search.path", ["/{query}/{cursor}"])
        self.reject("details.path", ["/{chapter}", "/{work}/{page}"])
        self.reject("pages.path", ["/{work}"])
        self.reject("search.firstPage", [-1, 2])
        self.reject("search.pageSize", [0, 101])
        obj = sample_rule()
        obj["search"].update(path="/{query}", next="/value")
        with self.assertRaises(ValueError):
            parse_rule(encode(obj))

    def test_selector_languages(self):
        self.reject("search.items", ["$.path", "items", "/~", "/~2", "/a" * 17])
        self.reject("pages.fields.url", ["a@href", "javascript:void(0)"])
        self.reject("search.items", ["", "> div", "b >> em", "div >", ".a@href", "a:has(b)",
                                     "a[href]", "a b c d e f g", "#", "a" * 113], "htmlV1")
        self.reject("search.fields.id", ["@data-x@y", "a@onclick()", "/id", ".@"], "htmlV1")

    def test_no_unknown_fields_or_missing_required_mappings(self):
        for field in ("headers", "cookies", "js", "key", "login", "search.redirect",
                      "pages.next", "chapters.pageSize", "details.fields.password"):
            self.reject(field, ["value"])
        for section, field in (("search", "id"), ("details", "title"),
                               ("chapters", "id"), ("pages", "url")):
            obj = sample_rule()
            del obj[section]["fields"][field]
            with self.subTest(section=section), self.assertRaises(ValueError):
                parse_rule(encode(obj))
