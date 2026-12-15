"""Pair two routes on a single task suite. All comparisons stay on device."""
from collections import defaultdict
from decimal import Decimal
from statistics import median


def paired(records, normalize, stats, require):
    seen, routes, projects = set(), defaultdict(dict), set()
    for row in records:
        key, event = normalize(row)
        task = row.get("task_id")
        require(isinstance(task, str) and bool(task.strip()), "Missing task_id")
        require(key not in seen, "Duplicate request ID")
        seen.add(key)
        projects.add(event["project"])
        route = (event["provider"], event["model"])
        require(task not in routes[route] and not event["retry"],
                "One attempt per task and route required. Use report for retries.")
        routes[route][task] = event
    require(len(projects) == 1 and len(routes) == 2, "Expected one project and two routes")
    left, right = routes.values()
    require(left.keys() == right.keys(), "Different task sets. No unmatched rows dropped.")
    summary = []
    for (provider, model), tasks in routes.items():
        data = stats(list(tasks.values()))
        times = [e["ms"] for e in tasks.values()]
        summary.append(dict(provider=provider, model=model,
                            median_ms=median(times) if None not in times else None, **data))
    valid = [k for k in left if all(r[k]["outcome"] == "accepted"
                                  and r[k]["ms"] is not None for r in (left, right))]
    wins = [sum(a[k]["ms"] < b[k]["ms"] for k in valid)
            for a, b in [(left, right), (right, left)]]
    return dict(pairs=len(left), routes=summary, timed_both_accepted=len(valid),
                faster_counts=wins, ties=len(valid)-sum(wins))


def tier(args, require):
    """Flat rates for all tokens in a request, no prompt caching discounts."""
    values = [args.input, args.output, args.threshold]
    require(all(0 <= v <= 10**12 for v in values), "Invalid token counts")
    rates = [Decimal(s) for s in [args.input_rate, args.output_rate, args.multiplier]]
    require(all(v.is_finite() and 0 <= v <= 10**6 for v in rates) and rates[2] >= 1,
            "Invalid rate or multiplier")
    base = (rates[0]*args.input + rates[1]*args.output)/10**6
    high = args.input > args.threshold
    return dict(crossed=high, headroom_tokens=args.threshold-args.input,
                estimated_usd=format(base*(rates[2] if high else 1), "f"),
                extra_usd=format(base*(rates[2]-1) if high else Decimal(0), "f"))
