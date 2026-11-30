"""Quality proxies from Claude Code session logs: compare a BEFORE and an AFTER period.

The logs record cost, not whether the work was right. These signals are indirect hints of rework,
read from ~/.claude/projects/*/*.jsonl (main sessions only, read-only). Unit = a "turn": from one
human message to the next (app, hook and notification messages are skipped).

  correction     the next human message pushes back on the turn (regex, ~75% precise; check with --audit)
  interrupt      a "[Request interrupted by user" record inside the turn
  reedit 4+      one file edited (Edit/Write/MultiEdit/NotebookEdit) 4+ times in one turn
  test_fail_end  the last test-runner shell call of the turn ended with an error
  tool_err/call  tool_result is_error per tool call, without hook blocks and permission denials

Usage:
  python3 quality_proxies.py --before-end 2026-10-23 [--after-start 2026-10-25] [--since 2026-09-16]     (py -3 on Windows)
  ... --audit 30     print random flagged / unflagged next messages to check the correction regex
  ... --errors       break tool errors down by tool and error kind
Limits: the project mix and model mix change between periods (both are printed), and nothing here
shows whether the result was correct. Use it as a warning light, not a score.
"""
import argparse, collections, json, random, re, sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path.home() / ".claude" / "projects"

NONHUMAN = re.compile(r"^(<task-notification|<system-reminder|<command-|<local-command|<side-sessions-event|<ci-monitor-event|"
                      r"Stop hook feedback|This session is being continued|Background \(from the sess|Caveat:|\[SYSTEM NOTIFICATION)")
INTERRUPT = "[Request interrupted by user"
# A bare "no" is usually an answer to Claude's question, so "no" counts only when it pushes back on something.
CORR = re.compile(r"(^\s*(nope|wrong|undo|revert)\b|"
                  r"^\s*no\b[\s,.!]*(you|that|it|this|the|don'?t|i (said|meant|asked|want)|not (that|this|what))\b|"
                  r"\b(not working|doesn'?t work|didn'?t work|isn'?t working|still (not|broken|fail|wrong|the same|show|get|has|have|there|getting)|"
                  r"that'?s (not|wrong)|you (missed|forgot|didn'?t|did not|broke)|is wrong|are wrong|was wrong|"
                  r"incorrect|broke |broken|not what i|not correct|went wrong|same (error|issue|problem)|again the|it fails|failed again|"
                  r"giving (an )?error|throws? (an )?error|doesn'?t make sense|please read|not (fixed|solved))\b)", re.I)
RETRY = re.compile(r"^\s*(try again|retry)\b", re.I)
TEST = re.compile(r"\b(pytest|py\.test|npm (run )?test|pnpm (run )?test|yarn test|vitest|jest|go test|cargo test|unittest|"
                  r"mvn test|gradle test|npx playwright test|deno test|bun test)\b")
HOOKBLOCK = re.compile(r"(hook|blocked|PreToolUse|doesn't want to proceed|was rejected|user denied|permission)", re.I)
EDITS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
ERRKIND = [("file not read first", r"has not been read|must read|Read it first|not been read yet"),
           ("string not found (Edit)", r"String to replace not found|not found in file|old_string"),
           ("file missing", r"does not exist|No such file|cannot find the path|ENOENT|not found"),
           ("exit code", r"exit code"), ("timeout", r"timed out|timeout"),
           ("input validation", r"InputValidationError|Invalid input|validation"),
           ("too large", r"exceeds maximum|too large|token limit")]
PERIODS = ("BEFORE", "AFTER")


def local_day(ts):
    try: return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone().date().isoformat()
    except ValueError: return None


def norm(p):
    p = str(p or "").replace("\\", "/").lower()
    return p[1] + ":" + p[2:] if re.match(r"^/[a-z]/", p) else p


def text_of(c):
    if isinstance(c, str): return c
    if isinstance(c, list): return " ".join(x.get("text", "") for x in c if isinstance(x, dict))
    return ""


def project(cwd):
    """Folder under the home directory; one more level for container folders; temp/scratch grouped."""
    p = norm(cwd)
    if not p: return "?"
    if "scratch-workspaces" in p or "/temp/" in p or "/tmp/" in p: return "scratch"
    parts = p.split("/")
    if len(parts) < 4: return p
    if parts[3] in ("hackathons", "pycharmprojects", "ideaprojects", "onedrive", "projects") and len(parts) > 4:
        return "/".join(parts[3:5])
    return parts[3]


def human_text(c):
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c): return None
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return c.strip() if isinstance(c, str) and c.strip() else None


def read_logs(period_of):
    """One pass over the main-session logs. Returns turns, error counts and tool/model counts per period."""
    turns, seen = [], set()
    errs = {p: collections.Counter() for p in PERIODS}
    calls = {p: collections.Counter() for p in PERIODS}
    models = {p: collections.Counter() for p in PERIODS}
    excluded = collections.Counter()
    for f in sorted(ROOT.glob("*/*.jsonl")):
        cur, pend, cwd0 = None, {}, None
        with f.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"type":"user"' not in line and '"type":"assistant"' not in line: continue
                try: d = json.loads(line)
                except ValueError: continue
                if d.get("isSidechain"): continue
                uid = d.get("uuid")
                if uid in seen: continue                     # forked sessions copy the parent's history
                if uid: seen.add(uid)
                cwd0 = d.get("cwd") or cwd0
                dy = local_day(d.get("timestamp")); per = period_of(dy)
                m = d.get("message") or {}; c = m.get("content")
                if d.get("type") == "user":
                    if isinstance(c, list):
                        for b in c:
                            if not (isinstance(b, dict) and b.get("type") == "tool_result"): continue
                            tool, kind = pend.pop(b.get("tool_use_id"), ("?", None))
                            if b.get("is_error"):
                                txt = text_of(b.get("content"))
                                blocked = bool(HOOKBLOCK.search(txt[:300]))
                                if per:
                                    if blocked: excluded[per] += 1
                                    else: errs[per][(tool, next((k for k, rx in ERRKIND if re.search(rx, txt[:400], re.I)), "other"))] += 1
                                if cur and not blocked: cur["err"] += 1
                            if cur and kind == "test": cur["last_test"] = bool(b.get("is_error"))
                    t = human_text(c)
                    if not t or d.get("isMeta"): continue
                    if t.startswith(INTERRUPT):
                        if cur: cur["interrupt"] = True
                        continue
                    if NONHUMAN.match(t): continue
                    if cur: cur["next"] = t
                    cur = {"day": dy, "period": per, "proj": project(d.get("cwd") or cwd0), "tools": 0, "err": 0,
                           "edits": collections.Counter(), "interrupt": False, "last_test": None, "next": None}
                    turns.append(cur)
                elif d.get("type") == "assistant":
                    if per and m.get("model") and m.get("model") != "<synthetic>": models[per][m["model"]] += 1
                    if not isinstance(c, list): continue
                    for b in c:
                        if not (isinstance(b, dict) and b.get("type") == "tool_use"): continue
                        name = b.get("name", ""); inp = b.get("input") or {}
                        short = "mcp" if name.startswith("mcp__") else name
                        if per: calls[per][short] += 1
                        if cur: cur["tools"] += 1
                        path = inp.get("file_path") or inp.get("notebook_path")
                        if cur and name in EDITS and path: cur["edits"][norm(path)] += 1
                        is_test = name in ("Bash", "PowerShell") and TEST.search(str(inp.get("command", "")))
                        pend[b.get("id")] = (short, "test" if is_test else None)
    for t in turns:
        n = t["next"]
        t["correction"] = bool(n and CORR.search(n[:300]) and not RETRY.match(n))
        t["retry"] = bool(n and RETRY.match(n))
        t["reedit"] = any(v >= 4 for v in t["edits"].values())
    return turns, errs, calls, models, excluded


def wilson(k, n, z=1.96):
    """Rate in percent with a 95% Wilson interval (behaves well for small k)."""
    if not n: return (0.0, 0.0, 0.0)
    p = k / n; den = 1 + z * z / n; mid = (p + z * z / (2 * n)) / den
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** .5) / den
    return (100 * p, 100 * (mid - half), 100 * (mid + half))


def ztest(k1, n1, k2, n2):
    """Two-proportion z: about |z| >= 2 means the gap is unlikely to be noise."""
    if not n1 or not n2: return 0.0
    p = (k1 + k2) / (n1 + n2); se = (p * (1 - p) * (1 / n1 + 1 / n2)) ** .5
    return 0.0 if not se else (k2 / n2 - k1 / n1) / se


def row(name, b, a):
    fmt = lambda kn: (lambda w: f"{w[0]:5.1f} [{w[1]:4.1f}-{w[2]:4.1f}] ({kn[0]}/{kn[1]})")(wilson(*kn))
    print(f"{name:16}{fmt(b):34}{fmt(a):34}{ztest(*b, *a):+.2f}")


def report(turns, calls, models):
    P = [t for t in turns if t["period"]]
    T = [t for t in P if t["next"] is not None]
    count = lambda pool, fn, p: (sum(1 for t in pool if t["period"] == p and fn(t)), sum(1 for t in pool if t["period"] == p))
    print(f"turns: {len(turns)}  in a period: {len(P)}  with a next human message: {len(T)}")
    print(f"\n{'signal':16}{'BEFORE % [95% CI] (k/n)':34}{'AFTER % [95% CI] (k/n)':34}z")
    for name, fn, pool in [("correction", lambda t: t["correction"], T), ("interrupt", lambda t: t["interrupt"], P),
                           ("reedit 4+", lambda t: t["reedit"], [t for t in P if t["edits"]]),
                           ("test_fail_end", lambda t: t["last_test"], [t for t in P if t["last_test"] is not None])]:
        row(name, *(count(pool, fn, p) for p in PERIODS))
    row("tool_err/call", *((sum(t["err"] for t in P if t["period"] == p), sum(t["tools"] for t in P if t["period"] == p)) for p in PERIODS))
    print(f"{'(retry msgs)':16}{count(T, lambda t: t['retry'], 'BEFORE')}  {count(T, lambda t: t['retry'], 'AFTER')}"
          "   'Try again' after API or usage errors; not counted as a correction")

    by = collections.defaultdict(lambda: {p: [0, 0] for p in PERIODS})
    for t in T: by[t["proj"]][t["period"]][0] += t["correction"]; by[t["proj"]][t["period"]][1] += 1
    print(f"\nCorrection rate by project:\n{'project':34}{'BEFORE k/n  %':18}{'AFTER k/n  %':18}")
    s = lambda x: f"{x[0]}/{x[1]}  {100 * x[0] / x[1]:.0f}%" if x[1] else "-"
    for pj, v in sorted(by.items(), key=lambda kv: -(kv[1]["BEFORE"][1] + kv[1]["AFTER"][1]))[:15]:
        print(f"{pj[:33]:34}{s(v['BEFORE']):18}{s(v['AFTER']):18}")
    both = {pj: v for pj, v in by.items() if v["BEFORE"][1] >= 20 and v["AFTER"][1] >= 20}
    if both:   # direct standardisation: AFTER rates re-weighted to the BEFORE project mix
        wB = sum(v["BEFORE"][1] for v in both.values())
        std_a = sum(v["BEFORE"][1] / wB * v["AFTER"][0] / v["AFTER"][1] for v in both.values())
        print(f"Projects with 20+ turns in both periods: {len(both)} ({', '.join(sorted(both))}); BEFORE "
              f"{100 * sum(v['BEFORE'][0] for v in both.values()) / wB:.1f}% vs AFTER re-weighted {100 * std_a:.1f}%")

    print("\nConfounders (share of each period):")
    for p in PERIODS:
        mix = collections.Counter(t["proj"] for t in T if t["period"] == p); n = sum(mix.values()) or 1
        print(f"  {p:6} projects {[(k, round(100 * v / n)) for k, v in mix.most_common(5)]}")
    for p in PERIODS:
        n = sum(models[p].values()) or 1
        print(f"  {p:6} models   {[(k, round(100 * v / n)) for k, v in models[p].most_common(4)]}")
    for p in PERIODS:
        n = sum(calls[p].values()) or 1
        print(f"  {p:6} tools    {[(k, round(100 * v / n)) for k, v in calls[p].most_common(6)]}")


def errors(errs, calls, excluded):
    for p in PERIODS:
        print(f"\n== {p}: {sum(errs[p].values())} errors / {sum(calls[p].values())} calls (all main-session calls); "
              f"hook or permission blocks left out: {excluded[p]}")
        for (tool, kind), n in errs[p].most_common(12):
            print(f"  {n:4} {tool:14} {kind:26} {100 * n / max(calls[p][tool], 1):.1f}% of {calls[p][tool]} {tool} calls")


def audit(turns, n):
    random.seed(7)
    T = [t for t in turns if t["period"] and t["next"]]
    pos = [t for t in T if t["correction"]]; neg = [t for t in T if not t["correction"] and len(t["next"]) > 15]
    print(f"== {min(n, len(pos))} of {len(pos)} flagged as correction ==")
    for t in random.sample(pos, min(n, len(pos))): print(" +", t["day"], repr(t["next"][:150]))
    print(f"== {min(n, len(neg))} not flagged (longer than 15 chars) ==")
    for t in random.sample(neg, min(n, len(neg))): print(" -", t["day"], repr(t["next"][:150]))


def period_args(ap):
    """The three period options, shared with tokens_by_period.py."""
    ap.add_argument("--before-end", required=True, type=date.fromisoformat, help="last day of BEFORE, e.g. the day a change landed")
    ap.add_argument("--after-start", type=date.fromisoformat, help="first day of AFTER (default: the day after --before-end)")
    ap.add_argument("--since", type=date.fromisoformat, help="first day of BEFORE (default: all older logs)")


def periods(ap, a):
    """(function: local day -> "BEFORE" / "AFTER" / None, header line) for the parsed period options."""
    b_end = a.before_end.isoformat()
    a_start = (a.after_start or a.before_end + timedelta(days=1)).isoformat()
    since = a.since.isoformat() if a.since else ""
    if a_start <= b_end: ap.error("--after-start must be after --before-end")
    period_of = lambda d: None if not d else "BEFORE" if since <= d <= b_end else "AFTER" if d >= a_start else None
    return period_of, f"BEFORE = {since or 'start'} .. {b_end}   AFTER = {a_start} .. now   logs: {ROOT}"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    period_args(ap)
    ap.add_argument("--audit", type=int, metavar="N", help="print N random flagged and unflagged messages")
    ap.add_argument("--errors", action="store_true", help="break tool errors down by tool and kind")
    a = ap.parse_args()
    period_of, header = periods(ap, a)
    turns, errs, calls, models, excluded = read_logs(period_of)
    print(header)
    if a.audit: audit(turns, a.audit)
    elif a.errors: errors(errs, calls, excluded)
    else: report(turns, calls, models)


if __name__ == "__main__":
    main()
