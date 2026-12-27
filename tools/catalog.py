#!/usr/bin/env python3
"""Prepare, sign and verify a Zeroria catalog. Python 3.9+, standard library + OpenSSL."""
import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from rules import FANQIE_SHA, ID, INDEX, NOVEL, check_rule, require, schemas, validate

ROOT = Path(__file__).resolve().parents[1]


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def read(file, limit):
    require(file.is_file() and not file.is_symlink(), f"{file.name}: expected regular file")
    with file.open("rb") as stream:
        data = stream.read(limit + 1)
    require(len(data) <= limit, f"{file.name}: too large")
    return data


def parse(data):
    def pairs(items):
        result = dict(items)
        require(len(result) == len(items), "duplicate JSON key")
        return result
    return json.loads(data.decode("utf-8"), object_pairs_hook=pairs)


def index(data):
    obj = parse(data)
    validate(obj, INDEX, "index")
    ids = set()
    for row in obj["novels"]:
        require(row["id"] not in ids and row["name"].strip(), "repeated id or empty name")
        ids.add(row["id"])
    return obj


def entries(root):
    directory = root / "novels"
    require(not directory.is_symlink(), "novels must not be a symlink")
    rows = {}
    for entry in sorted(directory.glob("*.json")):
        validate(entry.stem, ID, "filename")
        raw = read(entry, 65536)
        wrapper = parse(raw)
        validate(wrapper, NOVEL, entry.name)
        rule = wrapper["rule"]
        key = rule["id"]
        require(key == entry.stem, f"{entry.name}: id does not match filename")
        check_rule(rule)
        digest = sha256(raw).hexdigest()
        if key == "fanqie":
            require(digest == FANQIE_SHA, "fanqie is reserved for the built-in reader")
        rows[key] = dict(id=key, name=rule["name"], version=wrapper["version"],
                         api=wrapper["api"], sha256=digest)
    require("fanqie" in rows, "missing built-in fanqie entry")
    return rows


def changes(before, rows):
    previous = {r["id"]: r for r in before["novels"]}
    missing = previous.keys() - rows.keys()
    require(not missing, f"missing ids {sorted(missing)}; disable via enabled=false and bump version")
    changed = []
    for key, item in rows.items():
        old = previous.get(key)
        if old == item:
            continue
        if old:
            require(item["version"] > old["version"], f"{key}: increment rule version")
            require(item["api"] >= old["api"], f"{key}: api downgrade")
        changed.append((key, old["version"] if old else 0, item["version"]))
    return changed


def generate(root, previous, revision=None):
    rows = entries(root)
    diff = changes(previous, rows)
    for key, old, new in diff:
        print(f"{key}: v{old} -> v{new}")
    ordered = [rows.pop(r["id"]) for r in previous["novels"]]
    ordered.extend(rows.values())
    old = previous["revision"]
    if revision is None:
        revision = old + bool(diff)
    require(revision > old or (revision == old and not diff), "increment catalog revision")
    data = encode(dict(schema=1, revision=revision, novels=ordered))
    require(len(data) <= 131072, "catalog too large")
    index(data)
    return data


def check_content(root, base=None):
    raw = read(root / "index.json", 131072)
    current = index(raw)
    rows = entries(root)
    require({row["id"]: row for row in current["novels"]} == rows,
            "catalog does not match novels/*.json; run build")
    if base is not None:
        old = read(base, 131072)
        previous = index(old)
        changes(previous, rows)
        require(old == raw or current["revision"] > previous["revision"],
                "catalog changed without revision increase")
    for name, schema in schemas():
        require(parse(read(root / "schema" / name, 65536)) == schema,
                f"{name}: schema does not match publisher")
    return raw


def verify(root, raw, signature):
    public = root / "public.pem"
    require(read(public, 8192).startswith(b"-----BEGIN PUBLIC KEY-----"), "expected SPKI key")
    modulus = subprocess.check_output(["openssl", "rsa", "-pubin", "-in", str(public),
                                       "-noout", "-modulus"])
    require(int(modulus.decode().strip().split("=")[-1], 16).bit_length() >= 2048, "RSA key too small")
    with tempfile.TemporaryDirectory() as working:
        sig = Path(working) / "signature"
        sig.write_bytes(signature)
        subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(public),
                        "-signature", str(sig)], input=raw, check=True)


def sign(root, raw, key):
    key = key.expanduser().resolve(strict=True)
    require(root not in key.parents and key.is_file(), "keep the private key outside the repository")
    signature = subprocess.check_output(["openssl", "dgst", "-sha256", "-sign", str(key)], input=raw)
    verify(root, raw, signature)
    require(raw == check_content(root), "catalog changed during signing")
    atomic_write(root / "index.sig", base64.b64encode(signature) + b"\n")


def atomic_write(file, data):
    with tempfile.TemporaryDirectory(dir=file.parent) as temp:
        candidate = Path(temp) / "candidate"
        candidate.write_bytes(data)
        candidate.replace(file)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    actions = parser.add_subparsers(dest="command", required=True)
    build = actions.add_parser("build", help="generate index; automatically advance revision on changes")
    build.add_argument("--revision", type=int)
    preview = actions.add_parser("preview", help="check a proposed change without a private key")
    preview.add_argument("--base", type=Path, required=True)
    preview.add_argument("--output", type=Path, required=True)
    actions.add_parser("sign", help="sign the verified catalog locally").add_argument(
        "--key", type=Path, required=True)
    actions.add_parser("verify", help="verify all bytes and the detached signature").add_argument(
        "--base", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    catalog = root / "index.json"
    if args.command in ("build", "preview"):
        is_preview = args.command == "preview"
        base = args.base if is_preview else catalog
        previous = index(read(base, 131072)) if is_preview or base.exists() else {"revision": 0, "novels": []}
        raw = generate(root, previous, getattr(args, "revision", None))
        atomic_write(args.output if is_preview else catalog, raw)
    elif args.command == "sign":
        raw = check_content(root)
        sign(root, raw, args.key)
    else:
        raw = check_content(root, args.base)
        text = read(root / "index.sig", 4096).rstrip(b"\n")
        verify(root, raw, base64.b64decode(text, validate=True))
    parsed = index(raw)
    print(f"{args.command}: revision {parsed['revision']}, {len(parsed['novels'])} novels")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RecursionError, subprocess.CalledProcessError) as exc:
        sys.exit(f"catalog error: {exc}")
