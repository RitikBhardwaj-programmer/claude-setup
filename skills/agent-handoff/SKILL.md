---
name: agent-handoff
description: Pass work between coding agents (Claude Code, Antigravity, Codex) through a brief file in the project's `.handoff/` folder, so work moves between apps with no paste when Antigravity's own watcher sidecar is on, or one pasted line otherwise. Three modes - out (write a brief for another agent and print the line to paste), in (read the brief addressed to me, check it against git, take the writer lock, continue), return (write the result back, mark the brief done, release the lock). Use when the user says "hand this to Antigravity/Codex/Claude", "continue what Claude/Antigravity started", "pick up the handoff", "write the return", or pastes a line that names this skill. Delivers a brief through Antigravity's watcher, a headless `agy -p` run from Claude Code, or one pasted line; never reuses another app's login.
---

# agent-handoff

## Why this exists

Each app (Claude Code, Antigravity, Codex) has its own quota, and each is better at some jobs. Moving work between them loses context. A brief file in the repo carries the state. Delivery is Antigravity's watcher, a headless `agy -p` run, or one line the user pastes. Each vendor sets its own limits on starting its agent from another tool (see the rules below).

For the content of a brief (state, decisions, rejected approaches, certainty tags, no secrets), follow the structure of the `context-handoff` skill (`~/.claude/skills/context-handoff/SKILL.md`). Do not copy it here. This skill adds the file format, the lock and the three modes.

Every step below is plain "read a file, run git, write a file". Use whatever file and shell tools your app has.

## Rules (all modes)

- **One writer per file set.** Only the agent that holds `.handoff/LOCK` writes to the files named in `may_write`.
- **Missing means stop.** If something you need is missing (a file, a secret, access, a tool, a brief), say exactly what and stop. Never mock, substitute or guess.
- **Honesty.** Report failures, skipped steps and unverified claims as they are. Never show only the passing results. Mark each claim VERIFIED, ASSUMPTION or UNVERIFIED.
- **No secrets** in a brief or a return. Env var names only.
- **One command per call.** Run each shell command on its own; never chain them with `;`, `&&` or `|`. Chained commands get stricter permission review (Antigravity flags them), and one denial then hides which step failed.
- **Denied means skipped, not passed.** If the app denies a command (permission, sandbox, no approval in an unattended run), do not retry it another way or work around it. Mark that step UNVERIFIED in the return, say which command was denied, and let the sender run it.
- **Start another agent only through an allowed lane, and never reuse its login.** Two lanes exist, both run from Claude Code: `codex exec` (the `route` skill's Codex lane) and the official, unmodified `agy -p "<prompt>"` (headless Antigravity CLI). Google allows the unmodified harness through its supported interfaces, including "calling it as a tool or subagent from another harness" (https://antigravity.google/docs/faq, https://antigravity.google/terms paragraph 6; checked 2026-12-05).
  - Still forbidden by Google: using Antigravity OAuth tokens or entitlements inside other software; using the harness as a raw model proxy for another agent's loop; sharing or pooling one account. The penalty is suspension of Antigravity access, with appeal.
  - Still forbidden on the Anthropic side: do not run `claude` from inside another vendor's agent.
  - Never copy tokens or credentials between apps. Everything else goes through the user.

## Files

```
.handoff/
  2026-10-15-add-login-page.md          the brief (written by `out`)
  2026-10-15-add-login-page-return.md   the result (written by `return`)
  LOCK                                  exists only while an agent is writing
```

Brief frontmatter:

```yaml
---
from: claude            # claude | antigravity | codex
to: antigravity
status: open            # open -> claimed (by Antigravity's watcher) -> done | blocked
model: gemini-4-hydrogen-xhigh  # optional, Antigravity only: flash_lite | flash | pro | a model id
created: 2026-10-15T14:30:00+05:30
may_write:              # globs the target may change; nothing outside them
  - src/login/**
  - tests/login/**
---
```

Body: use the `context-handoff` sections that matter (objective, done / in progress / blocked, decisions and why, rejected approaches, technical context, next steps), plus these three, always:

- `## Verify` : the exact commands or checks the target runs before it reports done.
- `## If something is missing` : "Say exactly what and stop. Never mock, substitute or guess."
- `## Honesty` : "Report failures and unverified parts as they are."

`LOCK` is two lines: `agent: <name>` and `brief: <brief file name>`, plus `since: <timestamp>` as a third line. An empty `LOCK` file means no lock.

## Helper script and the Antigravity watcher

`scripts/handoff.py` in this skill's folder (`~/.claude/skills/agent-handoff/scripts/handoff.py`; run it with `py -3` on Windows, `python3` on macOS):
- `watcher-status` prints `on` or `off`.
- `watch-add <project dir>` puts a project on the watcher's list.
- `copy "<text>"` puts text on the clipboard.
- `wait <return file> [--timeout 3600]` ends when the return file exists.

**The watcher** (`scripts/antigravity_watcher.py`) is an Antigravity sidecar: Antigravity itself runs it and restarts it, after the user enables "Agent handoff watcher" in Antigravity's Automations dashboard.
- When a watched project gets a brief with `to: antigravity` and `status: open`, the watcher sets `status: claimed` and starts an Antigravity conversation with Antigravity's own `agentapi`.
- The conversation runs on the brief's `model:` value. With no `model:`, it runs on `gemini-4-hydrogen-xhigh` (Gemini 4 Hydrogen, XHigh); `agentapi`'s own default would be `flash`. An id that `agentapi` does not know runs on the flash tier with no error, so the watcher log line `STARTED model=...` shows only what was asked for.
- With the watcher, the sender only writes the file; Antigravity starts its own conversation.
- It ignores briefs that git tracks, so a cloned repo cannot start an agent.
- It waits while another agent holds `LOCK`.
- Its runs are unattended, so Antigravity auto-denies commands that are not pre-approved (2026-10-16 test: `python test_calc.py` was denied, and the agent reported Verify as skipped). Approve the usual verify commands once in Antigravity's permission settings, or the sender runs `## Verify` itself on `in`.

## First use in a project

1. Create `.handoff/` if it is missing.
2. Add `.handoff/` to the project's `.gitignore` (create the file if needed). Default is to keep briefs out of git. Ask the user once: "Commit the briefs instead?" If yes, do not ignore the folder, but still ignore `.handoff/LOCK`. (The watcher never starts committed briefs, so committed briefs always need the paste line or `agy -p`.)
3. Only before the first brief to Antigravity: ask the user once "Let Antigravity's watcher pick up briefs in this project automatically?" If yes, run `handoff.py watch-add <project dir>`. That only puts it on the watch list: the watcher's conversation can open only the folders in `~/.gemini/config/sidecars/handoff-watcher/sidecar.json` → `agent_permissions.workspace_uris`. If the project's `file:///` URI is missing there, ask the user once and add it, or the run is denied reading the brief (2026-12-03).

## Mode `out` (write a brief for another agent)

1. Name yourself (`from`) and the target (`to`). If the user did not say which agent, ask once.
2. Run `git status --short` and `git log --oneline -5`. Note the branch and any uncommitted work. Uncommitted work the target will touch is a risk: say so in the brief.
3. Refuse if `.handoff/LOCK` exists and names another agent: someone is mid-write. Tell the user and stop.
4. Write `.handoff/<YYYY-MM-DD>-<slug>.md` with the frontmatter and body above. Keep `may_write` as narrow as the task allows. Check it against the `context-handoff` checklist (state not history, certainty tags, no secrets, concrete next steps).
5. Deliver it. Start the other agent yourself only through an allowed lane: `codex exec` (the `route` skill) or headless `agy -p` (below, Claude Code only).
   - **To Antigravity: pick the route by who is present.** The watcher and `agy -p` run unattended (nobody can approve a command or answer a question); a paste runs attended (the user sits in the Antigravity chat). The brief file is the same on every route.

     | The task needs | Route |
     |---|---|
     | Reading code and writing a report or `may_write` files; no commands beyond read-only git | Watcher if on, else `agy -p` (from Claude Code, if the CLI is installed) |
     | Commands whose results it needs to keep working (fix, test, fix again) | Paste, so the user can click Allow |
     | A decision partway through | Paste, or split it into two briefs |
     | The VM, SSH, timing runs, secrets, push or publish | None: the sender does it |

     A command it only needs for `## Verify` is no reason to paste: it marks the command UNVERIFIED, and the sender runs it on `in`. No route lets the agents talk mid-task; in a paste the user is the go-between, so a task with much back-and-forth stays with the sender or is split into smaller briefs. Tell the user which route you chose and why, in one line.
   - **To Antigravity, watcher on** (`handoff.py watcher-status` prints `on` and the project is in the watch list): tell the user "Antigravity's watcher will pick this up; nothing to paste." It starts within a few seconds.
   - **To Antigravity, headless** (sender is Claude Code, watcher off or project not watched, and the task fits an unattended run): first check the CLI with `Get-Command agy` (PowerShell) or `agy --version`. If it is missing, use the watcher or the paste line instead. If it is there, run the official, unmodified CLI in the background from the project folder:

     ```
     agy -p "Run the agent-handoff skill in mode in. Brief: .handoff/<file>.md"
     ```

     Then wait for the return (step 6) and run mode `in` on it. Gotchas (https://antigravity.google/docs/cli/headless):
     - Headless reuses cached credentials. The user must log in once with an interactive `agy` first; never pass or copy tokens yourself.
     - Actions that need approval are soft-denied, and the run still exits 0. Exit code 0 is not success: read the return file, and run the brief's `## Verify` yourself.
   - **Otherwise:** build the paste line below, run `handoff.py copy "<line>"`, and tell the user it is on the clipboard: open the project in the target app and press Ctrl+V (Cmd+V). If copying fails, use your app's own clipboard tool if it has one (Claude desktop: computer-use `write_clipboard`, after the user grants clipboard access); otherwise print the line. (Gotcha, 2026-10-15: shell commands started by Claude Code desktop on Windows get "Access is denied" from the clipboard, inside and outside the sandbox.)

```
Run the agent-handoff skill in mode in. Brief: .handoff/<file>.md
```

   If the target app cannot see this skill, add: "If you cannot see the skill, read ~/.claude/skills/agent-handoff/SKILL.md and follow it."

   For a paste to Antigravity, tell the user two things: open the project folder itself as Antigravity's workspace (another workspace gets "user denied permission" on the brief), and check the model picker, because a paste runs on the model selected there, not on the brief's `model:`.
6. **Wait for the return** if your app can run a command in the background and wake you when it ends (Claude Code: a background Bash task). Run `handoff.py wait .handoff/<file>-return.md --timeout 3600` in the background, end your turn, and when it finishes run mode `in` on the return. On timeout, tell the user and check the brief's status.

## Mode `in` (continue work handed to me)

1. Find the newest file in `.handoff/` (a brief, or a `-return` file) with `status: open` (or `claimed`, which means the watcher started me for it) and `to:` equal to my agent name. A return file is only read and checked, with no lock and no `may_write`; see the end of mode `return`. If the user gave a path, use it. If none exist, say so and stop.
2. **Lock.** If `.handoff/LOCK` exists and names a different agent, refuse: print who holds it, since when, and for which brief. Stop. Only the user may clear it. If it names me, continue. Otherwise write `LOCK` with my name, the brief name and the time.
3. **Git check.** Run `git status --short`, `git branch --show-current` and `git log --oneline -10`. Compare with the brief: branch, files it calls done or in progress, commits it mentions. If they disagree, trust the repo, list the differences to the user and continue only with the part that still holds. If the repo is not a git repo, say that the check was skipped.
4. Read the files the brief names. Work only inside `may_write`. If the task needs a file outside it, stop and ask the user.
5. Do the work. Run the `## Verify` checks. Keep the brief's decisions and rejected approaches unless you find evidence against them, and then say so.
6. When done or blocked, run mode `return`.

## Mode `return` (write the result back)

1. Write `.handoff/<same-name>-return.md` with frontmatter `from`, `to` (the original sender), `status: open`, `result: done` or `result: blocked`, `created`. Body:
   - What changed (files, one line each; check with `git status` and `git diff --stat`).
   - Verify results: each command, its real result, pass or fail.
   - Open issues, assumptions and anything unverified.
   - What the sender should do next.
2. Set `status: done` (or `blocked`) in the brief's frontmatter.
3. Release `.handoff/LOCK` if it names me: delete it, or, if your tools cannot delete files, overwrite it with an empty file. An empty `LOCK` counts as no lock.
4. Do not commit unless the brief or the user says to. The sender may already be waiting for this file (mode `out` step 6), and then nothing else is needed. In case it is not, run `handoff.py copy "<line>"` and print the paste line for the user to give the sender:

```
Run the agent-handoff skill in mode in. Return: .handoff/<file>-return.md
```

The sender, on `in`, reads a return file addressed to it the same way as a brief: check it against git before trusting it, then set the return file's `status: done` so the SessionStart reminder stops. (A return file is `open` until its receiver has read it. It does not take the lock.)

**Log the outcome** (sender only, once per brief, after you have checked the return and run its `## Verify` yourself if the worker could not). This measures whether handing off really saves the sender's turns:

```
handoff.py log-outcome --brief .handoff/<brief>.md --result pass|partial|redo --verify-ran yes|no --handoff-turns N --self-turns N [--redo-turns N] [--note "<one line>"]
```

- `result`: `pass` = usable as returned; `partial` = you fixed part of it; `redo` = you did it yourself.
- `verify-ran`: did the *worker* run the Verify commands itself?
- `handoff-turns`: your turns spent on this handoff (writing the brief, reading the return, verifying).
- `self-turns`: your honest estimate of the turns doing the task yourself would have taken.
- `redo-turns`: turns spent fixing or redoing it.
- Turn counts are estimates. Do not round them in the handoff's favour.

`handoff.py outcomes` prints the summary per worker. A worker whose average "saved" is near zero or negative is not worth handing work to for that kind of task.

## Before finishing, check

- Is the lock state right (held by me during work, gone after `return`)?
- Does every claim in the return match `git` and the real command output?
- Are secrets absent?
- Did I stay inside `may_write`?
