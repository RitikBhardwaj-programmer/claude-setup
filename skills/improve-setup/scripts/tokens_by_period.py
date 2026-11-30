"""Token use from Claude Code session logs: compare a BEFORE and an AFTER period.

Reads ~/.claude/projects/*/*.jsonl and */*/subagents/*.jsonl (read-only, stdlib only). One API response is
counted once, although the log splits it over several lines and a forked session copies its parent's lines.

  sessions       sessions whose first main-thread response falls in the period
  context        input + cache-read + cache-write tokens of one response
  weighted       cost in input-token units: input 1, cache read 0.05, cache write 2, output 5 (Opus 5.5
                 price ratios with the 1-hour cache write). It is NOT money: models have different base
                 prices, so shares across models compare weighted tokens only.
  subagent       responses from subagent transcripts and sidechain lines; everything else is main

Usage:
  python3 tokens_by_period.py --before-end 2026-10-23 [--after-start 2026-10-25] [--since 2026-09-16]     (py -3 on Windows)
Limits: days are local time. The periods usually differ in length and in project mix, so compare the
per-response and per-session rows and the shares, not the totals.
"""
import argparse
import collections
import json

from quality_proxies import PERIODS, ROOT, local_day, period_args, periods  # same folder
from scan_sessions import order_parents_first

USAGE = {"input": "input_tokens", "cache_read": "cache_read_input_tokens",
         "cache_write": "cache_creation_input_tokens", "output": "output_tokens"}
WEIGHT = {"input": 1, "cache_read": 0.05, "cache_write": 2, "output": 5}
BIG, HUGE = 200_000, 400_000


def read_responses(root):
    """One dict per API response: session, local day, model, main or subagent, and the four token counts."""
    top, _ = order_parents_first(sorted(root.glob("*/*.jsonl")))   # a parent before its forks
    files = [(f, f.stem, False) for f in top]
    files += [(f, f.parent.parent.name, True) for f in sorted(root.glob("*/*/subagents/*.jsonl"))]
    out, seen = {}, set()
    for path, sid, is_sub in files:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"usage"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                m = d.get("message")
                if d.get("type") != "assistant" or not isinstance(m, dict) or not isinstance(m.get("usage"), dict):
                    continue
                uid = d.get("uuid")
                if uid:
                    if uid in seen:
                        continue                                    # copied by a fork: counted in the parent
                    seen.add(uid)
                if m.get("model") == "<synthetic>":
                    continue
                tok = {k: m["usage"].get(v) or 0 for k, v in USAGE.items()}
                key = (m["id"], d.get("requestId")) if m.get("id") else (path, uid, len(out))
                if key in out:      # later lines of the same response: early ones can hold a partial output count
                    for k, v in tok.items():
                        out[key][k] = max(out[key][k], v)
                    continue
                out[key] = {"sid": sid, "day": local_day(d.get("timestamp")), "model": m.get("model") or "?",
                            "side": is_sub or bool(d.get("isSidechain")), **tok}
    return list(out.values())


def cost(r):
    return sum(r[k] * w for k, w in WEIGHT.items())


def summarise(responses, period_of):
    """{period: counters} for BEFORE and AFTER."""
    first = {}                                              # session -> day of its first main-thread response
    for r in responses:
        if not r["side"] and r["day"] and r["day"] < first.get(r["sid"], "9999"):
            first[r["sid"]] = r["day"]
    out = {p: {"tok": collections.Counter(), "n": 0, "n_big": 0, "cost": 0.0, "cost_big": 0.0, "cost_huge": 0.0,
               "share": collections.Counter(), "sessions": 0} for p in PERIODS}
    for day in first.values():
        p = period_of(day)
        if p:
            out[p]["sessions"] += 1
    for r in responses:
        p = period_of(r["day"])
        if not p:
            continue
        s, c, ctx = out[p], cost(r), r["input"] + r["cache_read"] + r["cache_write"]
        s["n"] += 1
        s["tok"].update({k: r[k] for k in USAGE})
        s["cost"] += c
        s["share"][(r["model"], r["side"])] += c
        if ctx > BIG:
            s["n_big"] += 1
            s["cost_big"] += c
        if ctx > HUGE:
            s["cost_huge"] += c
    return out


def ratio(a, b):
    return a / b if b else None


def report(S):
    B, A = (S[p] for p in PERIODS)
    count, pct = lambda v: f"{v:,.0f}", lambda v: f"{100 * v:.1f}%"
    rows = [("sessions", lambda s: s["sessions"], count),
            ("responses", lambda s: s["n"], count),
            ("input tokens", lambda s: s["tok"]["input"], count),
            ("cache-read tokens", lambda s: s["tok"]["cache_read"], count),
            ("cache-write tokens", lambda s: s["tok"]["cache_write"], count),
            ("output tokens", lambda s: s["tok"]["output"], count),
            ("total tokens", lambda s: sum(s["tok"].values()), count),
            ("output tokens / response", lambda s: ratio(s["tok"]["output"], s["n"]), count),
            ("weighted cost", lambda s: s["cost"], count),
            ("weighted cost / response", lambda s: ratio(s["cost"], s["n"]), count),
            ("weighted cost / session", lambda s: ratio(s["cost"], s["sessions"]), count),
            ("responses over 200k context", lambda s: ratio(s["n_big"], s["n"]), pct),
            ("cost from context over 200k", lambda s: ratio(s["cost_big"], s["cost"]), pct),
            ("cost from context over 400k", lambda s: ratio(s["cost_huge"], s["cost"]), pct)]
    print(f"\n{'':30}{'BEFORE':>18}{'AFTER':>18}{'change':>9}")
    for name, get, fmt in rows:
        b, a = get(B), get(A)
        show = lambda v: "-" if v is None else fmt(v)
        if fmt is pct:      # a change between two shares is in percentage points
            change = "-" if a is None or b is None else f"{100 * (a - b):+.1f}pp"
        else:
            change = "-" if a is None or not b else f"{100 * (a - b) / b:+.0f}%"
        print(f"{name:30}{show(b):>18}{show(a):>18}{change:>9}")

    keys = sorted(set(B["share"]) | set(A["share"]), key=lambda k: -(B["share"][k] + A["share"][k]))
    print(f"\nWeighted cost share by model, main vs subagent\n{'':42}{'BEFORE':>12}{'AFTER':>12}")
    for k in keys:
        name = f"{k[0][:30]}  {'subagent' if k[1] else 'main'}"
        print(f"{name:42}" + "".join(f"{pct(s['share'][k] / s['cost']) if s['cost'] else '-':>12}" for s in (B, A)))
    for label, side in (("all main", False), ("all subagent", True)):
        print(f"{label:42}" + "".join(
            f"{pct(sum(v for k, v in s['share'].items() if k[1] == side) / s['cost']) if s['cost'] else '-':>12}"
            for s in (B, A)))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    period_args(ap)
    a = ap.parse_args()
    period_of, header = periods(ap, a)
    print(header)
    report(summarise(read_responses(ROOT), period_of))


if __name__ == "__main__":
    main()
