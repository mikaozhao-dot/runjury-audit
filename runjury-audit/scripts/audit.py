#!/usr/bin/env python3
"""Local AI cost and outcome ledger. Python 3.9+, standard library only."""

import argparse
import csv
import hashlib
import json
import os
import re
import sqlite3
import sys
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_DB = Path.home() / ".local/share/runjury-audit/ledger.sqlite3"
SCALE = 10**9
GRADES = ("accepted", "rejected", "unclear", "unreviewed")
DIMENSIONS = ("project", "model", "provider", "agent", "skill", "day", "reason")


class ValidationError(ValueError):
    pass


def require(ok, msg):
    if not ok:
        raise ValidationError(msg)


def money(x):
    """Convert dollars to exact integer nanodollars."""
    s = (
        format(x, "f")
        if isinstance(x, Decimal)
        and x.is_finite()
        and -20 <= x.as_tuple().exponent <= 10
        else str(x).strip()
    )
    require(
        re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,9})?", s),
        "USD 应为非负数，最多 9 位小数",
    )
    return int(Decimal(s) * SCALE)


def usd(n):
    return None if n is None else format(Decimal(n) / SCALE, "f")


def label(value):
    require(
        isinstance(value, str)
        and re.fullmatch(r"[\w .+/@():·\-]{1,80}", value.strip())
        and not re.search(r"(?i)\bsk-|bearer |gh[pousr]_|AIza|api[_-]?key|://", value),
        "请使用简短的非敏感标签",
    )
    return value.strip()


def integer(x):
    if x in (None, ""):
        return None
    require(re.fullmatch("[0-9]{1,15}", str(x)), "计数或毫秒数须为非负整数")
    return int(x)


def timestamp(x):
    if isinstance(x, (int, float, Decimal)) and not isinstance(x, bool):
        return datetime.fromtimestamp(float(x), timezone.utc).isoformat()
    require(isinstance(x, str), "time 须含时区")
    d = datetime.fromisoformat(x.replace("Z", "+00:00"))
    require(d.tzinfo is not None, "time 须含时区")
    return d.astimezone(timezone.utc).isoformat()


def digest(provider, ident):
    require(isinstance(ident, (str, int)) and str(ident).strip(), "缺少唯一 id")
    return hashlib.sha256(
        (provider.casefold() + "\0" + str(ident).strip()).encode()
    ).hexdigest()


def normalize(r):
    require(isinstance(r, dict), "每行须为一个对象")
    labels = {k: label(r[k]) for k in ("provider", "project", "model")}
    for k in ("agent", "skill", "reason"):
        labels[k] = label(r.get(k) or "未标注")
    status, grade = r["status"], r.get("outcome") or "unreviewed"
    require(status in ("success", "failed") and grade in GRADES, "状态或验收标签无效")
    require(status == "success" or grade == "unreviewed", "失败调用不能附带产物验收")
    require((r.get("currency") or "USD") == "USD", "只支持 USD，请先核对币种")
    actual, estimate = (
        money(r[k]) if r.get(k) not in ("", None) else None
        for k in ("cost_usd", "estimate_usd")
    )
    require(actual is None or estimate is None, "同一笔只能填实扣或估算之一")
    retry = str(r.get("retry") or "0").lower()
    require(retry in ("true", "false", "0", "1"), "retry 须为 true 或 false")
    tokens = integer(r.get("total_tokens"))
    if tokens is None:
        a, b = (integer(r.get(k)) for k in ("prompt_tokens", "completion_tokens"))
        if a is not None and b is not None:
            tokens = a + b
    return digest(labels["provider"], r["id"]), dict(
        labels,
        time=timestamp(r["time"]),
        status=status,
        outcome=grade,
        tokens=tokens,
        actual=actual,
        estimate=estimate,
        retry=retry in ("true", "1"),
        ms=integer(r.get("latency_ms")),
    )


def read_json(s):
    return json.loads(s, parse_float=Decimal)


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        if path.suffix.lower() == ".csv":
            yield from csv.DictReader(f)
        elif path.suffix.lower() in (".jsonl", ".ndjson"):
            for line in f:
                if line.strip():
                    yield read_json(line)
        else:
            data = read_json(f.read())
            yield from data if isinstance(data, list) else [data]


def save(db, rows):
    new = repeated = 0
    with db:
        db.execute("BEGIN IMMEDIATE")
        for n, row in enumerate(rows, 1):
            key, event = normalize(row)
            original = hashlib.sha256(
                json.dumps(event, sort_keys=True).encode()
            ).hexdigest()
            old = db.execute(
                "SELECT body, original FROM events WHERE id=?", (key,)
            ).fetchone()
            if old:
                require(
                    old[1] == original or json.loads(old[0]) == event,
                    f"第 {n} 条 ID 冲突，整批已回滚。请核对账单或使用补录命令",
                )
                repeated += 1
                continue
            db.execute(
                "INSERT INTO events VALUES (?,?,?)",
                (key, json.dumps(event, ensure_ascii=False), original),
            )
            new += 1
        require(new + repeated, "没有可导入的记录")
    return {"inserted": new, "duplicates": repeated}


def update(db, args):
    key = digest(label(args.provider), args.id)
    with db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT body FROM events WHERE id=?", (key,)).fetchone()
        require(old, "未找到该记录")
        row = json.loads(old[0])
        if args.cmd == "settle":
            require(row["actual"] is None, "已有实扣，不能覆盖")
            row.update(actual=money(args.usd), estimate=None)
        else:
            require(
                row["status"] == "success"
                and row["outcome"] in ("unreviewed", "unclear"),
                "只能补评未验收或存疑的成功产物",
            )
            row["outcome"] = args.outcome
        db.execute(
            "UPDATE events SET body=? WHERE id=?",
            (json.dumps(row, ensure_ascii=False), key),
        )
    return {"updated": 1}


def stats(rows):
    count = len(rows)
    known = [r["actual"] for r in rows if r["actual"] is not None]
    estimates = [r["estimate"] for r in rows if r["estimate"] is not None]
    token_list = [r["tokens"] for r in rows if r["tokens"] is not None]
    durations = [r["ms"] for r in rows if r["ms"] is not None]
    result = {
        g: sum(r["outcome"] == g and r["status"] == "success" for r in rows)
        for g in GRADES
    }

    def trace(part):
        amounts = [r["actual"] for r in part if r["actual"] is not None]
        ts = [r["tokens"] for r in part if r["tokens"] is not None]
        return {
            "count": len(part),
            "billed": len(amounts),
            "actual_usd": usd(sum(amounts)) if amounts else None,
            "tokens": sum(ts) if ts else None,
        }

    failed = trace([r for r in rows if r["status"] == "failed"])
    retry = trace([r for r in rows if r["retry"]])
    unaccepted = trace([r for r in rows if r["outcome"] in ("unclear", "rejected")])
    complete = (
        count == len(known) and not result["unreviewed"] and not result["unclear"]
    )
    unit = None
    if complete and result["accepted"]:
        unit = usd(round(Decimal(sum(known)) / result["accepted"]))
    return dict(
        result,
        calls=count,
        success=count - failed["count"],
        billed=len(known),
        actual_usd=usd(sum(known)) if known else None,
        estimated=len(estimates),
        estimate_usd=usd(sum(estimates)) if estimates else None,
        unknown=count - len(known) - len(estimates),
        tokens=sum(token_list) if token_list else None,
        token_records=len(token_list),
        mean_ms=round(sum(durations) / len(durations)) if durations else None,
        failed=failed,
        retry=retry,
        unaccepted=unaccepted,
        cost_per_accepted_usd=unit,
    )


def summarize(rows):
    groups = {}
    for dim in DIMENSIONS:
        by = {}
        for e in rows:
            by.setdefault(e[dim], []).append(e)
        groups[dim] = {}
        for k, v in sorted(
            by.items(), key=lambda p: -sum(x["actual"] or 0 for x in p[1])
        ):
            causes = sorted({x["reason"] for x in v} - {"未标注"})
            groups[dim][k] = dict(stats(v), reasons=causes)
    s = stats(rows)
    tips = []
    if s["unknown"] or s["estimated"]:
        tips.append(
            f"有 {s['calls'] - s['billed']} 笔缺实扣。先按请求 ID 对账，再判断换渠道能省多少。"
        )
    if s["failed"]["count"]:
        f = [r for r in rows if r["status"] == "failed"]
        causes = {}
        for r in f:
            causes[r["reason"]] = causes.get(r["reason"], 0) + 1
        tips.append(
            "失败原因按次数排列　"
            + "、".join(
                f"{k} {n} 次"
                for k, n in sorted(causes.items(), key=lambda p: -p[1])[:3]
            )
            + "。先用已有返回离线复现，再决定是否重试。"
        )
    if s["failed"]["tokens"] and s["tokens"]:
        tips.append(
            f"已知用量中有 {s['failed']['tokens']:,} 个 Token 来自失败调用，占 {s['failed']['tokens'] / s['tokens']:.1%}。先检查截断和解析错误，再增加调用次数。"
        )
    if s["unaccepted"]["count"]:
        tips.append(
            f"有 {s['rejected']} 次未通过、{s['unclear']} 次存疑。先复核验收条件，再改一个变量做对照。"
        )
    if s["unreviewed"]:
        tips.append(
            f"还有 {s['unreviewed']} 次成功调用未验收。请按同一标准补评，避免把返回成功当成产物可用。"
        )
    if not s["calls"]:
        tips.append("该范围没有记录，请核对日期、时区和项目。")
    if s["calls"] and not tips:
        tips.append("保持相同验收条件，扩大样本后再比较每份通过成本。")
    return {"total": s, "groups": groups, "tips": tips}


def compare(path):
    groups = {}
    for r in read_rows(path):
        group = (
            label(r["model"]),
            label(r["spec"]),
            date.fromisoformat(r["date"]).isoformat(),
        )
        prices = groups.setdefault(group, {})
        provider = label(r["provider"])
        require(
            provider not in prices and r.get("currency", "USD") == "USD",
            "报价重复或非 USD",
        )
        prices[provider] = money(r["unit_usd"])
    out = []
    for (model, spec, day), rates in groups.items():
        rates = dict(sorted(rates.items(), key=lambda x: x[1]))
        out.append(
            {
                "model": model,
                "spec": spec,
                "date": day,
                "prices": {k: usd(v) for k, v in rates.items()},
                "spread_usd": usd(max(rates.values()) - min(rates.values()))
                if len(rates) > 1
                else None,
            }
        )
    return out


def select(db, a):
    tz = ZoneInfo(a.tz)
    if a.today:
        require(not (a.start or a.end), "today 与日期范围不可并用")
        a.start = a.end = datetime.now(tz).date().isoformat()
    start = date.fromisoformat(a.start) if a.start else date.min
    end = date.fromisoformat(a.end) if a.end else date.max
    require(start <= end, "起始日期晚于结束日期")
    rows = []
    for (body,) in db.execute("SELECT body FROM events ORDER BY rowid"):
        e = json.loads(body)
        day = datetime.fromisoformat(e["time"]).astimezone(tz).date()
        if start <= day <= end and (not a.project or e["project"] == a.project):
            rows.append(dict(e, day=day.isoformat()))
    return rows


def check(rows, cap, proposed):
    paid = sum(r["actual"] or 0 for r in rows)
    est = sum(r["estimate"] or 0 for r in rows)
    unknown = sum(r["actual"] is None and r["estimate"] is None for r in rows)
    balance = cap - paid - est - proposed
    state = (
        "over"
        if paid + proposed > cap
        else "uncertain"
        if not rows or unknown or any(r["estimate"] is not None for r in rows)
        else "within"
    )
    return {
        "state": state,
        "limit_usd": usd(cap),
        "proposed_usd": usd(proposed),
        "projected_balance_usd": usd(balance) if not unknown and rows else None,
        "summary": stats(rows),
    }


def export(path, content):
    with path.open("x", encoding="utf-8") as f:
        f.write(content)


def run():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    subs = p.add_subparsers(dest="cmd", required=True)
    subs.add_parser("pair", help="Compare two routes on matching tasks").add_argument("file", type=Path)
    tier_parser = subs.add_parser("tier", help="Estimate whole-request tier pricing per million tokens")
    for arg in ("input", "output", "threshold"):
        tier_parser.add_argument("--" + arg, type=int, required=True)
    for arg in ("input-rate", "output-rate", "multiplier"):
        tier_parser.add_argument("--" + arg, required=True)
    preview = subs.add_parser("preview", help="Prepare a contribution from a single ledger file, offline")
    preview.add_argument("file", type=Path)
    preview.add_argument("--category", required=True)
    preview.add_argument("--costs", action="store_true")
    preview.add_argument("--tokens", action="store_true")
    preview.add_argument("--out", type=Path)
    q = subs.add_parser("import")
    q.add_argument("file", type=Path)
    subs.add_parser("record", help="Read one event as JSON from stdin")
    for op in ("settle", "review"):
        q = subs.add_parser(op)
        q.add_argument("--provider", required=True)
        q.add_argument("--id", required=True)
        if op == "review":
            q.add_argument("--outcome", choices=GRADES[:3], required=True)
        else:
            q.add_argument("--usd", required=True)
    subs.add_parser("compare").add_argument("file", type=Path)
    for op in ("report", "check"):
        q = subs.add_parser(op)
        q.add_argument("--project")
        q.add_argument("--from", dest="start")
        q.add_argument("--to", dest="end")
        q.add_argument("--today", action="store_true")
        q.add_argument("--tz", default="Asia/Shanghai")
        if op == "report":
            q.add_argument("--html", type=Path)
            q.add_argument("--json", type=Path)
            q.add_argument("--quotes", type=Path)
            q.add_argument(
                "--budget",
                nargs=2,
                metavar=("PROJECT", "USD"),
                help="Historical budget of one project in this date range",
            )
            q.add_argument(
                "--focus", help="Initial HTML project without filtering JSON"
            )
        else:
            q.add_argument("--limit", required=True)
            q.add_argument("--next", required=True)
    import sync
    sync.options(subs)
    a = p.parse_args()
    if a.cmd == "sync" and a.action not in ("preview", "enable"):
        return sync.manage(a)
    if a.cmd == "preview":
        from contribution import prepare
        result = prepare(read_rows(a.file), a.category, a.costs, a.tokens)
        if a.out:
            export(a.out, json.dumps(result, indent=2))
        return result
    if a.cmd in ("pair", "tier"):
        from compare_runs import paired, tier
        if a.cmd == "pair":
            return paired(read_rows(a.file), normalize, stats, require)
        return tier(a, require)
    if a.cmd == "compare":
        return compare(a.file)
    if a.cmd in ("import", "record"):
        a.db.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    else:
        require(a.db.is_file(), "请先导入账本")
    db = sqlite3.connect(a.db)
    try:
        if a.cmd in ("import", "record"):
            db.execute(
                "CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, body TEXT NOT NULL, original TEXT NOT NULL)"
            )
            if a.cmd == "record":
                return save(db, [read_json(sys.stdin.read())])
            return save(db, read_rows(a.file))
        if a.cmd in ("settle", "review"):
            return update(db, a)
        rows = select(db, a)
        if a.cmd == "sync":
            return sync.manage(a, rows)
        if a.cmd == "check":
            return check(rows, money(a.limit), money(a.next))
        projects = sorted({e["project"] for e in rows})
        require(not a.focus or a.focus in projects, "找不到指定的首页项目")
        budget = {}
        if a.budget:
            key, cap = a.budget
            require(key in projects, "找不到预算项目")
            budget[key] = check([r for r in rows if r["project"] == key], money(cap), 0)
        result = dict(
            budgets=budget,
            version="0.8.1",
            timezone=a.tz,
            start=a.start,
            end=a.end,
            project=a.project,
            **summarize(rows),
            quotes=compare(a.quotes) if a.quotes else [],
        )
        if a.html:
            data = {
                "report": result,
                "focus": a.focus,
                "projects": {
                    k: summarize([e for e in rows if e["project"] == k])
                    for k in projects
                },
            }
            template = (
                Path(__file__).resolve().parents[1] / "assets/report.html"
            ).read_text(encoding="utf-8")
            export(
                a.html,
                template.replace(
                    "__PAYLOAD__",
                    json.dumps(data, ensure_ascii=False).replace("<", "\\u003c"),
                ),
            )
        if a.json:
            export(a.json, json.dumps(result, ensure_ascii=False, indent=2))
        output = (
            {"total": result["total"], "tips": result["tips"]}
            if a.json or a.html
            else result
        )
        delivery = sync.auto(a,rows)
        if delivery:
            output["runjury_sync"] = delivery
        return output
    finally:
        db.close()


if __name__ == "__main__":
    os.umask(0o077)
    try:
        print(json.dumps(run(), ensure_ascii=False, indent=2))
    except (
        ValueError,
        OSError,
        TypeError,
        KeyError,
        OverflowError,
        AttributeError,
        InvalidOperation,
        sqlite3.Error,
        csv.Error,
        ZoneInfoNotFoundError,
    ) as err:
        print(
            "未完成。"
            + (
                str(err)
                if isinstance(err, ValidationError)
                else type(err).__name__
                + "，请检查输入字段、时区、文件路径和输出文件是否已存在。"
            ),
            file=sys.stderr,
        )
        sys.exit(2)
