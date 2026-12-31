#!/usr/bin/env python3
"""Read go-novel-dl Git objects. Never compile, import or run the upstream project."""
from pathlib import Path
import re
import subprocess
import sys

from upstream import git, label

BASE = "262264c7c66938aa682c656f0ea779a6e8dba53b"
REPO = "https://github.com/guohuiyuan/go-novel-dl"
SITE = "internal/site"
MAX_BYTES = 512 * 1024
MAX_ROWS = 256

# Only the two literal tables in registry.go and defaults.go are supported.
# Keep comments and strings atomic so examples and disabled sites cannot match.
TOKEN = re.compile(
    r'//[^\n]*|/\*.*?\*/|`[^`]*`|"(?:\\.|[^"\\])*"|'
    r"'(?:\\.|[^'\\])*'|\w+|\S", re.DOTALL)
KEY = re.compile(r"[a-z0-9_][a-z0-9_-]{0,63}")
HOST = re.compile(r"[A-Za-z0-9.-]{1,253}")


def require(ok):
    if not ok:
        raise ValueError("Unsupported go-novel-dl registration or default list")


def declaration(source, prefix):
    """Return tokens following exactly one known declaration prefix."""
    tokens = [x for x in TOKEN.findall(source) if not x.startswith(("//", "/*"))]
    pattern = TOKEN.findall(prefix)
    starts = [i for i, t in enumerate(tokens)
              if t == pattern[0] and tokens[i:i + len(pattern)] == pattern]
    require(len(starts) == 1)
    return iter(tokens[starts[0] + len(pattern):])


def literal(token, pattern):
    require(token and token[0] in ('"', '`') and pattern.fullmatch(token[1:-1]))
    return token[1:-1]


def literal_list(tokens, pattern):
    items = []
    while True:
        token = next(tokens, None)
        if token == "}":
            break
        items.append(literal(token, pattern))
        separator = next(tokens, None)
        if separator == "}":
            break
        require(separator == ",")
    require(len(set(items)) == len(items))
    return items


def registry(source):
    tokens = declaration(source, "func NewDefaultRegistry() *Registry { registry := NewRegistry()")
    sites = {}
    while True:
        receiver = next(tokens, None)
        if receiver == "return":
            require(next(tokens, None) == "registry" and next(tokens, None) == "}")
            break
        require(receiver == "registry" and next(tokens, None) == ".")
        method = next(tokens, None)
        require(method in ("Register", "RegisterWithHosts") and next(tokens, None) == "(")
        key = literal(next(tokens, None), KEY)
        require(key not in sites and next(tokens, None) == ",")
        hosts = []
        if method == "RegisterWithHosts":
            start = next(tokens, None)
            if start != "nil":
                require(start == "[" and [next(tokens, None) for _ in range(3)] == ["]", "string", "{"])
                hosts = literal_list(tokens, HOST)
            require(next(tokens, None) == ",")
        sites[key] = frozenset(hosts)
        # Skip the factory expression, including nested calls.
        depth = 1
        while depth:
            token = next(tokens, None)
            require(token is not None)
            depth += (token == "(") - (token == ")")
    require(sites)
    return sites


def snapshot(repo, revision):
    def source(file):
        ref = f"{revision}:{SITE}/{file}"
        require(int(git(repo, "cat-file", "-s", ref)) <= MAX_BYTES)
        return git(repo, "cat-file", "blob", ref).decode("utf-8")

    sites = registry(source("registry.go"))
    tokens = declaration(source("defaults.go"), "var defaultAvailableSiteKeys = []string{")
    defaults = literal_list(tokens, KEY)
    require(set(defaults) <= sites.keys())
    return sites, defaults


def table_changes(before, after):
    old, prior = before
    new, current = after
    for key in sorted(new.keys() - old.keys()):
        yield f"- 新增注册　{key}"
    for key in sorted(old.keys() - new.keys()):
        yield f"- 取消注册　{key}"
    for key in sorted(old.keys() & new.keys()):
        if old[key] != new[key]:
            yield f"- 注册域名变化　{key}"
    for key in sorted(set(current) - set(prior)):
        yield f"- 加入默认列表　{key}"
    for key in sorted(set(prior) - set(current)):
        yield f"- 移出默认列表　{key}"
    if set(prior) == set(current) and prior != current:
        yield "- 默认列表顺序调整"


def file_changes(repo, base, head):
    # Include shared helpers, embedded resources and tests. File names do not
    # correspond one-to-one to site keys, so do not infer changes by stem.
    raw = git(repo, "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
              "--name-status", "-z", base, head, "--", SITE)
    parts = raw.split(b"\0")[:-1]
    status = {b"A": "新增", b"D": "删除", b"M": "修改", b"T": "类型变化"}
    for kind, path in zip(parts[::2], parts[1::2]):
        name = path.decode("utf-8", "replace").split("/", 2)[-1]
        safe_name = "/".join(label(segment) for segment in name.split("/"))[:128]
        yield f"- {status.get(kind, '修改')}　`{safe_name}`"


def display(rows, fallback):
    if not rows:
        print(fallback)
    else:
        print("\n".join(rows[:MAX_ROWS]))
        if len(rows) > MAX_ROWS:
            print(f"- 另有 {len(rows) - MAX_ROWS} 项，详见提交对比。")


def main(repo):
    print("## go-novel-dl 上游检查\n")
    try:
        head = git(repo, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
        require(re.fullmatch("[a-f0-9]{40}", head))
        print(f"[对比 {BASE[:7]} 与 {head[:7]}]({REPO}/compare/{BASE}...{head})\n")
        git(repo, "merge-base", "--is-ancestor", BASE, head)
        count = int(git(repo, "rev-list", "--count", f"{BASE}..{head}"))
        print(f"上游新增 {count} 次提交。\n")
        files = list(file_changes(repo, BASE, head))
        print(f"### 适配目录变更（{len(files)}）\n")
        display(files, "适配目录未变。")
        before = snapshot(repo, BASE)
        after = before if BASE == head else snapshot(repo, head)
    except (ValueError, subprocess.SubprocessError):
        print("\n无法核对基准、注册表或默认列表，请人工检查提交历史和上游源码结构。")
        return 1
    print(f"\n### 注册站点 {len(before[0])} → {len(after[0])}，默认列表 {len(before[1])} → {len(after[1])}\n")
    display(list(table_changes(before, after)), "注册表与默认列表未变。")
    print("\n注册状态不代表站点可用。未访问小说网站、导入规则或签名。")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).resolve()))
