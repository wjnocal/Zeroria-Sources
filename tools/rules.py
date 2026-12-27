"""Source format 1. Declarative layout shared by validation and the two JSON schemas."""
import re
from urllib.parse import urlsplit

MAX_API = 2
INT = {"type": "integer", "minimum": 1, "maximum": 2147483647}
ID = {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,47}$"}
NAME = {"type": "string", "minLength": 1, "maxLength": 80}
BOOL = {"type": "boolean"}
SELECTOR = {"type": "string", "maxLength": 512}
URL = {"type": "string", "minLength": 1, "maxLength": 2048}
REGEX = {"type": "string", "maxLength": 2048}
TIMEOUT = {"type": "integer", "minimum": 1000, "maximum": 120000}
INTERVAL = {"type": "integer", "minimum": 0, "maximum": 60000}
HASH = {"type": "string", "pattern": "^[0-9a-f]{64}$"}


def record(required, **properties):
    return {"type": "object", "additionalProperties": False,
            "required": required.split(), "properties": properties}


INDEX = record("schema revision novels", schema={"type": "integer", "const": 1},
               revision=INT, novels={
                   "type": "array", "minItems": 1, "maxItems": 128,
                   "items": record("id name version api sha256",
                                   id=ID, name=NAME, version=INT, api=INT, sha256=HASH)
               })
METADATA = dict(bookName=SELECTOR, author=SELECTOR, category=SELECTOR,
                latestChapter=SELECTOR, lastUpdateTime=SELECTOR, status=SELECTOR,
                timeoutMillis=TIMEOUT)
SEARCH = record("", disabled=BOOL, stripTitlePrefix=BOOL, minIntervalMillis=INTERVAL,
                url=URL, method={"type": "string", "enum": ["get", "post"]},
                data={"type": "object", "maxProperties": 24,
                      "propertyNames": {"pattern": "^[a-zA-Z0-9_.-]{1,64}$"},
                      "additionalProperties": SELECTOR},
                result=SELECTOR, nextPage=SELECTOR,
                cookies={"type": "string", "const": "waf_sc=''; HMACCOUNT=''"},
                **METADATA)
BOOK = record("", url=REGEX, intro=SELECTOR, **METADATA)
TOC = record("item", item=dict(SELECTOR, minLength=1), list=SELECTOR, url=URL, baseUri=URL,
             nextPage=SELECTOR, isDesc=BOOL, timeoutMillis=TIMEOUT)
CHAPTER = record("content", content=dict(SELECTOR, minLength=1), title=SELECTOR,
                 paragraphTagClosed=BOOL, filterTxt=REGEX, filterTag=SELECTOR,
                 sameChapterOnly=BOOL, nextPage=SELECTOR, nextChapterLink=REGEX,
                 nextPageInJs={"type": "string", "enum": [
                     "keyboardRight",
                     '//*[@id="readbg"]/script[4]@js:r=r.match(/nextpage = "(.*?)"/)[1]'
                 ]}, timeoutMillis=TIMEOUT)
CRAWL = record("", timeoutMillis=TIMEOUT, minIntervalMillis=INTERVAL, maxIntervalMillis=INTERVAL,
               maxRetries={"type": "integer", "minimum": 0, "maximum": 5},
               concurrency={"type": "integer", "minimum": 1, "maximum": 5})
RULE = record("id name baseUrl search toc chapter", id=ID, name=NAME, baseUrl=URL,
              browserProfile={"type": "string", "enum": ["mobile", "desktop"]},
              enabled=BOOL, defaultSelected=BOOL, mayRequireVerification=BOOL, needProxy=BOOL,
              comment={"type": "string", "maxLength": 1024},
              search=SEARCH, book=BOOK, toc=TOC, chapter=CHAPTER, crawl=CRAWL)
# Index entries can advertise a newer API. Catalog publishers must understand
# each rule they actually package, including its version-dependent fields.
NOVEL = record("version api rule", version=INT, api=dict(INT, maximum=MAX_API), rule=RULE)
NOVEL["if"] = {"properties": {"api": {"const": 1}}}
NOVEL["then"] = {"properties": {"rule": {"properties": {"browserProfile": False}}}}
NOVEL["else"] = {"properties": {"rule": {"properties": {"id": {"not": {"const": "fanqie"}}}}}}


def schemas():
    for name, layout in (("index", INDEX), ("novel", NOVEL)):
        yield name + ".schema.json", {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "title": "Zeroria Sources · " + name + " v1",
            **layout,
        }


def require(condition, error):
    if not condition:
        raise ValueError(error)


def validate(value, schema, path):
    """Validate our fixed vocabulary. Schemas from a submitted catalog are never executed."""
    kind = schema["type"]
    require(type(value) is {"integer": int, "array": list, "object": dict,
                           "boolean": bool, "string": str}[kind], f"{path}: expected {kind}")
    if "enum" in schema:
        require(value in schema["enum"], f"{path}: unsupported value")
    if "const" in schema:
        require(value == schema["const"], f"{path}: invalid constant")
    if kind == "integer":
        require(schema.get("minimum", value) <= value <= schema.get("maximum", value),
                f"{path}: out of range")
    elif kind == "string":
        size = len(value.encode("utf-16-le")) // 2
        require(schema.get("minLength", 0) <= size <= schema.get("maxLength", size),
                f"{path}: invalid UTF-16 length")
        require(all(ord(ch) >= 32 for ch in value), f"{path}: control character")
        if "pattern" in schema:
            require(re.fullmatch(schema["pattern"], value), f"{path}: invalid format")
    elif kind == "array":
        require(schema["minItems"] <= len(value) <= schema["maxItems"], f"{path}: invalid count")
        for i, element in enumerate(value):
            validate(element, schema["items"], f"{path}[{i}]")
    elif kind == "object":
        require(len(value) <= schema.get("maxProperties", len(value)), f"{path}: too many keys")
        for key in schema.get("required", []):
            require(key in value, f"{path}: missing {key}")
        for key, element in value.items():
            child = schema.get("properties", {}).get(key, schema["additionalProperties"])
            require(child, f"{path}: unrecognised field {key!r}")
            if "propertyNames" in schema:
                require(re.fullmatch(schema["propertyNames"]["pattern"], key), f"{path}: invalid key")
            validate(element, child, f"{path}.{key}")
        # Mirror the single conditional in the generated rule schema.
        if schema is NOVEL:
            rule = value["rule"]
            if value["api"] == 1:
                require("browserProfile" not in rule, f"{path}: browserProfile requires API 2")
            else:
                require(rule["id"] != "fanqie", f"{path}: fanqie is a built-in API 1 source")


CLEARTEXT = {
    "xbiqugu": "ibiqugu.net", "mcxs": "mcxs.la", "nines": "99wx.info",
    "xbiquwk": "xbiquwk.com", "ujxsw": "ujxsw.org", "yeudusk": "yeudusk.com",
    "xhytd": "xhytd.com", "dongtanxs": "dongtanxs.com",
}
EXCEPTIONS = {
    "tianxibook": "https://www.sososhu.com/?q=%s&site=xtxxs",
    "xiaoshuohu": "https://www.sososhu.com/?q=%s&site=xshbook",
    "fanqie": "https://novel.snssdk.com/api/novel/channel/homepage/search/search/v1/",
    "quanben5": "@js:quanben5-search",
}
FANQIE_SHA = "d9c797374d5001379d0d5ff72e83281f06e768fdc39b3bbbbc3b50a698aa39fe"


def origin(url, source):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    domain = host.removeprefix("www.")
    require(parsed.netloc == host and len(host) <= 253 and "." in domain
            and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                    for label in host.split("."))
            and re.fullmatch("[a-z]{2,63}", host.split(".")[-1])
            and not host.endswith((".local", ".localhost", ".internal", ".lan", ".home", ".arpa",
                                   ".test", ".invalid", ".example", ".onion", ".localdomain"))
            and not any(c.isspace() or c in "\\#" for c in url),
            f"{source}: expected public URL without credentials, custom port or fragment")
    require(parsed.scheme == "https" or
            (parsed.scheme == "http" and CLEARTEXT.get(source) == domain),
            f"{source}: unsupported URL scheme")
    return parsed.scheme, domain


def check_pattern(source, root, expr):
    # Check the declared host without ever executing the supplied regular expression.
    prefix, sep, tail = expr.partition("://")
    authority, slash, _ = tail.partition("/")
    host = authority.replace(r"\.", ".").removeprefix("(?:www.)?").removeprefix("www.")
    require(sep and slash and prefix in (root[0], "https?") and host == root[1],
            f"{source}: invalid URL pattern origin")
    try:
        return re.compile(expr).groups
    except (re.error, OverflowError) as exc:
        raise ValueError(f"{source}: invalid URL pattern") from exc


def check_rule(rule):
    source = rule["id"]
    require(rule["name"].strip() and rule["toc"]["item"].strip() and rule["chapter"]["content"].strip(),
            f"{source}: empty name, chapter list or body selector")
    base = rule["baseUrl"]
    require(re.fullmatch(r"https?://[^/?#]+/", base), f"{source}: baseUrl must be a root URL")
    root = origin(base, source)
    for protected in ("fanqienovel.com", "snssdk.com"):
        require(source == "fanqie" or not (root[1] == protected or root[1].endswith("." + protected)),
                f"{source}: reserved domain")
    book_url = rule.get("book", {}).get("url")
    groups = check_pattern(source, root, book_url) if book_url else 0
    if rule["chapter"].get("nextChapterLink"):
        check_pattern(source, root, rule["chapter"]["nextChapterLink"])
    search = rule["search"]
    query = search.get("url", "")
    if not search.get("disabled") and source != "fanqie":
        require(query and search.get("bookName", "").strip() and search.get("result", "").strip(),
                f"{source}: incomplete search rule")
        require(query == "@js:quanben5-search" or
                any("%s" in s for s in [query, *search.get("data", {}).values()]),
                f"{source}: missing search placeholder")
    require(search.get("method", "get") != "get" or not search.get("data"),
            f"{source}: unexpected GET form data")
    if query == EXCEPTIONS["quanben5"]:
        require(source == "quanben5" and root == ("https", "quanben5.com"),
                f"{source}: reserved search alias")
    if query and query != EXCEPTIONS.get(source):
        require(origin(query, source) == root, f"{source}: foreign search origin")
    require(not rule["toc"].get("list") or "baseUri" in rule["toc"], f"{source}: missing baseUri")
    for key in ("baseUri", "url"):
        if key in rule["toc"]:
            require(groups and rule["toc"][key].count("%s") == 1 and
                    rule["toc"][key].count("%") == 1, f"{source}: invalid toc template")
            require(origin(rule["toc"][key], source) == root, f"{source}: foreign toc origin")
    require("cookies" not in search or (source == "shuhaige" and root == ("https", "shuhaige.net")
            and search.get("method") == "post"), f"{source}: cookies forbidden")
    crawl = rule.get("crawl", {})
    require(crawl.get("maxIntervalMillis", 1200) >= crawl.get("minIntervalMillis", 500),
            f"{source}: reversed interval")
    script = re.compile(r"@(?:java|js)\s*:|(?:java|vb)script\s*:|<\s*script\b", re.I)
    for value in [rule["name"], rule.get("comment", ""), *search.get("data", {}).values()]:
        require(not script.search(value), f"{source}: unsupported instruction")
    for section in ("search", "book", "toc", "chapter"):
        for key, text in rule.get(section, {}).items():
            if not isinstance(text, str):
                continue
            if section == "chapter" and key == "nextPageInJs":
                continue  # Two exact, built-in identifiers are enumerated in the schema.
            if section == "chapter" and key == "content":
                text = re.sub(r"@java:(?:base64\.decode\(\)|writelnBase64)$", "", text)
                require(text.strip(), f"{source}: empty selector")
            if section == "search" and key == "url" and source == "quanben5" and text == EXCEPTIONS[source]:
                continue
            require(not script.search(text), f"{source}: unsupported instruction")
