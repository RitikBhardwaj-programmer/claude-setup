"""Replay past prompts under two Claude config folders and compare tokens, cost, turns, duration and answers.

Use it before keeping a new skill or rule: A is the current config, B is a copy with that one thing added or
removed. Every run costs real tokens (prompts x runs x 2), so start with --dry-run.

  python3 ab_replay.py prompts.json --b ~/ab-config-b [--a ~/.claude] [--runs 3] [--dry-run]     (py -3 on Windows)

prompts.json, 3 to 5 past prompts, each with the folder it ran in ("ref": a git commit, optional):
  [{"id": "fix-parser", "prompt": "Fix the date parser ...", "cwd": "~/projects/app", "ref": "1a2b3c4"}]

Each run gets a fresh throwaway copy of the folder: a git folder is cloned (committed files only, at "ref" or
HEAD, with no remote), any other folder is copied. The copies live outside every folder that has its own Claude
instructions, because Claude also loads CLAUDE.md files from parent folders (under the home folder that would
put the A rules into both runs). Write prompts with relative paths: a replay can reach any path you name, and
the allow rules and hooks of the config still apply. MCP servers are off unless you pass --with-mcp.

Before anything else, --dry-run included, it reads the free /context report of both configs and stops if one does
not load its CLAUDE.md and the files that it imports. Keep B directly in the home folder, not in a temp folder.

Output (--out): results.md and results.json (the numbers), answers/ (final answer of each run, plus the file
changes for a git folder, labelled X or Y at random) and key.json (which letter was A or B). Read answers/
first, then the key.
"""
import argparse
import json
import os
import random
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

CONFIGS = ("A", "B")
# Variables of a surrounding Claude session must not leak into the replay; these two are the user's own settings.
KEEP_ENV = {"CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_GIT_BASH_PATH"}
INSTRUCTIONS = ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md", ".claude/rules", ".claude/skills")
SKIP_COPY = ("node_modules", ".venv", "venv", "__pycache__", ".pytest_cache")
TOKENS = {"input": ("inputTokens", "input_tokens"), "cache_read": ("cacheReadInputTokens", "cache_read_input_tokens"),
          "cache_write": ("cacheCreationInputTokens", "cache_creation_input_tokens"),
          "output": ("outputTokens", "output_tokens")}
COLUMNS = ("input", "cache_read", "cache_write", "output", "cost_usd", "turns", "seconds")


def load_prompts(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError("the prompts file must hold a non-empty JSON list")
    out = []
    for i, p in enumerate(data, 1):
        if not isinstance(p, dict) or not p.get("prompt") or not p.get("cwd"):
            raise ValueError(f"entry {i} needs a \"prompt\" and a \"cwd\"")
        cwd = Path(p["cwd"]).expanduser()
        cwd = (cwd if cwd.is_absolute() else path.parent / cwd).resolve()
        if not cwd.is_dir():
            raise ValueError(f"entry {i}: folder not found: {cwd}")
        if cwd == Path.home() or cwd == Path(cwd.anchor):
            raise ValueError(f"entry {i}: refusing to copy a home folder or a drive root: {cwd}")
        pid = re.sub(r"[^\w.-]+", "-", str(p.get("id") or f"p{i}"))
        if pid in {q["id"] for q in out}:
            raise ValueError(f"entry {i}: id used twice: {pid}")
        out.append({"id": pid, "prompt": str(p["prompt"]), "cwd": cwd, "ref": p.get("ref")})
    return out


def instruction_files(folder: Path):
    """Claude instruction files in the folder or any parent: they would be loaded in both A and B."""
    return [d / n for d in (folder, *folder.parents) for n in INSTRUCTIONS if (d / n).exists()]


def work_root(given):
    candidates = [given] if given else [Path(tempfile.gettempdir()) / "ab-replay-work",
                                        Path(Path.home().anchor) / "ab-replay-work"]
    for c in candidates:
        c = c.expanduser().resolve()
        if not instruction_files(c):
            return c
    found = ", ".join(str(f) for f in instruction_files(c)[:3])
    raise ValueError(f"{c} would load these instructions into both runs: {found}. Pass --work-dir elsewhere.")


def git(folder: Path, *args):
    return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace")


def repo_info(prompt):
    """(repo top folder, commit) for a git folder, or None for any other folder."""
    top = git(prompt["cwd"], "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        return None
    sha = git(prompt["cwd"], "rev-parse", "--verify", (prompt["ref"] or "HEAD") + "^{commit}")
    if sha.returncode != 0:
        raise ValueError(f"{prompt['id']}: unknown git ref in {prompt['cwd']}: {prompt['ref'] or 'HEAD'}")
    return Path(top.stdout.strip()).resolve(), sha.stdout.strip()


def copy_commands(top, sha, dest: Path):
    return [["git", "clone", "--quiet", "--no-checkout", str(top), str(dest)],
            ["git", "-C", str(dest), "checkout", "--quiet", "--detach", sha],
            ["git", "-C", str(dest), "remote", "remove", "origin"]]


def make_copy(prompt, info, dest: Path):
    """Build the throwaway copy in dest; return the folder to run in."""
    if not info:
        shutil.copytree(prompt["cwd"], dest, symlinks=True, ignore=shutil.ignore_patterns(*SKIP_COPY))
        return dest
    top, sha = info
    for cmd in copy_commands(top, sha, dest):
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            raise RuntimeError(f"{shlex.join(cmd)}\n{r.stderr.strip()}")
    run_dir = dest / prompt["cwd"].relative_to(top)
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def remove_tree(path: Path):
    def writable(func, p, _):   # git object files are read-only on Windows
        os.chmod(p, stat.S_IWRITE)
        func(p)
    shutil.rmtree(path, onerror=writable)


def replay_env(config: Path):
    env = {k: v for k, v in os.environ.items() if k in KEEP_ENV or not k.upper().startswith("CLAUDE")}
    env["CLAUDE_CONFIG_DIR"] = str(config)
    return env


def claude_command(exe, a):
    """The prompt goes in on stdin, so no shell has to quote it."""
    cmd = [exe, "-p", "--output-format", "json", "--no-session-persistence", "--permission-mode", a.permission_mode]
    if not a.with_mcp:
        cmd.append("--strict-mcp-config")
    if a.model:
        cmd += ["--model", a.model]
    if a.max_budget_usd:
        cmd += ["--max-budget-usd", str(a.max_budget_usd)]
    return cmd


def logged_in(exe, config: Path):
    try:
        r = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=replay_env(config), timeout=120)
        return bool(json.loads(r.stdout).get("loggedIn"))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False


def imported_files(rule_file: Path, seen=None):
    """The rule file plus every existing file it imports with a line that is only `@path`."""
    seen = [] if seen is None else seen
    rule_file = rule_file.resolve()
    if rule_file in seen or not rule_file.is_file():
        return seen
    seen.append(rule_file)
    for line in rule_file.read_text(encoding="utf-8", errors="replace").splitlines():
        if re.fullmatch(r"@\S.*", line.strip()):
            target = Path(line.strip()[1:]).expanduser()
            imported_files(target if target.is_absolute() else rule_file.parent / target, seen)
    return seen


def rule_text(f: Path):
    """The rules in a file, without import lines and HTML comments, so equal rules compare equal."""
    t = re.sub(r"<!--.*?-->", "", f.read_text(encoding="utf-8", errors="replace"), flags=re.S)
    return re.sub(r"^\s*@\S.*$", "", t, flags=re.M).strip()


def loaded_rules(exe, config: Path, cwd: Path):
    """The user rule files that Claude really loads under this config, from its free /context report."""
    r = subprocess.run([exe, "-p", "--output-format", "json", "--no-session-persistence", "--strict-mcp-config"],
                       input="/context", cwd=cwd, env=replay_env(config), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    d = parse_result(r.stdout)
    report = str(d.get("result") or "")
    if d.get("is_error") or d.get("total_cost_usd") or "System prompt" not in report:
        raise ValueError(f"no usable /context report: {report[:200]!r}")
    return [Path(p).resolve() for p in re.findall(r"^\| User \| (.+?) \| [^|]*\|\s*$", report, re.M)]


def check_rules(exe, dirs, root: Path):
    """Print the rule files of A and B. Return the problems that make a comparison worthless."""
    problems, text = [], {}
    root_is_new = not root.exists()
    root.mkdir(parents=True, exist_ok=True)
    try:
        # an empty folder where the replays run: no project instructions, and none from a parent folder
        with tempfile.TemporaryDirectory(prefix="rules", dir=root, ignore_cleanup_errors=True) as cwd:
            for c, d in dirs.items():
                try:
                    loaded = loaded_rules(exe, d, Path(cwd))
                except (OSError, ValueError, subprocess.TimeoutExpired) as e:
                    problems.append(f"config {c}: cannot check its rules ({e})")
                    continue
                print(f"rules loaded by {c}: " + (", ".join(map(str, loaded)) or "NONE"))
                problems += [f"config {c} does not load {f}" for f in imported_files(d / "CLAUDE.md")
                             if f not in loaded]
                text[c] = [t for t in map(rule_text, loaded) if t]
    finally:
        if root_is_new and root.is_dir() and not any(root.iterdir()):
            root.rmdir()
    if len(text) == 2 and not problems:
        if bool(text["A"]) != bool(text["B"]):
            problems.append("only one config loads any rules, so the replay would compare rules with no rules")
        elif text["A"] == text["B"]:
            print("NOTE: A and B load the same rule text. Correct for a skill test; wrong for a rule test: B's "
                  "CLAUDE.md must import B's own edited copy, not the live file.")
    return problems


def parse_result(stdout: str):
    """The result object of `claude -p --output-format json` (verbose configs print a list of messages)."""
    data = json.loads(stdout)
    if isinstance(data, list):
        data = next((m for m in reversed(data) if isinstance(m, dict) and m.get("type") == "result"), None)
    if not isinstance(data, dict):
        raise ValueError("no result object in the output")
    return data


def metrics(d: dict):
    """Numbers of one run. modelUsage covers every model and subagent; usage is the fallback."""
    per_model = [m for m in (d.get("modelUsage") or {}).values() if isinstance(m, dict)]
    usage = d.get("usage") or {}
    row = {k: sum(m.get(camel) or 0 for m in per_model) if per_model else usage.get(snake) or 0
           for k, (camel, snake) in TOKENS.items()}
    row.update(cost_usd=d.get("total_cost_usd") or 0, turns=d.get("num_turns") or 0,
               seconds=(d.get("duration_ms") or 0) / 1000, denied=len(d.get("permission_denials") or []),
               ok=not d.get("is_error") and d.get("subtype", "success") == "success")
    return row


def changes_in(dest: Path, sha: str):
    """Diff of the copy against its start commit, so work the replay committed shows too."""
    git(dest, "add", "--all", "--intent-to-add")       # so new files show in the diff; dest is a throwaway
    return git(dest, "diff", sha).stdout


def run_one(prompt, info, config: Path, root: Path, exe, a):
    """One replay: (metrics, answer text with the file changes, raw result)."""
    dest = Path(tempfile.mkdtemp(prefix="r", dir=root)) / "copy"
    try:
        run_dir = make_copy(prompt, info, dest)
        try:
            r = subprocess.run(claude_command(exe, a), input=prompt["prompt"], cwd=run_dir, env=replay_env(config),
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=a.timeout)
            raw = parse_result(r.stdout)
        except subprocess.TimeoutExpired:
            raw = {"is_error": True, "subtype": "timeout", "result": f"timed out after {a.timeout} s"}
        except ValueError:
            raw = {"is_error": True, "subtype": "no_json", "result": (r.stderr or r.stdout).strip()[-2000:]}
        answer = str(raw.get("result") or raw.get("errors") or f"(no answer: {raw.get('subtype')})")
        diff = changes_in(dest, info[1]) if info else ""
        if diff.strip():
            answer += "\n\n---\n\nFile changes:\n\n```diff\n" + diff.rstrip() + "\n```"
        return metrics(raw), answer, raw
    finally:
        remove_tree(dest.parent)


def cell(key, v):
    return f"{v:.4f}" if key == "cost_usd" else f"{v:,.1f}" if key == "seconds" else f"{v:,.0f}"


def table(rows):
    """Markdown: every run, then the mean per prompt and overall (failed runs are left out of the means)."""
    head = "| prompt | run | config | " + " | ".join(COLUMNS) + " | denied | ok |"
    lines = ["## Runs", "", head, "|" + "---|" * (len(COLUMNS) + 5)]
    for r in rows:
        lines.append(f"| {r['prompt']} | {r['run']} | {r['config']} | " +
                     " | ".join(cell(k, r[k]) for k in COLUMNS) + f" | {r['denied']} | {'yes' if r['ok'] else 'NO'} |")
    lines += ["", "## Means of successful runs", "", "| prompt | config | n | " + " | ".join(COLUMNS) + " |",
              "|" + "---|" * (len(COLUMNS) + 3)]
    for pid in [*dict.fromkeys(r["prompt"] for r in rows), "ALL"]:
        mean = {}
        for c in CONFIGS:
            good = [r for r in rows if r["config"] == c and r["ok"] and pid in (r["prompt"], "ALL")]
            if good:
                mean[c] = {k: sum(r[k] for r in good) / len(good) for k in COLUMNS}
            lines.append(f"| {pid} | {c} | {len(good)} | " +
                         " | ".join(cell(k, mean[c][k]) if c in mean else "-" for k in COLUMNS) + " |")
        if len(mean) == 2:
            lines.append(f"| {pid} | B vs A | | " + " | ".join(
                f"{100 * (mean['B'][k] - mean['A'][k]) / mean['A'][k]:+.0f}%" if mean["A"][k] else "-"
                for k in COLUMNS) + " |")
    failed = sum(not r["ok"] for r in rows)
    if failed:
        lines += ["", f"WARNING: {failed} of {len(rows)} runs failed. Do not compare means built on unequal runs."]
    return "\n".join(lines) + "\n"


def order(runs):
    """(run number, config), alternating which config goes first so neither always profits from a warm cache."""
    return [(n, c) for n in range(1, runs + 1) for c in (CONFIGS if n % 2 else CONFIGS[::-1])]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("prompts", type=Path, help="JSON list of {id, prompt, cwd, ref}")
    ap.add_argument("--a", type=Path, default=Path.home() / ".claude", help="config folder A (default: ~/.claude)")
    ap.add_argument("--b", type=Path, required=True, help="config folder B: a copy with one skill or rule changed")
    ap.add_argument("--runs", type=int, default=3, help="runs per prompt and config (default 3)")
    ap.add_argument("--dry-run", action="store_true", help="print the commands; run and spend nothing")
    ap.add_argument("--out", type=Path, help="results folder (default: ./ab-replay-results/<time>)")
    ap.add_argument("--work-dir", type=Path, help="where the throwaway copies go")
    ap.add_argument("--model", help="pass --model to both configs")
    ap.add_argument("--permission-mode", default="acceptEdits", help="for both configs (default acceptEdits)")
    ap.add_argument("--with-mcp", action="store_true", help="keep MCP servers on (they can act outside the copy)")
    ap.add_argument("--max-budget-usd", type=float, help="spending cap per run")
    ap.add_argument("--timeout", type=int, default=1800, help="seconds per run (default 1800)")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if a.runs < 1:
        ap.error("--runs must be at least 1")
    dirs = {c: p.expanduser().resolve() for c, p in zip(CONFIGS, (a.a, a.b))}
    for c, d in dirs.items():
        if not d.is_dir():
            ap.error(f"config folder {c} not found: {d}")
    if dirs["A"] == dirs["B"]:
        ap.error("--a and --b are the same folder")
    exe = shutil.which("claude")
    if not exe:
        ap.error("the `claude` CLI is not on PATH")
    try:
        prompts = load_prompts(a.prompts.resolve())
        root = work_root(a.work_dir)
        repos = {p["id"]: repo_info(p) for p in prompts}
    except (OSError, ValueError) as e:
        ap.error(str(e))

    total = len(prompts) * a.runs * 2
    print(f"{len(prompts)} prompt(s) x {a.runs} run(s) x 2 configs = {total} runs")
    print(f"A = {dirs['A']}\nB = {dirs['B']}\ncopies under {root}")
    if not 3 <= len(prompts) <= 5:
        print("NOTE: use 3 to 5 prompts for a decision; fewer says little, more costs more.")
    for p in prompts:
        if str(p["cwd"]).replace("\\", "/").lower() in p["prompt"].replace("\\", "/").lower():
            print(f"WARNING: prompt {p['id']} names its real folder, so a replay can change the real files.")

    problems = check_rules(exe, dirs, root)
    if problems:
        print("STOP, nothing ran:\n" + "\n".join(f"- {p}" for p in problems) +
              "\nA config folder under the system temp folder may load no rules; put B directly in the home folder.")
        return 2

    if a.dry_run:
        for p in prompts:
            for n, c in order(a.runs):
                dest = root / f"{p['id']}-run{n}-{c}" / "copy"
                print(f"\n# {p['id']} run {n} config {c}")
                if repos[p["id"]]:
                    for cmd in copy_commands(*repos[p["id"]], dest):
                        print(shlex.join(cmd))
                    run_dir = dest / p["cwd"].relative_to(repos[p["id"]][0])
                else:
                    print(f"copy folder {shlex.quote(str(p['cwd']))} -> {shlex.quote(str(dest))}")
                    run_dir = dest
                print(f"cd {shlex.quote(str(run_dir))}")
                print(f"CLAUDE_CONFIG_DIR={shlex.quote(str(dirs[c]))} {shlex.join(claude_command('claude', a))}"
                      f" <<< {shlex.quote(p['prompt'])}")
        print("\nDry run: nothing was copied or sent.")
        return 0

    for c, d in dirs.items():
        if not logged_in(exe, d):
            print(f"Config {c} is not signed in ({d}). Sign in with `claude auth login` under "
                  f"CLAUDE_CONFIG_DIR={d}, or set CLAUDE_CODE_OAUTH_TOKEN (from `claude setup-token`). Nothing ran.")
            return 2

    out = (a.out or Path("ab-replay-results") / f"{datetime.now():%Y%m%d-%H%M%S}").resolve()
    (out / "answers").mkdir(parents=True, exist_ok=True)
    root_is_new = not root.exists()
    root.mkdir(parents=True, exist_ok=True)
    rows, raws, key = [], [], {}
    try:
        for p in prompts:
            letters = {}
            for n, c in order(a.runs):
                if n not in letters:
                    letters[n] = dict(zip(CONFIGS, random.sample(("X", "Y"), 2)))
                print(f"running {p['id']} run {n} config {c} ...", flush=True)
                row, answer, raw = run_one(p, repos[p["id"]], dirs[c], root, exe, a)
                name = f"{p['id']}-run{n}-{letters[n][c]}.md"
                (out / "answers" / name).write_text(f"Prompt:\n\n{p['prompt']}\n\n---\n\n{answer}\n", encoding="utf-8")
                key[name] = c
                rows.append({"prompt": p["id"], "run": n, "config": c, **row})
                raws.append({"prompt": p["id"], "run": n, "config": c, "result": raw})
                # written after every run, so an interrupted replay keeps what it already paid for
                (out / "key.json").write_text(json.dumps(key, indent=2) + "\n", encoding="utf-8")
                (out / "results.json").write_text(json.dumps(raws, indent=2) + "\n", encoding="utf-8")
                (out / "results.md").write_text(
                    f"# A/B replay\n\nA = {dirs['A']}\nB = {dirs['B']}\n\n" + table(rows), encoding="utf-8")
    finally:
        if root_is_new and root.is_dir() and not any(root.iterdir()):
            root.rmdir()
    print("\n" + table(rows))
    print(f"Results: {out}\nRead answers/ first (X and Y are random), then key.json.")
    return 0 if all(r["ok"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
