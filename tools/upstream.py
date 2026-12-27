#!/usr/bin/env python3
"""Generate a read-only review report for upstream source and parser changes."""
import json
from pathlib import Path
import re
import subprocess
import sys

# Advance only after reviewing the changes and checking affected mobile adapters.
BASE = "88de8b63d350c53f47a6f26f6af98a8c8304caa7"
REPO = "https://github.com/freeok/so-novel"


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], timeout=60)


def load(repo, rev):
    result = {}
    directory = f"{rev}:bundle/rules"
    for name in git(repo, "ls-tree", "--name-only", "-z", directory).decode().split("\0"):
        if not name.endswith(".json"):
            continue
        if not re.fullmatch(r"[a-zA-Z0-9_-]+\.json", name):
            raise ValueError("Unsupported upstream filename")
        ref = f"{directory}/{name}"
        if int(git(repo, "cat-file", "-s", ref)) > 2_000_000:
            raise ValueError("Unexpected rule file size")
        for rule in json.loads(git(repo, "cat-file", "blob", ref)):
            key = rule["name"]
            if not isinstance(key, str) or key in result:
                raise ValueError("Unrecognised or duplicate source name. Review upstream manually.")
            result[key] = {"group": name, **rule}
    if not result:
        raise ValueError("No upstream sources found. Check repository layout.")
    return result


def label(value):
    # Do not expose raw markdown, workflow commands or snippets of code in CI.
    return re.sub(r"[^\w .-]", "_", value)[:80]


def changes(old, new):
    for name in sorted(set(old) | set(new)):
        if name not in old:
            yield f"- 新增　{label(name)}"
        elif name not in new:
            yield f"- 移除　{label(name)}"
        elif old[name] != new[name]:
            a, b = old[name], new[name]
            changed = [label(k) for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
            yield f"- 修改　{label(name)}　{'、'.join(changed)}"


def main(repo):
    head = git(repo, "rev-parse", "HEAD").decode().strip()
    if not re.fullmatch("[a-f0-9]{40}", head):
        raise ValueError("Unexpected upstream revision")
    print("## 上游变更检查")
    print(f"\n[对比 {BASE[:7]} 与 {head[:7]}]({REPO}/compare/{BASE}...{head})\n")
    before = load(repo, BASE)
    now = load(repo, head)
    print(f"规则数由 {len(before)} 变为 {len(now)}。\n")
    diff = list(changes(before, now))
    print("\n".join(diff) or "规则未变。")
    java = git(repo, "diff", "--no-ext-diff", "--no-textconv", "--name-only", "-z",
               BASE, head, "--", "src/main/java").decode().split("\0")
    if any(java):
        print("\n### 待审核的客户端代码\n")
        for file in sorted(filter(None, java)):
            print("- " + label(Path(file).name))
    print("\n本检查不写入规则、不签名，也不请求任何小说网站。请人工核对后再发布。")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
