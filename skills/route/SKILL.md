---
name: route
description: "Write a routing card (which model, effort and agent does each phase of the task) for any medium or large task before implementation starts, so paid tokens go where they add value. Use it as part of the plan, AND also when there is no plan step: at the start of any medium or large build ('build X', 'make me a report/app/processor'), and the moment a task that began small grows into medium work (more files, debugging rounds, a redesign). Also on /route or when the user asks 'which model/effort should we use', 'save tokens', 'is Opus needed for this', or 'should Codex do this part'. After the user approves the card, carry it out: start the build session or subagents at the chosen model and effort, and offer Codex handoffs. Skip for small tasks (typo, rename, one-file fix, a quick question)."
---

# Route

Paid tokens are limited. The bill is roughly **context size × number of turns × price per token ÷ chance of first-try success**. So the two biggest levers are a small context and few retries. Model price comes after those. On a subscription plan (Pro, Max) the same formula decides how fast the 5-hour and weekly usage limits run out. This skill picks a model and effort **per phase** and keeps big contexts out of expensive sessions.

Model scores and prices: `references/models.md`. Read it each time you write a card.

## The plan the card goes into
For a medium or large task, plan before editing, scaled to the task:
- **Goal** (1–3 sentences, with the spec reference if any) and **Files** that change or get created, and why.
- **Changes:** the order of steps (typically data/models → backend → frontend → integration). **Reuse:** existing code to build on.
- **Risks:** breaking changes, migrations, security, edge cases. **Verification:** tests, commands and manual checks, mapped to the acceptance criteria.
- **Assumptions and open questions.**
- **Routing card** (Steps 1–4 below). The user approves the plan and the card together, once.

## Step 1: Split the task into phases

Typical phases: **explore** (find files, read docs), **plan / design**, **build** (implement an approved plan), **mechanical** (renames, formatting, boilerplate), **review**, **research** (web or long documents). Skip the phases the task does not have.

## Step 2: Pick a model, an effort and an agent for each phase

Defaults (adjust them with `references/models.md`):

| Phase | Agent | Model | Effort |
|---|---|---|---|
| Explore | Explore subagent: a big read stays out of the main context | haiku | low |
| Plan / design, hard debugging, security | main session | opus | high (xhigh for a cross-cutting design) |
| Build an approved, clear plan | new session started from the plan, or the main session | sonnet | medium |
| Mechanical edits | subagent | haiku | low |
| Review of a medium/large diff | subagent (independent eyes) | sonnet (opus for security or tricky logic) | high |
| Long research or a separate module | Codex handoff (Step 3), else a subagent | n/a or sonnet | medium |

Rules:
- **Raise the model when failure is quiet.** If a wrong answer would look right (design, concurrency, auth, maths), use the stronger model. If a failure is loud (a test fails at once), use the cheaper one.
- **Effort is a separate dial.** High effort on a rename wastes thinking tokens. Low effort on a plan makes a shallow plan, and every later phase pays for it.
- **Switch at phase borders only.** Prompt caching (the provider stores the repeated context so re-reading it costs less) is per model. After a model switch, the next turn re-reads the whole context uncached. On Opus and Sonnet 5.6 a cache hit costs 0.05× the input price, so that uncached re-read costs ~20× more. A fresh session for the build phase avoids this, and it also starts with a small context.
- **Keep a Haiku subagent's prompt under 100K tokens.** Haiku 5.5 costs 5× more per token above 100K. For a bigger read, split it across several Haiku subagents, each with its own part.
- **Never run Sonnet at max effort.** Opus 5.6 at medium has the same index score. If a phase needs more than Sonnet at high, use Opus.
- **Check this session's own model first.** "Main session" means this session at its current price. If this session runs a stronger model or effort than a phase needs (for example opus high for a sonnet build), give that phase to a new session or a subagent, not "main session".
- **Do not use Fable by default.** Opus 5.6 scores higher at every effort, at half the input and output price. Fable is a second try after Opus at high or xhigh failed. It needs usage credits on some plans (on Pro it runs only through usage credits). If you put Fable in the card, write the fallback next to it ("fable high, else opus high"). If a Fable call fails with "requires usage credits", rerun that phase on the fallback; do not retry Fable.
- **Do not use a model that is dominated** (another model scores higher and costs less per task). See `references/models.md`.

## Step 3: Codex handoff candidates

Only if the Codex CLI is installed: `codex --version` works in Bash, or on Windows `Get-Command codex` finds it in PowerShell (npm puts it in `%APPDATA%\npm`, which Git Bash may not have on PATH). The Codex desktop app alone is not enough: `codex exec` needs the CLI. If it is missing, write "none (Codex CLI not installed: `npm i -g @openai/codex`)" in the card. Codex runs on the user's ChatGPT plan quota, not on Claude tokens. Offer a phase to Codex only when **all** of these are true:
1. It is self-contained: the brief can describe it without the repo's whole context.
2. Its result is cheap to check: a test passes, a file exists, or a short skim is enough.
3. The work is large compared with the brief: a research pass, a separate module, a second-opinion review.
4. No other agent writes the same files while it runs.

The handoff command (non-interactive): `codex exec -s <read-only|workspace-write> "<brief: goal, files, what done looks like, where to write the result>"`. Use `read-only` for reviews and questions, `workspace-write` only when it must create files. Run long jobs in the background. Check the result before you report it as done.

Windows: if every Codex shell call fails with `helper_unknown_error: setup refresh had errors`, the config has `[windows] sandbox = "elevated"` (set up by the Codex desktop app; the CLI cannot refresh it). Add `-c 'windows.sandbox="unelevated"'` to the command. Do not edit the user's `config.toml`. Expect ~15k ChatGPT-quota tokens of overhead per call, so one larger handoff beats many small ones.

## Step 3b: Antigravity handoff

Antigravity (Google AI Pro quota) is a second lane next to Codex. Claude writes a brief in `.handoff/`, and one of three routes delivers it: Antigravity's own watcher sidecar, a headless `agy -p` run from Claude Code, or a line the user pastes. Offer a phase to Antigravity when it is one of these:
- UI or browser-agent testing (Antigravity's browser agent can click through the app and check it).
- A large build phase that would burn Claude quota, with a brief that stands alone.
- A second-opinion review on Gemini or Opus 5.5, inside the Google quota.

The same four conditions as for Codex apply (self-contained, cheap to check, large compared with the brief, no other writer on those files).

Headless lane: only if the Antigravity CLI is installed (`Get-Command agy` in PowerShell, or `agy --version`, works). If it is missing, write "watcher or paste (agy CLI not installed)" in the card. Google allows running the official, unmodified harness from another harness through its supported interfaces, including headless `agy -p` (https://antigravity.google/docs/faq, https://antigravity.google/terms paragraph 6; checked 2026-12-05). Still forbidden: using Antigravity OAuth tokens or entitlements inside other software, using the harness as a raw model proxy for another agent's loop, and sharing or pooling one account (penalty: suspension of Antigravity access, with appeal).

Carrying it out: run the `agent-handoff` skill in mode `out` with `to: antigravity`. The brief file carries the context; pick the route as that skill's step 5 says:
- Watcher on: nothing to paste.
- Watcher off and the task fits an unattended run: run `agy -p "Run the agent-handoff skill in mode in. Brief: .handoff/<file>.md"` in the background.
- Attended work that needs command approvals: the paste line.

Then a background `handoff.py wait` wakes Claude when the return arrives, and Claude runs mode `in` on it. A headless run soft-denies actions that need approval and still exits 0, so check the return and run the brief's `## Verify` yourself (https://antigravity.google/docs/cli/headless).

Do not route anything through free third-party gateways (for example OmniRoute). The user parked that option on 2026-10-08 (security and data concerns).

## Step 4: Write the card into the plan

```
**Routing card**
| Phase | Agent | Model | Effort | Why |
|---|---|---|---|---|
| ... | ... | ... | ... | one short reason |
Codex handoffs: <phase, or "none">
Antigravity handoffs: <phase, or "none">
Switch needed: <"none" | "build in a new session at sonnet/medium" | "user: pick opus in the model menu">
```

Keep the card to 3–6 rows. The user approves it together with the plan.

## Step 5: Carry it out after approval

The approval of the card is the user's instruction to act on it. Do not ask again.
- **Subagents:** pass `model` and `effort` on each Agent call, as the card says.
- **Build in a new session:** use `start_session` with `initiation: "user_asked"`, `context: "fresh"`, the card's `model` and `effort`, and the approved plan as the brief (goal, files, steps, verification). That session can only use a model and effort the same as or cheaper than this one. For a cloud session, run `git remote -v` first: it needs a github.com origin, or the start fails with "cannot clone this project". The new session cannot edit files under the project's `.claude/` folder (the app blocks it: "This session only shares the folder"). It may read the plan there, but any state or progress file it must update goes outside `.claude/` (for example `docs/plans/<feature>-state.md`); name that path in the brief.
- **Context between stages (multi-stage builds in one child session):** reset context at stage boundaries, never mid-change.
  - Brief: "Keep the state file current after each step (done, in progress, decisions, next step). At the end of each stage, call `get_usage` on yourself and put `tokensUsed` and the window in your report."
  - Parent at the boundary: under ~250k tokens, send the next stage to the same child (warm cache). Over ~250k, run `clear_session` on the child (the app may ask the user to approve it), then send the next stage with "read the state file first". No tool compacts another session; the state file decides what survives the clear.
  - Rely on the child's report: the parent's own `get_usage` on the child works only while the child's process runs, and reports "unavailable" after the app lets an idle process go.
  - Auto-compact is only a safety net for one oversized stage. `get_usage` shows `contextWindow` and `autoCompactsAtPercent`. A 1M-window model with no cap grows far past 250k; cap it with `modelSettings.<model>.autoCompactWindow` (tokens) in settings, e.g. 400000. The cap is per model, so a new model starts without one: when you first route to a new model, check its cap and ask the user which value to set.
- **This session's own model:** the session tools refuse to change it (a session must not re-price its own turns). If a phase needs a **stronger** model than the current one, tell the user in one line to pick it in the model menu (CLI: `/model`, `/effort`) before that phase.
- **Codex:** after the user approves the handoff in the card, run `codex exec`.
- **Antigravity:** after the user approves the handoff in the card, run `agent-handoff` in mode `out` (watcher, headless `agy -p`, or paste line, then a background wait for the return). Run only the official, unmodified `agy` CLI, and never pass its tokens to other software.
- **Every brief** (session, subagent, Codex or Antigravity) says how the worker checks its own work before it reports done, and contains: "If something you need is missing (a file, a secret, access, a tool), say exactly what and stop. Never mock, substitute or guess." A wrong brief otherwise fails quietly. A brief for a session also contains the line "Routing: this phase follows the approved routing card in `<plan file>`", so the worker does not write a second card.
- **Canary first:** when one brief feeds several sessions, subagents or Codex jobs, start one, check its result, fix the brief if needed, then start the rest.
- **Verify after start:** after `start_session`, check the session's model and effort (`get_session`). If they differ from the card, fix it or tell the user before the work goes on.

## Step 6: Learn from the result

When a task ends, note in one line in the summary whether the card was right: "card held", "under-routed: sonnet build needed 2 retries", or "over-routed". If the user keeps a notes vault, save repeated patterns there, so later cards improve.
