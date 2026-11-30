# Setup report recommendations 1–19 (plan, 2026-11-30)

## Goal
Carry out the 19 changes from the setup report (artifact 2BGUCcx9WaRUD1vdXkKBmn, section 8):
fewer forced turns, fewer always-loaded tokens, a shorter rulebook, a cheaper vault ritual, and
permanent before/after measurement. **Change date for later comparison: 2026-11-30**
(`quality_proxies.py --before-end 2026-11-29`).

## Decisions taken where the report gave a choice (change any of them before approval)
| # | Report option | Picked | Why |
|---|---|---|---|
| 1 | non-blocking hint, or delete `route_check` | Delete `route_check`. `stop_check`: block only when the vault changed and `log.md` did not (a real slip); the general "save lessons" reminder becomes a user-visible `systemMessage` | A Stop `systemMessage` reaches only the user (see doc check), so a non-blocking route hint would do nothing for the model |
| 4 | remove, or name-only | **name-only** for ambition, llm-council, dimensional-drawing, dimensional-drawing-motion, desktop-control; replace `agent_desktop_guard.py` with an `ask` permission rule | Reversible; files stay; description tokens go |
| 7 | move graphify rule into the 7 graph repos | A `CLAUDE.local.md` in each repo (still supported, per the memory docs), kept out of git with `.git/info/exclude` (local only, nothing committed) | Several of those repos are shared with teammates |
| 8 | subagents on Sonnet | `CLAUDE_CODE_SUBAGENT_MODEL=sonnet` in the env block, without `_FORCE`. A model you pass per call, or an agent's own `model:`, still wins. Explore and Plan keep their built-in model | Documented order: call parameter, then frontmatter, then the env var |
| 13 | exact example, or Grep | Drop MCP search from the SessionStart text; tell agents to Grep/Read vault files (already 313 of 392 vault reads) | The exact example is already there and still failed 13/17 |

## Doc check (claude-code-guide, code.claude.com, 2026-11-30)
- Hook `if`: goes on each hook object, not the matcher group. It takes one rule, no `&&`. It works only on PreToolUse/PostToolUse-type events.
- A Stop hook's `systemMessage` is shown to the user only. `additionalContext` and `block` both make the model take another turn.
- `@path` imports in `~/.claude/CLAUDE.md`: absolute and `~/` paths both work, with no approval dialog. Max depth is 4 hops, and spaces must be escaped.
- `CLAUDE.local.md`: still supported.
- `CLAUDE_CODE_SUBAGENT_MODEL`: needs v2.1.257 or later (installed: 2.1.296).
- Graph repos found (7): Hackathons/YatraKavach, Hackathons/paypal-retain, Hackathons/paypal-retain-backend, IBM DATATHON, IdeaProjects/X News, Networking Project, PycharmProjects/xnews-semantic-experiment.

## Stages (each one branch + PR in its repo)

### Stage A: hooks, skills, mod (claude-setup, `feature/trim-hooks-skills`) — items 1 (route), 2, 3, 4, 5, 6, 8
- `personal/settings.hooks.json`: drop the `UserPromptSubmit` pdf_router entry; add `"if": "Read(*.pdf)"` to the pretool entry; drop the `route_check` and `agent_desktop_guard` entries.
- Delete `personal/hooks/route_check.py`, `personal/hooks/agent_desktop_guard.py`; remove the `prompt` mode from `pdf_router.py`; add `ask: Bash(agent-desktop:*)`, `PowerShell(agent-desktop:*)` to `settings.permissions.json` (installer only adds allow rules today: extend it for `ask`, or note it).
- `route` skill: remove the Step 5 line about the routing-check hook.
- `mods/token-saver`: delete feature D (Explore nudge) from `register.tsx`, its tests, the plugin and marketplace descriptions.
- `settings.skill-overrides.json`: add the 5 name-only skills.
- Merge `context-handoff-deep` into `context-handoff` as a `--deep` mode; delete the deep skill folder; installer removes the old copy from `~/.claude/skills` (check how it handles removed skills).
- Item 6: the repo copy of `intuition` stays. The plugin/claude.ai copies are outside the repo: **you remove them in claude.ai → Settings → Capabilities/Skills** (I cannot).
- Item 8: add `CLAUDE_CODE_SUBAGENT_MODEL: "sonnet"` to `personal/settings.env.json`. For design work, pass `model: opus` on the Agent call.
- README, drift check, installer updated.

### Stage B: rulebook (claude-setup, `feature/slim-claude-md`) — items 7, 9, 10, 11, 12, 19
- Rewrite `CLAUDE.md` + `personal/CLAUDE.personal.md` to ~100 lines total: keep rules that change default behaviour (Windows traps, vault, ports, explanation style, STE, setup-repo flow, claim labels); delete rules that restate built-in behaviour and the Completion Checklist; move the plan template into `route`.
- Item 10: bracket rule → define each term once per reply, only in explanations, not in code/status reports.
- Item 11: medium task = one gate (route card shown with the plan, one approval); large = spec + plan. "Commit only when asked" wins over the default flow wording. One context mechanism: 200k band + `/compact`; drop the ~70% line.
- Item 19: one line: suggest `/clear` between unrelated tasks.
- Item 12: move the shared rulebook out of the repo root (`shared/CLAUDE.md`); `~/.claude/CLAUDE.md` becomes `@`-imports of the repo files (confirmed by the doc check; the installer writes this machine's repo path, so the Mac gets its own). Trade-off: a feature-branch checkout then changes live rules at once; the installer's stale-checkout warning stays.
- Item 7: remove `rules/graphify.md` from the global install; add the rule to the 7 graph repos (personal, uncommitted file).
- You review the full CLAUDE.md diff in the PR before merge.

### Stage C: Brain vault (`C:\Users\DELL\Brain`, branch) — items 1 (stop_check), 13, 14, 15, 18
- `tools/hooks/stop_check.py`: block only for the log slip; else `systemMessage`.
- `tools/hooks/session_start.py`: back to ~600 tokens; no health check per start; Grep guidance instead of `bm_search`.
- Health check moves into the weekly brain-review scheduled task.
- New `tools/index_projects.py`: regenerates the Index "Projects" list from each Overview's frontmatter; brain-review runs it instead of proposing Index refreshes.
- `tools/recall`: add 5 questions (OmniVault, courses, open source, hackathon picks, token usage); rerun; monthly scheduled task.

### Stage D: measurement (claude-setup, on `feature/quality-proxies`) — items 16, 17
- Move `scripts/quality_proxies.py` into `skills/improve-setup/scripts/`; add `tokens_by_period.py` (from the study's `measure.py`/`collect.py`, generic dates, local time zone).
- `improve-setup` retro template: run both scripts each retro.
- Item 17: `ab_replay.py`: replays 3–5 past prompts with `claude -p --output-format json` under two `CLAUDE_CONFIG_DIR`s (with/without a skill or rule), 3 runs each, compares tokens and outcome; the skill's "before keeping a new skill/rule" step points to it. Test on one tiny prompt only (real runs cost tokens).

## Risks
- Hook `if` syntax wrong → PDF routing silently stops. Verify by reading a PDF in a new session.
- `@`-imports not expanded → global rules vanish. Verify `/memory` (or the context) in a new session before deleting the copy logic.
- Name-only skills stop auto-triggering: accepted (0 uses).
- `stop_check` change means lessons are saved less often: watch the vault log count in the next retro.

## Verification
- Each stage: installer, `check_drift.py` in sync, existing tests (`mods/token-saver` tests, `hackhunt`/`jobhunt`/`youtube-transcript` tests untouched), a new session to confirm hooks/rules load.
- After 2 weeks: `quality_proxies.py --before-end 2026-11-29` and `tokens_by_period.py` for the effect.

## Routing card
| Phase | Agent | Model | Effort | Why |
|---|---|---|---|---|
| Stage A (hooks, skills, mod) | this session | opus | medium | many small edits, loud failures (installer, drift, tests) |
| Stage B (rulebook rewrite) | this session | opus | high | quiet failure: a dropped rule looks fine until it is missed |
| Stage C (vault tools) | new session, fresh, worktree-free (other repo) | sonnet | medium | self-contained, scripts with clear checks |
| Stage D (measurement scripts) | new session, fresh | sonnet | medium | ports existing scratch scripts; output checked against known numbers |
| Review of A+B diff | subagent | sonnet | high | independent eyes before PR |
Codex handoffs: none (each stage needs this setup's context; Codex CLI is installed if you want D there)
Antigravity handoffs: none
Switch needed: none
