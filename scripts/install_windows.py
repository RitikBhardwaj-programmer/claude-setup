"""Install this repo into ~/.claude on Windows: shared + personal parts, subagents, marketplace plugins, hooks,
setup.json, the hooks, skillOverrides and env blocks of settings.json and the agent bridge (Codex rules block, Antigravity
skills.json and basic-memory MCP entry). Everything it replaces is backed up first. Called by install.ps1.

  py -3 scripts/install_windows.py [--dry-run] [--shared-only]

Adds the permissions.allow rules of personal/settings.permissions.json that are missing and removes its 'retired'
ones (never touches other rules).
Leaves alone: other settings keys (theme, the rest of permissions...), ~/.claude/skills/synced, tools/, projects/, any
skill that is not in this repo (reported, not deleted).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from setup_lib import (BASIC_MEMORY_TASKS, BRIDGE_JSON, CLAUDE_DESKTOP_JSON, CLAUDE_JSON, CODEX_AGENTS, DEST, GEMINI_CONFIG,  # noqa: E402
                       HOME, IGNORE, LOCAL_MARKETPLACES, LOCAL_PLUGIN_DIRS, PERSONAL, local_plugin_drift, PLUGINS, agent_sources, claude_code_server, claude_mcp_drift,
                       compose_claude_md, drift, env_block, hook_sources, hooks_block, installed_plugins, is_link, merge_block,
                       missing_allow_rules, read_json_file, retired_allow_rules, retired_present, skill_overrides_block, skill_sources, stale_checkout_warning, want_mcp_json, live_task_action, task_action,
                       task_drift, task_listening, task_port, dirty_tree_note, rule_sources)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--shared-only", action="store_true", help="install only the shared part (like install.sh)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    personal = not a.shared_only
    backup = DEST / "backups" / f"pre-setup-{datetime.now():%Y%m%d-%H%M%S}"
    actions, backed = [], []

    def save(path: Path):
        if path.exists():
            # Files under ~/.claude keep their relative path; others (Codex, Antigravity) go under home/.
            inside = path.is_relative_to(DEST)
            target = backup / (path.relative_to(DEST) if inside else Path("home") / path.relative_to(HOME))
            if not a.dry_run:
                target.parent.mkdir(parents=True, exist_ok=True)
                (shutil.copytree if path.is_dir() else shutil.copy2)(path, target)
            backed.append(str(path.relative_to(DEST)) if inside else str(path))

    # 1. CLAUDE.md
    md = compose_claude_md(personal)
    live = DEST / "CLAUDE.md"
    if not live.is_file() or live.read_text(encoding="utf-8").replace("\r\n", "\n") != md:
        save(live)
        actions.append("CLAUDE.md")
        if not a.dry_run:
            live.write_text(md, encoding="utf-8", newline="\n")

    # 2. Skills
    for name, src in skill_sources(personal).items():
        dst = DEST / "skills" / name
        if is_link(dst):
            # Never delete or overwrite through a link/junction: its real folder belongs to another repo.
            print(f"SKIPPED skills/{name}: it is a link to {os.path.realpath(dst)} (managed there)")
            continue
        save(dst)
        actions.append(f"skills/{name}")
        if not a.dry_run:
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns(*IGNORE))

    # 2a. Retired paths: things the repo installed once and has removed (backed up first, then deleted)
    for rel in retired_present():
        path = DEST / rel
        save(path)
        actions.append(f"removed {rel}")
        if not a.dry_run:
            (shutil.rmtree if path.is_dir() else os.remove)(path)

    # 2b. Subagents
    for ag in agent_sources():
        dst = DEST / "agents" / ag.name
        if dst.is_file() and dst.read_bytes().replace(b"\r\n", b"\n") == ag.read_bytes().replace(b"\r\n", b"\n"):
            continue
        save(dst)
        actions.append(f"agents/{ag.name}")
        if not a.dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ag, dst)

    # 2b2. Rules (~/.claude/rules/*.md). Only files the repo owns are written; other files there are left alone.
    for name, src in rule_sources(personal).items():
        dst = DEST / "rules" / name
        if dst.is_file() and dst.read_bytes().replace(b"\r\n", b"\n") == src.read_bytes().replace(b"\r\n", b"\n"):
            continue
        save(dst)
        actions.append(f"rules/{name}")
        if not a.dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    # 2c. Marketplace plugins (needs the `claude` CLI)
    have = installed_plugins()
    if have is None:
        print("NOTE: `claude` CLI not found; install these plugins by hand: " +
              ", ".join(f"claude plugin install {p}" for p in PLUGINS))
    if have is not None:
        try:
            listed = subprocess.run([shutil.which("claude"), "plugin", "marketplace", "list"], capture_output=True,
                                    text=True, encoding="utf-8", timeout=60).stdout
        except (OSError, subprocess.SubprocessError):
            listed = ""
        for name, folder in LOCAL_MARKETPLACES.items():
            if f"❯ {name}\n" in listed.replace("\r\n", "\n"):
                continue
            actions.append(f"marketplace {name}")
            if not a.dry_run:
                r = subprocess.run([shutil.which("claude"), "plugin", "marketplace", "add", str(folder)],
                                   capture_output=True, text=True, encoding="utf-8")
                if r.returncode != 0:
                    print(f"WARNING: marketplace add failed for {name}: {(r.stderr or r.stdout).strip()}")
    for p in PLUGINS:
        if have is None or p in have:
            continue
        actions.append(f"plugin {p}")
        if not a.dry_run:
            r = subprocess.run([shutil.which("claude"), "plugin", "install", p], capture_output=True, text=True,
                               encoding="utf-8")
            if r.returncode != 0:
                print(f"WARNING: plugin install failed for {p}: {(r.stderr or r.stdout).strip()}")

    # Repo plugins already installed: refresh the cached copy when it differs from the repo.
    if have is not None and local_plugin_drift():
        claude = shutil.which("claude")
        subprocess.run([claude, "plugin", "marketplace", "update"], capture_output=True, text=True, encoding="utf-8")
        for pid in LOCAL_PLUGIN_DIRS:
            actions.append(f"plugin update {pid}")
            if not a.dry_run:
                r = subprocess.run([claude, "plugin", "update", pid], capture_output=True, text=True, encoding="utf-8")
                if r.returncode != 0:
                    print(f"WARNING: plugin update failed for {pid}: {(r.stderr or r.stdout).strip()}")
        if not a.dry_run and local_plugin_drift():
            print("WARNING: the installed token-saver copy still differs from the repo. "
                  "Bump `version` in mods/token-saver/.claude-plugin/plugin.json and run the installer again.")

    if personal:
        # 3. Hooks
        for h in hook_sources():
            dst = DEST / "hooks" / h.name
            save(dst)
            actions.append(f"hooks/{h.name}")
            if not a.dry_run:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(h, dst)
        # 4. setup.json
        sj = PERSONAL / "setup.json"
        if sj.is_file():
            save(DEST / "setup.json")
            actions.append("setup.json")
            if not a.dry_run:
                shutil.copy2(sj, DEST / "setup.json")
        # 5. settings.json: replace only the hooks, skillOverrides and env blocks; add missing permissions.allow rules
        settings_path = DEST / "settings.json"
        settings = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.is_file() else {}
        want = {"hooks": hooks_block()}
        if skill_overrides_block() is not None:
            want["skillOverrides"] = skill_overrides_block()
        if env_block() is not None:
            want["env"] = env_block()
        changed = [k for k, v in want.items() if settings.get(k) != v]
        new_rules, old_rules = missing_allow_rules(settings), retired_allow_rules(settings)
        if new_rules or old_rules:
            # add the repo's rules and drop its retired ones; the user's own permissions entries stay
            perms = dict(settings.get("permissions") or {})
            perms["allow"] = [r for r in perms.get("allow") or [] if r not in old_rules] + new_rules
            want["permissions"] = perms
            changed.append("permissions")
        if changed:
            save(settings_path)
            settings.update({k: want[k] for k in changed})
            actions.append(f"settings.json ({', '.join(changed)} block)")
            if not a.dry_run:
                settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        # warn about hook commands that point at missing files
        for event, groups in hooks_block().items():
            for g in groups:
                for hk in g.get("hooks", []):
                    for p in [x for x in hk.get("command", "").split('"') if x.lower().endswith(".py")]:
                        if not Path(p).is_file():
                            print(f"WARNING: {event} hook script not found: {p}")

        # 6. Agent bridge: rules block for Codex; shared skills and basic-memory MCP for Antigravity.
        # Antigravity documents no global rules file, so it gets the rules per project (AGENTS.md); see README.
        if CODEX_AGENTS.parent.is_dir():
            raw = CODEX_AGENTS.read_text(encoding="utf-8") if CODEX_AGENTS.is_file() else ""
            have = raw.replace("\r\n", "\n")
            new = merge_block(have)
            if new != have:
                save(CODEX_AGENTS)
                actions.append("~/.codex/AGENTS.md (agent-bridge block)")
                if not a.dry_run:
                    CODEX_AGENTS.write_text(new, encoding="utf-8", newline="\r\n" if "\r\n" in raw else "\n")
        else:
            print("NOTE: ~/.codex not found; skipped the Codex rules block.")
        if GEMINI_CONFIG.is_dir():
            for path, want_fn in BRIDGE_JSON:
                try:
                    have = read_json_file(path)
                except ValueError:
                    print(f"WARNING: {path} is not valid JSON; left alone. Fix it, then run the installer again.")
                    continue
                want = want_fn(have)
                if want is not None and want != have:
                    save(path)
                    actions.append(f"~/.gemini/config/{path.relative_to(GEMINI_CONFIG).as_posix()}")
                    if not a.dry_run:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(json.dumps(want, indent=2) + "\n", encoding="utf-8")
        else:
            print("NOTE: ~/.gemini/config not found; skipped Antigravity skills.json, MCP config and watcher sidecar.")

        # 7. basic-memory: the shared writer and reader tasks, then Claude Code's user-scope server (via the `claude`
        # CLI, which owns ~/.claude.json). Running sessions keep their old server until they restart.
        for key in BASIC_MEMORY_TASKS:
            if not task_drift(key):
                continue
            name, exe, args = task_action(key)
            actions.append(f"Task Scheduler: {name}")
            if not a.dry_run:
                # stopping the task ends conhost, not basic-memory.exe under it, which would keep the port. Match this
                # server's ports (new, and the registered one if it changed) so the other server keeps running.
                old = re.search(r"--port (\d+)", (live_task_action(name) or ("", ""))[1])
                ports = "|".join({task_port(key), *(old.groups() if old else ())})
                q = lambda s: s.replace("'", "''")  # noqa: E731  (PowerShell single-quoted string)
                ps = (f"$a = New-ScheduledTaskAction -Execute '{q(exe)}' -Argument '{q(args)}'; "
                      "$t = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; "
                      "$s = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 "
                      "-RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew "
                      "-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries; "
                      f"Stop-ScheduledTask -TaskName '{name}' -ErrorAction SilentlyContinue; "
                      "Get-CimInstance Win32_Process -Filter \"Name='basic-memory.exe'\" | Where-Object "
                      f"{{ $_.CommandLine -match 'streamable-http.*--port ({ports})(\\D|$)' }} | ForEach-Object "
                      "{ Stop-Process -Id $_.ProcessId -Force }; "
                      f"Register-ScheduledTask -TaskName '{name}' -Action $a -Trigger $t -Settings $s -Force "
                      "-Description 'Shared basic-memory server for the Brain vault (claude-setup)' "
                      f"| Out-Null; Start-ScheduledTask -TaskName '{name}'")
                r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                                   encoding="utf-8")
                if r.returncode != 0:
                    print(f"WARNING: could not register task {name}: {(r.stderr or r.stdout).strip()}")
                elif not task_listening(key, wait=45):
                    print(f"WARNING: {name} does not answer on port {task_port(key)}")
        server = claude_code_server()
        if server and server["type"] == "http" and not a.dry_run and not task_listening("basic_memory_reader"):
            print("WARNING: the shared basic-memory reader is not running; left Claude Code's MCP entry as it was.")
        elif server and claude_mcp_drift():
            claude = shutil.which("claude")
            if not claude:
                print("NOTE: `claude` CLI not found; set the basic-memory MCP server by hand (see README).")
            else:
                save(CLAUDE_JSON)
                actions.append("~/.claude.json (basic-memory MCP server)")
                if not a.dry_run:
                    subprocess.run([claude, "mcp", "remove", "basic-memory", "-s", "user"], capture_output=True)
                    r = subprocess.run([claude, "mcp", "add-json", "basic-memory",
                                        json.dumps(server), "-s", "user"],
                                       capture_output=True, text=True, encoding="utf-8")
                    if r.returncode != 0:
                        print(f"WARNING: claude mcp add-json failed: {(r.stderr or r.stdout).strip()}")
        # Claude Desktop chat: same reader entry in claude_desktop_config.json; every other key is kept.
        if CLAUDE_DESKTOP_JSON.parent.is_dir():
            try:
                have = read_json_file(CLAUDE_DESKTOP_JSON)
            except ValueError:
                have = None
                print(f"WARNING: {CLAUDE_DESKTOP_JSON} is not valid JSON; left alone. Fix it, then run the installer "
                      "again.")
            want = want_mcp_json(have) if have is not None else None
            if want is not None and want != have:
                save(CLAUDE_DESKTOP_JSON)
                actions.append("claude_desktop_config.json (basic-memory MCP server)")
                if not a.dry_run:
                    CLAUDE_DESKTOP_JSON.write_text(json.dumps(want, indent=2) + "\n", encoding="utf-8")
                    print("NOTE: Claude Desktop rewrites its config while it runs; quit it from the tray and reopen "
                          "it, then run check_drift.py.")

    print(("DRY RUN - would install: " if a.dry_run else "Installed: ") + ", ".join(actions))
    if backed and not a.dry_run:
        print(f"Backup of replaced files: {backup}")
    warning = stale_checkout_warning()
    note = dirty_tree_note()
    if note:
        print(note)
    if not a.dry_run:
        left = drift(personal)
        print("Drift check: in sync" if not left else "Drift check found:\n  - " + "\n  - ".join(left))
        print("Start a NEW Claude Code session to load changed CLAUDE.md, skills and hooks.")
        if warning:
            print(warning)
        return 1 if left else 0
    if warning:
        print(warning)
    return 0


if __name__ == "__main__":
    sys.exit(main())
