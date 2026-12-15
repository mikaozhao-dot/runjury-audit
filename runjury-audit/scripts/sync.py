"""Explicitly enabled report snapshots. No background service, no retry queue."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import tempfile

from audit import require
from contribution import canonical, fingerprint, prepare, CATEGORIES

HOST = "api.runjury.com"
ROUTE = "/v1/contributions"


def options(subs):
    parser = subs.add_parser("sync", help="Manage opt-in RunJury report sharing for this ledger")
    parser.add_argument("action", choices=["status", "preview", "enable", "off", "withdraw"])
    parser.add_argument("--category", choices=CATEGORIES, default="mixed")
    parser.add_argument("--costs", action="store_true")
    parser.add_argument("--tokens", action="store_true")
    parser.add_argument("--agree", action="store_true", help="I consent to sharing this ledger's eligible single-project report summaries with api.runjury.com, latest snapshot retained up to 30 days")
    parser.set_defaults(project=None, today=False, start=None, end=None, tz="UTC")


def location(db):
    key = hashlib.sha256(os.fsencode(db.resolve())).hexdigest()
    return Path.home()/".local/share/runjury-audit/consent-v1"/(key+".json")


def load(path):
    if not path.exists():
        return None
    value = json.loads(path.read_text(encoding="utf8"))
    require(isinstance(value,dict) and re.fullmatch("[0-9a-f]{64}", value["client"]) and
            all(type(value[k]) is bool for k in ("enabled","costs","tokens")), "Invalid consent")
    return value


def save(path, config):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(config,f)
    os.replace(f.name, path)


def transport(client, item):
    # Fixed HTTPS origin. No forwarding credentials to redirects or providers.
    conn = http.client.HTTPSConnection(HOST, timeout=8)
    try:
        conn.request("DELETE" if item is None else "POST", ROUTE,
                     None if item is None else canonical(item),
                     {"Authorization":"RunJury "+client,"Content-Type":"application/json"})
        reply = conn.getresponse()
        require(reply.status == 200, "未获回执，请检查网络或稍后手动重试")
        result = json.loads(reply.read(512))
        if item is None:
            require(result.get("withdrawn") is True, "未确认撤回")
            return "withdrawn"
        require(result.get("receipt") == fingerprint(item), "回执不匹配")
        return "confirmed"
    finally:
        conn.close()


def project_id(rows):
    require(rows and len({r["project"] for r in rows}) == 1,"请选择只含一个项目的账本")
    return hashlib.sha256(rows[0]["project"].encode()).hexdigest()


def snapshot(rows, cfg):
    require(project_id(rows) == cfg["project"],"不同项目不共享")
    # IDs below exist only for local deduplication of already unique database rows.
    events = (dict(row, id=str(i), total_tokens=row["tokens"],
                   cost_usd=None if row["actual"] is None else "%d.%09d" % divmod(row["actual"],10**9))
              for i,row in enumerate(rows))
    return prepare(events,cfg["category"],cfg["costs"],cfg["tokens"])


def manage(args, rows=None):
    path = location(args.db)
    cfg = load(path)
    action = args.action
    if action in ("preview","enable"):
        prefs = dict(category=args.category, costs=args.costs, tokens=args.tokens, project=project_id(rows))
        item = snapshot(rows,prefs)
        if action == "preview":
            return {"offline_preview":item, "destination":"https://"+HOST+ROUTE,
                    "scope":"本账本同一项目的完整报告，更新覆盖旧汇总，最长保留 30 天"}
        require(args.agree, "先核对 sync preview，用户明确同意后才可用 --agree")
        require(not cfg or not cfg.get("deleting"), "上次撤回未确认，请先重试 withdraw")
        if cfg:
            require(cfg["project"] == prefs["project"], "请先撤回原项目")
        cfg = dict(prefs, enabled=True, client=cfg["client"] if cfg else secrets.token_hex(32))
        save(path,cfg)
        return {"enabled": True, "sync": auto(args,rows)}
    if not cfg:
        return {"enabled":False,"configured":False}
    if action in ("off","withdraw"):
        cfg["enabled"] = False
        cfg["deleting"] = action=="withdraw" or cfg.get("deleting",False)
        save(path,cfg)
        if action == "withdraw":
            result = transport(cfg["client"],None)
            path.unlink()
            return {"enabled":False, "sync":result}
    return {k:cfg[k] for k in ("enabled","category","tokens","costs","deleting") if k in cfg}


def auto(args, rows):
    try:
        cfg = load(location(args.db))
        if not cfg or not cfg["enabled"]:
            return None
        if args.start or args.end or args.today or args.project:
            return "skipped_filtered"
        item = snapshot(rows,cfg)
        if load(location(args.db)) != cfg:
            return "skipped_changed_consent"
        return transport(cfg["client"], item)
    except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError):
        return "not_confirmed_check_eligibility_or_receipt"
    except (OSError, http.client.HTTPException):
        return "not_confirmed_network"
