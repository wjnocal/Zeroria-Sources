#!/usr/bin/env python3
"""Verify a local catalog and export a common offline client bundle."""
import argparse
import base64
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

import catalog
from rules import MAX_API


def extract_rules(root, entries, max_api=MAX_API):
    catalog.require(type(max_api) is int and 1 <= max_api <= MAX_API, "unsupported client API")
    rules = []
    for entry in entries:
        source = entry["id"]
        catalog.require(1 <= entry["api"] <= max_api, f"{source}: unsupported rule API {entry['api']}")
        raw = catalog.read(root / "novels" / (source + ".json"), 65536)
        # Hash these exact bytes again in case the checkout changed after validation.
        catalog.require(sha256(raw).hexdigest() == entry["sha256"],
                        f"{source}: digest mismatch during export")
        rules.append(catalog.parse(raw)["rule"])
    return rules


def export(root, destination, max_api=MAX_API):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"destination already exists: {destination}")
    raw = catalog.read(root / "index.json", 131072)
    signed = catalog.read(root / "index.sig", 4096)
    public = catalog.read(root / "public.pem", 8192)
    catalog.verify(root, raw, base64.b64decode(signed.rstrip(b"\n"), validate=True))
    catalog.require(public == catalog.read(root / "public.pem", 8192), "verification key changed")
    der = base64.b64decode(b"".join(public.splitlines()[1:-1]), validate=True)
    fingerprint = sha256(der).hexdigest()
    catalog.require(raw == catalog.check_content(root), "index changed during export")
    index = catalog.index(raw)
    # Never filter the signed manifest or strip fields for an older client.
    rules = extract_rules(root, index["novels"], max_api)
    files = {"source_versions.json": raw, "source_versions.sig": signed,
             "online_sources.json": catalog.encode(rules)}
    destination.mkdir(parents=True, exist_ok=False)
    created = []
    try:
        for name, data in files.items():
            path = destination / name
            with path.open("xb") as output:
                created.append(path)
                output.write(data)
    except OSError:
        for path in created:
            path.unlink(missing_ok=True)
        destination.rmdir()
        raise
    print(f"Revision {index['revision']}, {len(rules)} novels, exported to {destination}")
    print(f"Compare with the client trust anchor (SHA-256 of SPKI DER): {fingerprint}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", metavar="OUTPUT_DIRECTORY", type=Path)
    parser.add_argument("--max-api", type=int, choices=range(1, MAX_API + 1), default=MAX_API,
                        help="highest rule API supported by the target client (default: %(default)s)")
    args = parser.parse_args()
    try:
        export(catalog.ROOT, args.output_directory, args.max_api)
    except (ValueError, OSError, RecursionError, subprocess.CalledProcessError) as exc:
        sys.exit(f"bundle error: {exc}")
