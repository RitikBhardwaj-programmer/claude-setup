"""Shared logic for install_windows.py and check_drift.py: what the installed ~/.claude should contain."""
import filecmp
import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEST = Path.home() / ".claude"
PERSONAL = REPO / "personal"
IGNORE = {"__pycache__", ".pytest_cache", ".DS_Store"}
# Marketplace plugins the setup expects (installed with the `claude` CLI). Keep in sync with PLUGINS in install.sh.
PLUGINS = ["frontend-design@claude-plugins-official", "claude-security@claude-plugins-official",
           "token-saver@claude-setup"]
# Marketplaces that are not built in: this repo itself (token-saver lives in mods/). Name -> folder to add.
LOCAL_MARKETPLACES = {"claude-setup": REPO}
# Plugins that live in this repo: id -> source folder. The installed copy (a cache) must match it.
# Claude Code refreshes that cache only when plugin.json `version` changes, so bump it with every mod edit.
LOCAL_PLUGIN_DIRS = {"token-saver@claude-setup": REPO / "mods" / "token-saver"}
# Agent bridge: other apps that read the shared skills and rules. Each target is only touched when its app folder exists.
HOME = Path.home()
CODEX_AGENTS = HOME / ".codex" / "AGENTS.md"
GEMINI_CONFIG = HOME / ".gemini" / "config"
GEMINI_SKILLS_JSON = GEMINI_CONFIG / "skills.json"
GEMINI_MCP_JSON = GEMINI_CONFIG / "mcp_config.json"
# Antigravity runs this sidecar itself (the user enables it in its Automations dashboard; the installer never does).
GEMINI_SIDECAR_JSON = GEMINI_CONFIG / "sidecars" / "handoff-watcher" / "sidecar.json"
# Skills with no Claude-only tool calls (checked by grep), so Antigravity can load them from ~/.claude/skills.
PORTABLE_SKILLS = ["agent-handoff", "context-handoff", "explain", "intuition", "youtube-transcript"]
RULES_BLOCK_FILE = REPO / "shared" / "agent-bridge-rules.md"
# Paths (relative to ~/.claude) that the repo once installed and has since removed. The installer backs each one up
# and deletes it; check_drift.py reports any that is still there. Links/junctions are never touched.
RETIRED_PATHS = ["skills/context-handoff-deep", "hooks/route_check.py", "rules/graphify.md"]
BLOCK_START, BLOCK_END = "<!-- agent-bridge:start -->", "<!-- agent-bridge:end -->"


CLAUDE_MD_SOURCES = [REPO / "shared" / "CLAUDE.md"]
PERSONAL_CLAUDE_MD = PERSONAL / "CLAUDE.personal.md"
STUB_HEADER = ("<!-- Installed by claude-setup. It imports the rule files from the repo checkout; "
               "edit those, not this file. -->\n")


def _import_ref(p: Path) -> str:
    try:
        return "~/" + p.relative_to(HOME).as_posix()
    except ValueError:
        return p.as_posix()


def compose_claude_md(with_personal: bool) -> str:
    """The ~/.claude/CLAUDE.md to install: @-imports of the repo's rule files, so the checkout holds the only copy.

    User-level imports load without an approval dialog. A path with a space would need escaping, so then the
    rule files are copied in as text instead (the old behaviour).
    """
    files = CLAUDE_MD_SOURCES + ([PERSONAL_CLAUDE_MD] if with_personal else [])
    refs = [_import_ref(p) for p in files]
    # A git worktree (.git is a file) is temporary: importing from it would lose every rule when it is removed.
    if any(" " in r for r in refs) or (REPO / ".git").is_file():
        return "\n".join(p.read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n") + "\n" for p in files)
    return STUB_HEADER + "".join(f"@{r}\n" for r in refs)


def retired_present() -> list:
    """RETIRED_PATHS entries that still exist in ~/.claude (not links)."""
    return [r for r in RETIRED_PATHS if (DEST / r).exists() and not is_link(DEST / r)]


def skill_sources(with_personal: bool):
    """{skill name: source folder} for every skill the repo installs."""
    dirs = [REPO / "skills"] + ([PERSONAL / "skills"] if with_personal else [])
    out = {}
    for d in dirs:
        if d.is_dir():
            for s in sorted(p for p in d.iterdir() if p.is_dir() and p.name not in IGNORE):
                out[s.name] = s
    return out


def is_link(p: Path) -> bool:
    """True for symlinks and Windows junctions: such folders are managed elsewhere (e.g. the Brain vault)."""
    try:
        return p.is_symlink() or (p.exists() and os.path.realpath(p).lower() != os.path.abspath(p).lower())
    except OSError:
        return False


def agent_sources():
    """Subagent definitions (agents/*.md) the repo installs into ~/.claude/agents."""
    d = REPO / "agents"
    return sorted(d.glob("*.md")) if d.is_dir() else []


def rule_sources(with_personal: bool):
    """Rule files (rules/*.md, plus personal/rules/*.md on this PC) the repo installs into ~/.claude/rules.

    Claude Code loads ~/.claude/rules/*.md in every session (with `paths:` frontmatter: when a matching
    file is read or edited). A personal rule with the same name as a shared one replaces it.
    """
    dirs = [REPO / "rules"] + ([PERSONAL / "rules"] if with_personal else [])
    return {p.name: p for d in dirs if d.is_dir() for p in sorted(d.glob("*.md"))}


def installed_plugins():
    """Set of installed plugin ids (name@marketplace), or None when the `claude` CLI is not available."""
    exe = shutil.which("claude")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "plugin", "list", "--json"], capture_output=True, text=True,
                             encoding="utf-8", timeout=60).stdout
        entries = json.loads(out or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    ids = set()
    for e in entries:
        if isinstance(e, str):
            ids.add(e)
        elif isinstance(e, dict):
            if e.get("id"):
                ids.add(e["id"])
            if e.get("name") and e.get("marketplace"):
                ids.add(f"{e['name']}@{e['marketplace']}")
    return ids


def installed_plugin_path(plugin_id: str):
    """Folder Claude Code runs the plugin from (installPath in installed_plugins.json), or None."""
    try:
        data = json.loads((DEST / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
        entries = data.get("plugins", {}).get(plugin_id) or []
        return Path(entries[0]["installPath"]) if entries else None
    except (OSError, ValueError, KeyError, IndexError):
        return None


def local_plugin_drift():
    """Findings for repo plugins whose installed copy differs from the repo folder."""
    found = []
    for pid, src in LOCAL_PLUGIN_DIRS.items():
        dst = installed_plugin_path(pid)
        if dst is None:
            continue  # not installed: the plugins check reports that
        for d in tree_diff(src, dst):
            if d.startswith(".claude-plugin/types"):
                continue  # written by the engine, not part of the repo
            found.append(f"plugin {pid}: installed copy differs from the repo: {d}")
    return found


def hook_sources():
    d = PERSONAL / "hooks"
    return sorted(p for p in d.glob("*.py")) if d.is_dir() else []


def hooks_block():
    return json.loads((PERSONAL / "settings.hooks.json").read_text(encoding="utf-8"))["hooks"]


def skill_overrides_block():
    """The skillOverrides block for settings.json, or None when the repo manages none."""
    f = PERSONAL / "settings.skill-overrides.json"
    return json.loads(f.read_text(encoding="utf-8"))["skillOverrides"] if f.is_file() else None


def env_block():
    """The env block for settings.json, or None when the repo manages none."""
    f = PERSONAL / "settings.env.json"
    return json.loads(f.read_text(encoding="utf-8"))["env"] if f.is_file() else None


def _permissions_file() -> dict:
    f = PERSONAL / "settings.permissions.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}


def permissions_allow_block():
    """permissions.allow entries the repo requires in settings.json, or [] when it manages none."""
    return _permissions_file().get("allow", [])


def missing_allow_rules(settings: dict) -> list:
    """Repo permissions.allow entries that settings does not have yet (other entries are the user's)."""
    have = (settings.get("permissions") or {}).get("allow") or []
    return [r for r in permissions_allow_block() if r not in have]


def retired_allow_rules(settings: dict) -> list:
    """Rules the repo once added and now removes (the 'retired' list) that settings still has."""
    have = (settings.get("permissions") or {}).get("allow") or []
    return [r for r in _permissions_file().get("retired", []) if r in have]


def commits_behind_origin(repo=REPO, base="main"):
    """How many commits origin/base has that this checkout lacks, or None if git cannot tell.

    It fetches first, so new remote commits count. Without a network it uses the last fetched state.
    """
    git = ["git", "-C", str(repo)]
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")  # never wait for a password prompt
    try:
        subprocess.run([*git, "fetch", "--quiet", "origin", base], capture_output=True, timeout=15, env=env)
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        out = subprocess.run([*git, "rev-list", "--count", f"HEAD..origin/{base}"], capture_output=True,
                             text=True, timeout=15, check=True).stdout
        return int(out)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def stale_checkout_warning(repo=REPO, base="main"):
    """A warning when this checkout is behind origin/base, else an empty string."""
    behind = commits_behind_origin(repo, base)
    if not behind:
        return ""
    return (f"WARNING: this checkout is {behind} commit(s) behind origin/{base}, so it installs an older setup. "
            f'"In sync" only compares ~/.claude with this checkout. '
            f"Update from origin/{base}, then run the installer again.")


def uncommitted_files(repo=REPO):
    """`git status --porcelain` lines (modified, staged or untracked files), or [] if git cannot tell.

    An installed but uncommitted change looks "in sync", because drift compares the working tree.
    """
    try:
        out = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=15, check=True).stdout
        return [line for line in out.splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError):
        return []


def dirty_tree_note(repo=REPO, limit=10):
    """A note listing uncommitted files in the repo, else an empty string."""
    dirty = uncommitted_files(repo)
    if not dirty:
        return ""
    try:
        branch = subprocess.run(["git", "-C", str(repo), "branch", "--show-current"], capture_output=True,
                                text=True, timeout=15, check=True).stdout.strip() or "detached HEAD"
    except (OSError, subprocess.SubprocessError):
        branch = "unknown branch"
    lines = [f"Note: {len(dirty)} uncommitted file(s) on {branch} (installed but not in git; commit them):"]
    lines += [f"  {line}" for line in dirty[:limit]]
    if len(dirty) > limit:
        lines.append(f"  ... and {len(dirty) - limit} more")
    return "\n".join(lines)


def tree_diff(src: Path, dst: Path):
    """List of relative paths that differ between two folders (missing, extra or changed files)."""
    if not dst.is_dir():
        return ["(missing folder)"]
    diffs = []

    def walk(c: filecmp.dircmp, rel=""):
        for n in c.left_only:
            if n not in IGNORE:
                diffs.append(f"{rel}{n} (only in repo)")
        for n in c.right_only:
            if n not in IGNORE:
                diffs.append(f"{rel}{n} (only in ~/.claude)")
        for n in c.common_files:
            a, b = Path(c.left) / n, Path(c.right) / n
            if a.read_bytes().replace(b"\r\n", b"\n") != b.read_bytes().replace(b"\r\n", b"\n"):
                diffs.append(f"{rel}{n} (changed)")
        for n, sub in c.subdirs.items():
            if n not in IGNORE:
                walk(sub, f"{rel}{n}/")

    walk(filecmp.dircmp(src, dst, ignore=list(IGNORE)))
    return diffs


def drift(with_personal: bool):
    """Return a list of human-readable drift findings (empty = in sync)."""
    found = []
    live_md = DEST / "CLAUDE.md"
    want = compose_claude_md(with_personal)
    have = live_md.read_text(encoding="utf-8").replace("\r\n", "\n") if live_md.is_file() else ""
    if want != have:
        found.append("CLAUDE.md differs from the composed repo version")
    for line in have.splitlines():
        if line.startswith("@"):
            target = Path(line[1:].strip().replace("~/", str(HOME).replace("\\", "/") + "/", 1))
            if not target.is_file():
                found.append(f"CLAUDE.md imports {line[1:].strip()}, which does not exist (rules not loaded)")
    srcs = skill_sources(with_personal)
    for name, src in srcs.items():
        if is_link(DEST / "skills" / name):
            found.append(f"skills/{name}: is a link in ~/.claude (managed elsewhere) but also in the repo; keep only one")
            continue
        for d in tree_diff(src, DEST / "skills" / name):
            found.append(f"skills/{name}: {d}")
    live_skills = ({p.name for p in (DEST / "skills").iterdir() if p.is_dir() and not is_link(p)}
                   if (DEST / "skills").is_dir() else set())
    retired = set(retired_present())
    for r in sorted(retired):
        found.append(f"{r}: retired by the repo but still in ~/.claude (run the installer)")
    for extra in sorted(live_skills - set(srcs) - {"synced", ".trash"}):  # both belong to the Claude app
        if f"skills/{extra}" not in retired:
            found.append(f"skills/{extra}: exists in ~/.claude but not in the repo")
    for a in agent_sources():
        live = DEST / "agents" / a.name
        if not live.is_file() or live.read_bytes().replace(b"\r\n", b"\n") != a.read_bytes().replace(b"\r\n", b"\n"):
            found.append(f"agents/{a.name}: missing or changed in ~/.claude")
    rules = rule_sources(with_personal)
    for name, src in rules.items():
        live = DEST / "rules" / name
        if not live.is_file() or live.read_bytes().replace(b"\r\n", b"\n") != src.read_bytes().replace(b"\r\n", b"\n"):
            found.append(f"rules/{name}: missing or changed in ~/.claude")
    live_rules = {p.name for p in (DEST / "rules").glob("*.md")} if (DEST / "rules").is_dir() else set()
    for extra in sorted(live_rules - set(rules)):
        if f"rules/{extra}" not in retired:
            found.append(f"rules/{extra}: exists in ~/.claude but not in the repo")
    have = installed_plugins()
    if have is None:
        found.append("plugins: cannot check (the `claude` CLI is not on PATH)")
    else:
        for p in PLUGINS:
            if p not in have:
                found.append(f"plugins: {p} is not installed")
        found += local_plugin_drift()
    if with_personal:
        for h in hook_sources():
            live = DEST / "hooks" / h.name
            if not live.is_file() or live.read_bytes().replace(b"\r\n", b"\n") != h.read_bytes().replace(b"\r\n", b"\n"):
                found.append(f"hooks/{h.name}: missing or changed in ~/.claude")
        settings = DEST / "settings.json"
        try:
            live_settings = json.loads(settings.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            live_settings = {}
        if live_settings.get("hooks") != hooks_block():
            found.append("settings.json: hooks block differs from personal/settings.hooks.json")
        overrides = skill_overrides_block()
        if overrides is not None and live_settings.get("skillOverrides") != overrides:
            found.append("settings.json: skillOverrides differs from personal/settings.skill-overrides.json")
        env = env_block()
        if env is not None and live_settings.get("env") != env:
            found.append("settings.json: env differs from personal/settings.env.json")
        for rule in missing_allow_rules(live_settings):
            found.append(f"settings.json: permissions.allow lacks {rule} (personal/settings.permissions.json)")
        for rule in retired_allow_rules(live_settings):
            found.append(f"settings.json: permissions.allow still has retired {rule} (personal/settings.permissions.json)")
        sj = PERSONAL / "setup.json"
        live_sj = DEST / "setup.json"
        if sj.is_file() and (not live_sj.is_file() or
                             json.loads(sj.read_text(encoding="utf-8")) != json.loads(live_sj.read_text(encoding="utf-8"))):
            found.append("setup.json: missing or different in ~/.claude")
        found += bridge_drift()
        found += claude_mcp_drift()
        found += desktop_mcp_drift()
        for key in BASIC_MEMORY_TASKS:
            found += task_drift(key)
    return found


# ---- Agent bridge (Codex rules, Antigravity skills.json and MCP) ----

def rules_block() -> str:
    body = RULES_BLOCK_FILE.read_text(encoding="utf-8").replace("\r\n", "\n").strip("\n")
    return f"{BLOCK_START}\n{body}\n{BLOCK_END}"


def merge_block(text: str) -> str:
    """text (LF newlines) with the agent-bridge block added or replaced; nothing outside the markers changes."""
    block = rules_block()
    i, j = text.find(BLOCK_START), text.find(BLOCK_END)
    if i != -1 and j > i:
        return text[:i] + block + text[j + len(BLOCK_END):]
    return (text.rstrip("\n") + "\n\n" if text.strip() else "") + block + "\n"


def read_json_file(path: Path):
    """Parsed JSON object of a file; {} when missing or empty. Raises ValueError on invalid JSON."""
    if not path.is_file() or not path.read_text(encoding="utf-8").strip():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def want_skills_json(have: dict) -> dict:
    """skills.json with our ~/.claude/skills entry set, keeping every other key and entry."""
    out = dict(have)
    entries = [e for e in out.get("entries", []) if e.get("path") != "~/.claude/skills"]
    entries.append({"path": "~/.claude/skills", "include_only": list(PORTABLE_SKILLS)})
    out["entries"] = entries
    return out


def setup_key(key: str):
    """One top-level value of personal/setup.json, or None."""
    sj = PERSONAL / "setup.json"
    return json.loads(sj.read_text(encoding="utf-8")).get(key) if sj.is_file() else None


def basic_memory_server():
    """The basic-memory stdio server entry (command, args, env) from personal/setup.json, or None."""
    cfg = setup_key("basic_memory_mcp")
    if not cfg:
        return None
    return {"command": cfg["command"], "args": cfg.get("args", []), "env": cfg.get("env", {})}


def want_mcp_json(have: dict):
    """mcp_config.json with the basic-memory server set (from personal/setup.json), or None when not configured."""
    server = basic_memory_server()
    if not server:
        return None
    out = dict(have)
    out["mcpServers"] = {**out.get("mcpServers", {}), "basic-memory": server}
    return out


# ---- basic-memory for Claude Code (user scope) and the two shared servers ----
# Two hidden Task Scheduler processes serve HTTP on localhost. The writer is the only file watcher, so edits are
# not embedded by several processes at once. The reader answers all Claude Code sessions, because the writer's
# searches stall while it indexes. Other apps still start their own stdio reader.

CLAUDE_JSON = HOME / ".claude.json"
BASIC_MEMORY_TASKS = ("basic_memory_writer", "basic_memory_reader")


def task_port(key: str) -> str:
    """The --port value of a shared basic-memory server in personal/setup.json."""
    args = setup_key(key)["args"]
    return args[args.index("--port") + 1]


def task_listening(key: str, wait: float = 0) -> bool:
    """True when the shared server's port accepts connections, retrying for up to `wait` seconds."""
    end = time.monotonic() + wait
    while True:
        try:
            socket.create_connection(("127.0.0.1", int(task_port(key))), timeout=2).close()
            return True
        except OSError:
            if time.monotonic() >= end:
                return False
            time.sleep(0.5)


def claude_code_server():
    """Claude Code's basic-memory entry: the shared reader's URL, else the stdio server, else None."""
    server = basic_memory_server()
    if server and setup_key("basic_memory_reader"):
        return {"type": "http", "url": f"http://127.0.0.1:{task_port('basic_memory_reader')}/mcp"}
    return {"type": "stdio", **server} if server else None


def claude_mcp_drift():
    """Drift finding for the user-scope basic-memory server in ~/.claude.json (read only; `claude mcp` writes it)."""
    want = claude_code_server()
    if not want:
        return []
    try:
        live = read_json_file(CLAUDE_JSON).get("mcpServers", {}).get("basic-memory")
    except ValueError:
        return ["~/.claude.json: invalid JSON"]
    if not live or {k: live.get(k) for k in want} != want:
        return ["~/.claude.json: user-scope basic-memory MCP server missing or changed"]
    return []


# Claude Desktop chat starts its own basic-memory process from this file, so it gets the same reader env.
def claude_desktop_json() -> Path:
    """The config file Claude Desktop reads. The Store (MSIX) build moves its user data from %APPDATA%\\Claude to
    %LOCALAPPDATA%\\Claude-Data\\claude_<publisher id> and leaves only a `.user-data-left.*` marker behind."""
    local = sorted(Path(os.environ.get("LOCALAPPDATA", HOME / "AppData" / "Local")).glob("Claude-Data/claude_*"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    base = local[0] if local else Path(os.environ.get("APPDATA", HOME / "AppData" / "Roaming")) / "Claude"
    return base / "claude_desktop_config.json"


CLAUDE_DESKTOP_JSON = claude_desktop_json()


def desktop_mcp_drift():
    """Drift finding for the basic-memory server in claude_desktop_config.json (only when Claude Desktop is installed)."""
    if not CLAUDE_DESKTOP_JSON.parent.is_dir():
        return []
    try:
        have = read_json_file(CLAUDE_DESKTOP_JSON)
    except ValueError:
        return ["claude_desktop_config.json: invalid JSON"]
    want = want_mcp_json(have)
    if want is not None and want != have:
        return ["claude_desktop_config.json: basic-memory MCP server missing or changed"]
    return []


def task_action(key: str):
    """(task name, executable, arguments) of a shared server's task, or None when not configured. conhost --headless
    keeps it windowless; cmd sets the env vars because Task Scheduler actions cannot. No space before && : cmd
    keeps it in the value ("true " fails pydantic's bool parsing and the server exits)."""
    cfg, server = setup_key(key), basic_memory_server()
    if not cfg or not server:
        return None
    sets = "".join(f"set {k}={v}&& " for k, v in cfg.get("env", {}).items())
    inner = sets + f'"{server["command"]}" ' + " ".join(cfg["args"])
    return cfg["task_name"], "conhost.exe", f'--headless cmd.exe /d /s /c "{inner}"'


def live_task_action(name: str):
    """(executable, arguments) of a scheduled task's first action, or None when the task does not exist."""
    ps = (f"$t = Get-ScheduledTask -TaskName '{name}' -ErrorAction SilentlyContinue; "
          "if ($t) { $t.Actions[0] | Select-Object Execute, Arguments | ConvertTo-Json -Compress }")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, encoding="utf-8")
    if not r.stdout.strip():
        return None
    a = json.loads(r.stdout)
    return a["Execute"], a["Arguments"]


def task_drift(key: str):
    want = task_action(key)
    if not want:
        return []
    name, exe, args = want
    if live_task_action(name) != (exe, args):
        return [f"Task Scheduler: {name} (shared basic-memory server) missing or changed"]
    if not task_listening(key):
        return [f"Task Scheduler: {name} (shared basic-memory server) is not answering on port {task_port(key)}"]
    return []


def want_sidecar_json(have: dict) -> dict:
    """Handoff-watcher sidecar.json with our launch keys set. Other keys (agent_permissions that Antigravity or the
    user adds after a test run) are kept."""
    script = DEST / "skills" / "agent-handoff" / "scripts" / "antigravity_watcher.py"
    out = dict(have)
    out.update({
        "command": (shutil.which("py") or "py").replace("\\", "/"),
        "args": ["-3", str(script).replace("\\", "/")],
        "restart_policy": "always",
        "display_name": "Agent handoff watcher",
        "description": "Starts an Antigravity conversation when a project on the watch list gets an open "
                       ".handoff/ brief addressed to Antigravity (agent-handoff skill).",
    })
    return out


# Files outside ~/.claude that the bridge manages: (path, function giving the wanted JSON from the current JSON).
BRIDGE_JSON = ((GEMINI_SKILLS_JSON, want_skills_json), (GEMINI_MCP_JSON, want_mcp_json),
               (GEMINI_SIDECAR_JSON, want_sidecar_json))


def bridge_drift():
    """Drift findings for the agent-bridge files outside ~/.claude."""
    found = []
    if CODEX_AGENTS.parent.is_dir():
        have = CODEX_AGENTS.read_text(encoding="utf-8").replace("\r\n", "\n") if CODEX_AGENTS.is_file() else ""
        if merge_block(have) != have:
            found.append("~/.codex/AGENTS.md: agent-bridge block missing or changed")
    if GEMINI_CONFIG.is_dir():
        for path, want_fn in BRIDGE_JSON:
            name = path.relative_to(GEMINI_CONFIG).as_posix()
            try:
                have = read_json_file(path)
            except ValueError:
                found.append(f"~/.gemini/config/{name}: invalid JSON")
                continue
            want = want_fn(have)
            if want is not None and want != have:
                found.append(f"~/.gemini/config/{name}: our entry is missing or changed")
    return found
