"""Generate offline, signed test vectors for Android, iOS and HarmonyOS. Test key lasts one run."""
import argparse
from pathlib import Path
import subprocess
import tempfile

from test_comic_rules import sample_rule
import catalog
import comics


def generate_key(root, key):
    root.mkdir()
    subprocess.run(["openssl", "genrsa", "-out", str(key), "2048"],
                   check=True, stderr=subprocess.PIPE)
    key.chmod(0o600)
    subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout",
                    "-out", str(root / "public.pem")], check=True)


def responses(revision):
    """Inject by rule ID and exact request path. Even the images use reserved names."""
    query = "?q=%E6%B5%8B%E8%AF%95%20%26%3F%23&page="
    search = "/search" + query
    json_path = search if revision == 1 else "/v2" + search

    def body(**data):
        return catalog.encode(data).decode()

    return {
        "alpha": {
            json_path + "1": body(items=[dict(id="a1", title="第一部"), dict(id="b2", title="第二部")]),
            json_path + "2": body(items=[dict(id="d3", title="第三部")]),
            "/works/b2": body(title="第二部详情"),
            "/works/b2/chapters": body(chapters=[dict(id="c1", title="序章"), dict(id="c2", title="第二话")]),
            "/chapters/c2": body(pages=["https://images.example/p1", "/p2"]),
        },
        "beta": {
            search + "1": ("<article class='item' data-id='a1'><h1>第一部</h1></article>"
                           "<article class='item' data-id='b2'><h1>第二部</h1></article>"),
            search + "2": "<article class='item' data-id='d3'><h1>第三部</h1></article>",
            "/works/b2": "<h1>第二部详情</h1>",
            "/works/b2/chapters": "<ul><li data-id='c1'><a>序章</a></li><li data-id='c2'><a>第二话</a></li></ul>",
            "/chapters/c2": "<div class='pages'><img src='https://images.example/p1'><img src='/p2'></div>",
        },
    }


def generate(output):
    if output.exists() or output.is_symlink():
        raise FileExistsError("choose a new directory for the test vectors")
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory(dir=output.parent) as area:
        key, base = Path(tmp) / "test.pem", Path(tmp) / "empty"
        generate_key(base, key)
        staging = Path(area) / "vectors"
        staging.mkdir()
        changes = Path(tmp) / "inputs"
        changes.mkdir()
        beta = changes / "beta.json"
        html = sample_rule("htmlV1", "beta")
        html["search"]["pageSize"] = 2
        beta.write_bytes(catalog.encode(html))
        cases = []
        for revision, action in enumerate(("manual-new", "automatic-eligible", "manual-expanded"), 1):
            alpha = sample_rule("jsonV1", "alpha", revision)
            alpha["search"]["pageSize"] = 2
            if revision >= 2:
                alpha["search"]["path"] = "/v2/search?q={query}&page={page}"
            if revision == 3:
                alpha["imageHosts"].append("cdn.example")
            (changes / "alpha.json").write_bytes(catalog.encode(alpha))
            out = staging / f"v{revision}"
            signed, _ = comics.build(base, changes, key, out)
            (out / "bundle.json").write_bytes(comics.bundle(signed))
            (out / "responses.json").write_bytes(catalog.encode(responses(revision)))
            cases.append(dict(revision=revision, directory=out.name, alpha=action,
                              indexSha256=comics.digest(signed.raw),
                              rules={k: comics.digest(raw) for k, raw in signed.payloads.items()}))
            if revision == 1:
                beta.unlink()  # A partial update must preserve beta exactly.
            base = out
        manifest = dict(testOnly=True, spkiSha256=comics.digest(signed.public), cases=cases,
                        playback=dict(query="测试 &?#", searchPages=[["a1", "b2"], ["d3"]],
                                      work="b2", title="第二部详情", chapters=["c1", "c2"],
                                      chapter="c2", pages=["https://images.example/p1", "https://reader.example/p2"]))
        (staging / "expected.json").write_bytes(catalog.encode(manifest))
        staging.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new local directory outside your checkout")
    args = parser.parse_args()
    if catalog.ROOT in args.output.resolve().parents:
        parser.error("choose a path outside the repository")
    generate(args.output)
    print(f"Synthetic cases v1, v2, v3 written to {args.output}. Never publish these fixtures.")
