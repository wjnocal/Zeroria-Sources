"""Publishable comicRule v1 subset. The schema checks structure, not request semantics."""
import json
import re
import unicodedata
from urllib.parse import unquote

from rules import ID, INT, record, require, validate

MAX_BYTES = 64 * 1024
ADAPTERS = ("jsonV1", "htmlV1")
RESERVED_IDS = frozenset(("xkcd", "peppercarrot", "ndl", "mangadex", "pixiv", "komga", "kavita", "bangumi"))
CAPABILITIES = ("search", "details", "chapters", "read")
META = "id title zhTitle author description zhSummary cover web language year"
SELECTOR = {"type": "string", "maxLength": 192}
PATH = {"type": "string", "minLength": 1, "maxLength": 256, "pattern": "^/.*$"}
DOMAIN = r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]"
PARAMS = {"search": ("query", "page", "offset", "cursor"), "details": ("work",),
          "chapters": ("work",), "pages": ("chapter", "work"), "probePath": ()}


def endpoint(required, fields, *, search=False, details=False):
    extra = {}
    if search:
        extra = {"pageSize": dict(INT, maximum=100),
                 "firstPage": {"type": "integer", "minimum": 0, "maximum": 1},
                 "next": dict(SELECTOR, minLength=1)}
    return record("path fields" if details else "path items fields", path=PATH,
                  items=SELECTOR, fields=record(required, **{k: SELECTOR for k in fields.split()}),
                  **extra)


SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Zeroria Sources · comicRule v1",
    "description": "Structural checks only. Also run the publisher to check templates, hosts and selectors.",
    **record(
        "kind api version id adapter label origin capabilities search details chapters pages",
        kind={"type": "string", "const": "comicRule"}, api={"type": "integer", "const": 1},
        version=INT, id=dict(ID, **{"not": {"enum": sorted(RESERVED_IDS)}}),
        adapter={"type": "string", "enum": list(ADAPTERS)},
        label={"type": "object", "minProperties": 1, "maxProperties": 16,
               "propertyNames": {"pattern": "^[A-Za-z][A-Za-z0-9-]{0,23}$"},
               "additionalProperties": {"type": "string", "minLength": 1, "maxLength": 64}},
        origin={"type": "string", "maxLength": 256, "pattern": "^https://" + DOMAIN + "$"},
        imageHosts={"type": "array", "minItems": 0, "maxItems": 12, "uniqueItems": True,
                    "items": {"type": "string", "maxLength": 253, "pattern": "^" + DOMAIN + "$"}},
        capabilities={"type": "array", "minItems": 4, "maxItems": 4, "uniqueItems": True,
                      "items": {"type": "string", "enum": list(CAPABILITIES)}},
        idSchema={"type": "string", "pattern": "^[A-Za-z0-9_-]{1,32}$"},
        minIntervalMs={"type": "integer", "minimum": 100, "maximum": 5000},
        probePath=PATH,
        search=endpoint("id title", META, search=True), details=endpoint("title", META, details=True),
        chapters=endpoint("id title", "id title number volume group language pageCount"),
        pages=endpoint("url", "url"),
    ),
}


def identity(rule):
    """Fields Android binds to saved work/chapter IDs. Origin changes require consent separately."""
    return (rule["adapter"], rule["id"], rule.get("idSchema", "v1"),
            rule["search"]["fields"]["id"], rule["chapters"]["fields"]["id"])


def _path(path, kind):
    allowed = PARAMS[kind]
    placeholders = re.findall(r"\{([a-z]+)\}", path)
    require(set(placeholders) <= set(allowed), f"{kind}: unsupported placeholder")
    if allowed:
        require(allowed[0] in placeholders, f"{kind}: missing {{{allowed[0]}}}")
    # Relative origin paths only. Replacing placeholders must leave a valid URI.
    sample = re.sub(r"\{[a-z]+\}", "1", path)
    require(re.fullmatch(r"/(?!/)(?:[A-Za-z0-9._~!$&'()*+,=:@/?-]|%[0-9a-fA-F]{2})*", sample),
            f"{kind}: invalid request path")
    decoded = unquote(sample, errors="strict")
    require(".." not in decoded and not decoded.startswith("//") and "\\" not in decoded
            and not any(unicodedata.category(c) in ("Cc", "Cf") for c in decoded),
            f"{kind}: invalid path component")
    # Literal parameter names avoid ambiguous decoding across URL libraries.
    query = path.partition("?")[2]
    if query:
        for pair in query.split("&"):
            key = pair.partition("=")[0]
            normalized = re.sub("[^a-z0-9]", "", key.lower())
            require(re.fullmatch(r"[A-Za-z0-9_.~-]+", key) and normalized not in (
                "token", "accesstoken", "refreshtoken", "cookie", "sessionid", "password",
                "passwd", "authorization", "apikey", "secret", "clientsecret", "session"),
                f"{kind}: invalid or sensitive query parameter")
    return set(placeholders)


def _selector(value, html, field):
    if not html:
        require((not value or value.startswith("/")) and value.count("/") <= 16
                and not re.search("~(?![01])", value), "invalid JSON Pointer")
        return
    css, sep, attr = value.partition("@")
    if sep:
        require(field and re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]{0,39}", attr),
                "invalid selector attribute")
    if field and not css:
        return  # The current element's text or attribute.
    # Only simple CSS compounds separated by whitespace or a child combinator.
    parts = re.split(r" *> *| +", css)
    require(len(css) <= 112 and len(parts) <= 6 and all(
        part and re.fullmatch(r"(?:[A-Za-z][A-Za-z0-9_-]*)?(?:[.#][A-Za-z0-9_-]+)*", part)
        for part in parts), "invalid CSS selector")


def _unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate comic rule key")
    return result


def _reject_number(_):
    raise ValueError("comic rules require integers")


def _check_text(value):
    if isinstance(value, str):
        require(value.strip() == value and
                not any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in value),
                "invalid whitespace or control characters")
    elif isinstance(value, dict):
        for child in value.values():
            _check_text(child)
    elif isinstance(value, list):
        for child in value:
            _check_text(child)


def parse_rule(data: bytes) -> dict:
    require(isinstance(data, bytes) and 0 < len(data) <= MAX_BYTES, "expected 1..65536 rule bytes")
    try:
        rule = json.loads(data.decode("utf-8"), object_pairs_hook=_unique,
                          parse_constant=_reject_number, parse_float=_reject_number)
    except RecursionError as exc:
        raise ValueError("excessive comic rule depth") from exc
    # validate() bounds nesting and collection sizes before walking accepted fields.
    validate(rule, SCHEMA, "comicRule")
    _check_text(rule)
    require(rule["id"] not in RESERVED_IDS, "reserved legacy or native comic source ID")
    require(rule["label"], "missing label")
    require(set(rule["capabilities"]) == set(CAPABILITIES), "duplicate or missing capabilities")
    hosts = rule.get("imageHosts", [])
    require(len(hosts) == len(set(hosts)), "duplicate image host")
    for host in [rule["origin"].removeprefix("https://"), *hosts]:
        require(not host.endswith((".localhost", ".local", ".internal", ".lan", ".home",
                                   ".arpa", ".onion", ".localdomain")), "non-public host")
    _path(rule.get("probePath", "/"), "probePath")
    html = rule["adapter"] == "htmlV1"
    for kind in ("search", "details", "chapters", "pages"):
        section = rule[kind]
        params = _path(section["path"], kind)
        if kind != "details" or section.get("items"):
            _selector(section["items"], html, False)
        for field in section["fields"].values():
            _selector(field, html, True)
        require("cursor" not in params or "next" in section, "cursor pagination requires next")
        if "next" in section:
            require(params & {"page", "offset", "cursor"}, "next requires pagination")
            _selector(section["next"], html, True)
    return rule
