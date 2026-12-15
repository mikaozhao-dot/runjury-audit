"""Strict v1 summary format. No accounts, arbitrary strings or event identifiers."""
import hashlib
import json
from collections import defaultdict

from audit import normalize, require

MODELS = (
    "gpt-6.2-astra", "gpt-6.3-astra", "gpt-6.1-sol", "gpt-6-luna",
    "gpt-6.2-sol", "gpt-6-astra", "gpt-5.4", "gpt-5.5", "gpt-5.3-codex",
    "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5",
    "claude-opus-4-6", "claude-sonnet-4-6", "claude-haiku-4-5",
    "gemini-4-neon", "gemini-4-carbon", "other",
)
CATEGORIES = ("coding", "writing", "analysis", "video", "images", "automation", "mixed")
SOURCES = ("ledger", "codex", "claude", "manual")
COUNTS = ("calls", "accepted", "rejected", "pending", "failed", "retries")
MIN_GROUP = 5
VERSION = "runjury.summary.v1"
LIMIT = 32768


def unique(items):
    result = {}
    for key, value in items:
        require(key not in result, "Duplicate JSON field")
        result[key] = value
    return result


def parse(raw):
    require(0 < len(raw) <= LIMIT, "Invalid size")
    return validate(json.loads(raw.decode("utf-8"), object_pairs_hook=unique))


def validate(item):
    require(type(item) is dict and set(item) == {"schema", "category", "source", "groups"},
            "Unexpected fields")
    require(item["schema"] == VERSION and item["category"] in CATEGORIES
            and item["source"] in SOURCES, "Unsupported version, task or source")
    rows = item["groups"]
    require(type(rows) is list and 1 <= len(rows) <= len(MODELS), "Invalid group count")
    seen = set()
    extras = None
    for row in rows:
        require(type(row) is dict and set(row) >= {"model", *COUNTS}, "Invalid fields")
        opt = set(row) - {"model", *COUNTS}
        require(opt <= {"cost_nano_usd", "tokens"} and (extras is None or opt == extras),
                "Invalid optional fields")
        extras = opt
        model = row["model"]
        require(model in MODELS and model not in seen, "Unknown or repeated model")
        seen.add(model)
        for key in set(row) - {"model"}:
            cap = 1000000 if key in COUNTS else 9007199254740991
            require(type(row[key]) is int and 0 <= row[key] <= cap, "Invalid counter")
        require(row["calls"] >= MIN_GROUP and row["calls"] >= row["retries"]
                and row["calls"] == sum(row[k] for k in COUNTS[1:5]), "Inconsistent counts")
        if item["source"] in ("codex", "claude"):
            require("cost_nano_usd" not in row and row["pending"] == row["calls"] and not row["retries"],
                    "Usage records cannot attest to acceptance, retries or cost")
    return dict(item, groups=sorted(rows, key=lambda r: r["model"]))


def canonical(item):
    return json.dumps(validate(item), separators=(",", ":"), sort_keys=True).encode()


def fingerprint(item):
    return hashlib.sha256(canonical(item)).hexdigest()


def prepare(records, category, costs=False, tokens=False):
    grouped = defaultdict(list)
    seen = set()
    projects = set()
    for data in records:
        require(data.get("project") != "Astra-52" or data.get("provider") != "Gateway",
                "Bundled sample is for local use only")
        key, e = normalize(data)
        require(key not in seen, "Duplicate request")
        seen.add(key)
        projects.add(e["project"])
        model = e["model"].lower()
        grouped[model if model in MODELS else "other"].append(e)
    require(len(projects) == 1, "Select one project")
    result = []
    for model, events in grouped.items():
        if len(events) < MIN_GROUP:
            continue
        counts = dict.fromkeys(COUNTS, 0)
        for e in events:
            counts["calls"] += 1
            counts["retries"] += int(e["retry"])
            outcome = e["outcome"] if e["status"] == "success" else "failed"
            counts["pending" if outcome in ("unclear", "unreviewed") else outcome] += 1
        for include, field, dest in [(costs, "actual", "cost_nano_usd"), (tokens, "tokens", "tokens")]:
            if include:
                require(all(e[field] is not None for e in events), "Incomplete optional field")
                counts[dest] = sum(e[field] for e in events)
        result.append(dict(model=model, **counts))
    require(result, "No eligible model groups with 5+ events")
    return validate(dict(schema=VERSION, source="ledger", category=category, groups=result))
