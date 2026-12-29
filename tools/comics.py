#!/usr/bin/env python3
"""Review and assemble signed comics/v1 updates locally. No network or Git writes."""
import argparse
import base64
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile

import catalog
import comic_rules
from rules import HASH, ID, INT, record, require, validate

MAX_COUNT, MAX_TOTAL, MAX_INDEX, MAX_SIG = 64, 2 << 20, 128 << 10, 1024
INDEX_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Zeroria Sources · comics v1",
    **record("kind schema revision entries",
             kind={"type": "string", "const": "comics"},
             schema={"type": "integer", "const": 1}, revision=INT,
             entries={"type": "array", "minItems": 1, "maxItems": MAX_COUNT,
                      "items": record("id version api adapter sha256",
                                      id=ID, version=INT, api={"type": "integer", "const": 1},
                                      adapter={"type": "string", "enum": list(comic_rules.ADAPTERS)},
                                      sha256=HASH)})
}


def digest(raw):
    return sha256(raw).hexdigest()


def b64(raw):
    return base64.b64encode(raw).decode("ascii")


def index(raw):
    require(0 < len(raw) <= MAX_INDEX, "invalid index size")
    obj = catalog.parse(raw)
    validate(obj, INDEX_SCHEMA, "comics index")
    rows = obj["entries"]
    require(len({r["id"] for r in rows}) == len(rows), "duplicate comic ID")
    return obj


def key_bytes(root):
    pem = catalog.read(root / "public.pem", 8192)
    lines = pem.splitlines()
    require(len(lines) >= 3 and lines[0] == b"-----BEGIN PUBLIC KEY-----" and
            lines[-1] == b"-----END PUBLIC KEY-----", "expected a single SPKI public key")
    der = base64.b64decode(b"".join(lines[1:-1]), validate=True)
    require(0 < len(der) <= 4096, "invalid SPKI length")
    canonical = subprocess.check_output(["openssl", "pkey", "-pubin", "-outform", "der"], input=pem)
    require(canonical == der, "invalid SPKI encoding")
    return der


def check_signature(root, raw, text):
    # Android bounds the entire Base64 response, including its final newline.
    require(0 < len(text) <= MAX_SIG, "signature text exceeds Android limit")
    line = text.removesuffix(b"\n")
    signature = base64.b64decode(line, validate=True)
    require(b64(signature).encode() == line, "expected canonical Base64")
    catalog.verify(root, raw, signature)
    return signature


def names(directory, limit):
    require(directory.is_dir() and not directory.is_symlink(),
            f"{directory.name}: expected a regular directory")
    result = set()
    for path in directory.iterdir():
        result.add(path.name)
        require(len(result) <= limit, f"{directory.name}: unexpected or too many files")
    return result


def entry(rule, payload):
    return {k: rule[k] for k in ("id", "version", "api", "adapter")} | {"sha256": digest(payload)}


@dataclass
class Catalog:
    raw: bytes
    signature: bytes
    public: bytes
    payloads: dict  # ID -> exact bytes; round-tripping through JSON changes signatures.

    @property
    def revision(self):
        return index(self.raw)["revision"] if self.raw else 0


def load(root, allow_unpublished=False):
    public = key_bytes(root)
    parent = root / "comics"
    if allow_unpublished and not parent.exists() and not parent.is_symlink():
        return Catalog(b"", b"", public, {})
    require(names(parent, 1) == {"v1"}, "expected comics/v1")
    directory = parent / "v1"
    require(names(directory, 3) == {"index.json", "index.sig", "rules"},
            "incomplete or unexpected comic catalog files")
    raw = catalog.read(directory / "index.json", MAX_INDEX)
    sig = check_signature(root, raw, catalog.read(directory / "index.sig", MAX_SIG))
    manifest = index(raw)
    expected = {row["sha256"] + ".json" for row in manifest["entries"]}
    require(names(directory / "rules", MAX_COUNT) == expected, "missing or unreferenced rule file")
    payloads = {}
    total = 0
    for row in manifest["entries"]:
        data = catalog.read(directory / "rules" / (row["sha256"] + ".json"), comic_rules.MAX_BYTES)
        total += len(data)
        require(total <= MAX_TOTAL, "catalog rules exceed 2 MiB")
        require(digest(data) == row["sha256"], "rule digest mismatch")
        require(entry(comic_rules.parse_rule(data), data) == row, "index and rule disagree")
        payloads[row["id"]] = data
    require(public == key_bytes(root), "verification key changed during verification")
    return Catalog(raw, sig, public, payloads)


def image_hosts(rule):
    return set(rule.get("imageHosts", [])) | {rule["origin"].removeprefix("https://")}


def changes(before, after):
    """A changed identity would strand existing bookmarks even under a new version."""
    require(before.keys() <= after.keys(), "removing a published ID is unsupported in v1")
    report = []
    for key, data in after.items():
        if before.get(key) == data:
            continue
        new = comic_rules.parse_rule(data)
        if key not in before:
            report.append(f"{key}: new v{new['version']} (manual confirmation)")
            continue
        old = comic_rules.parse_rule(before[key])
        require(new["version"] > old["version"], f"{key}: increment rule version")
        require(comic_rules.identity(new) == comic_rules.identity(old),
                f"{key}: incompatible identity, assign a new ID")
        expanded = (new["origin"] != old["origin"] or
                    not image_hosts(new) <= image_hosts(old) or
                    not set(new["capabilities"]) <= set(old["capabilities"]))
        notice = " (new permissions, manual confirmation)" if expanded else ""
        report.append(f"{key}: v{old['version']} -> v{new['version']}{notice}")
    return report


def compare(base, current):
    require(base.public == current.public, "pinned public key changed")
    require(base.raw == current.raw or current.revision > base.revision,
            "catalog rollback or different bytes at same revision")
    return changes(base.payloads, current.payloads)


def prepare(previous, inputs):
    """Merge a small set of reviewed replacements; all unlisted entries survive."""
    files = names(inputs, MAX_COUNT)
    require(files, "no rule files supplied")
    payloads = previous.payloads.copy()
    for filename in sorted(files):
        data = catalog.read(inputs / filename, comic_rules.MAX_BYTES)
        rule = comic_rules.parse_rule(data)
        require(filename == rule["id"] + ".json", "expected <id>.json")
        payloads[rule["id"]] = data
    require(sum(map(len, payloads.values())) <= MAX_TOTAL, "catalog rules exceed 2 MiB")
    report = changes(previous.payloads, payloads)
    if not report:
        return previous, report
    rows = [entry(comic_rules.parse_rule(data), data) for data in payloads.values()]
    raw = catalog.encode(dict(kind="comics", schema=1, revision=previous.revision + 1, entries=rows))
    index(raw)
    return Catalog(raw, b"", previous.public, payloads), report


def build(root, inputs, key, output):
    """Publish only a fully re-verified, self-contained candidate to a fresh sibling path."""
    before = load(root, allow_unpublished=True)
    candidate, report = prepare(before, inputs)
    require(report, "no changes to sign")
    key = key.expanduser().resolve(strict=True)
    require(key.is_file() and root.resolve() not in key.parents and
            catalog.ROOT not in key.parents and inputs.resolve() not in key.parents,
            "keep the private key outside repositories and input directories")
    require(not key.stat().st_mode & 0o077, "private key must be owner-only (chmod 600)")
    require(not output.exists() and not output.is_symlink(), "output already exists")
    require(root.resolve() not in output.resolve().parents and catalog.ROOT not in output.resolve().parents,
            "write candidates outside the repository")
    signature = subprocess.check_output(["openssl", "dgst", "-sha256", "-sign", str(key)],
                                        input=candidate.raw)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        staging = Path(temp) / "candidate"
        directory = staging / "comics" / "v1"
        (directory / "rules").mkdir(parents=True)
        (staging / "public.pem").write_bytes(catalog.read(root / "public.pem", 8192))
        for data in candidate.payloads.values():
            (directory / "rules" / (digest(data) + ".json")).write_bytes(data)
        (directory / "index.json").write_bytes(candidate.raw)
        (directory / "index.sig").write_bytes(base64.b64encode(signature) + b"\n")
        verified = load(staging)
        compare(before, verified)
        require(load(root, allow_unpublished=True) == before, "base changed during signing")
        require(not output.exists() and not output.is_symlink(), "output already exists")
        staging.rename(output)
    return verified, report


def bundle(current):
    """A user subscription is a single envelope, never an alternative official index."""
    require(current.signature, "missing signed catalog")
    data = catalog.encode(dict(kind="signedComics", publicKey=b64(current.public),
                               index=b64(current.raw), signature=b64(current.signature),
                               rules={digest(raw): b64(raw) for raw in current.payloads.values()}))
    require(len(data) <= MAX_TOTAL, "signed subscription exceeds 2 MiB after Base64")
    return data


def write_new(output, data):
    with output.open("xb") as stream:
        try:
            stream.write(data)
            stream.flush()
        except OSError:
            output.unlink(missing_ok=True)
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=catalog.ROOT,
                        help="trusted checkout or candidate containing public.pem")
    actions = parser.add_subparsers(dest="command", required=True)
    preview = actions.add_parser("preview", help="review changes without signing")
    preview.add_argument("--input", type=Path, required=True, help="directory of <id>.json files")
    preview.add_argument("--output", type=Path, help="optional new file for the proposed index")
    sign = actions.add_parser("build", help="create a signed candidate without changing the checkout")
    for name in ("input", "key", "output"):
        sign.add_argument("--" + name, type=Path, required=True)
    verify = actions.add_parser("verify", help="check a signed tree, optionally against a trusted base")
    verify.add_argument("--base", type=Path, help="previous trusted checkout root")
    verify.add_argument("--allow-unpublished", action="store_true",
                        help="allow absent comics/ before the first publication only")
    export = actions.add_parser("export", help="export signedComics for local import or an HTTPS feed")
    export.add_argument("--output", type=Path, required=True, help="new file")
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    report = []
    if args.command == "preview":
        result, report = prepare(load(root, allow_unpublished=True), args.input)
        if args.output:
            write_new(args.output, result.raw)
    elif args.command == "build":
        result, report = build(root, args.input, args.key, args.output)
    elif args.command == "export":
        result = load(root)
        write_new(args.output, bundle(result))
    else:
        base = load(args.base, allow_unpublished=True) if args.base else None
        if base:
            require(base.public == key_bytes(root), "pinned public key changed")
        result = load(root, args.allow_unpublished)
        if base:
            report = compare(base, result)
    for line in report:
        print(line)
    state = f"revision {result.revision}, {len(result.payloads)} comics" if result.raw else "unpublished"
    print(f"{args.command}: {state}, SPKI SHA-256 {digest(result.public)}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RecursionError, subprocess.CalledProcessError) as exc:
        sys.exit(f"comics error: {exc}")
