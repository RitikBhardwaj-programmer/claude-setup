---
title: <YYYY-MM-DD> <topic>
type: retro
author: ai
covers_since: <ISO time with zone>
covers_until: <ISO time with zone>
---

# Setup retro <YYYY-MM-DD>: <topic>

## TL;DR
<2–3 sentences: biggest friction, what was fixed, what is still open.>

## Evidence
- Window: <since> → <until>; <N> sessions, <N> tool calls, <N> errored results, <N> rejections.
- Sources: current session, `scan_sessions.py`, vault notes <list>.

## Measurements (4 weeks to <previous retro date> vs since then)
`quality_proxies.py` (signal table and confounders):
```
<paste>
```
`tokens_by_period.py` (whole output):
```
<paste>
```
Reading: <1–3 sentences: what moved, and whether the project or model mix explains it.>

## Still open (from earlier retros, and today's findings beyond the first 3)
| From | Finding | Still true? | Decision |
|---|---|---|---|
| <YYYY-MM-DD #n> | <symptom> | <yes / done / no longer true> | proposed, awaiting approval / approved, not built / built, not merged / built / rejected / not ranked |

## New findings (at most 3)
| # | Finding | Evidence | Root cause | Change | Target | Decision |
|---|---|---|---|---|---|---|
| 1 | <symptom> | <counts, example> | <cause> | <fix> | <CLAUDE.md / skill / hook / vault> | built / approved, not built / rejected / deferred |

## Built and verified
- <item> — <files> — <how it was tested, result> — <commit>

## Rejected or deferred (do not re-propose without new evidence)
- <item> — <reason>

## Open items
- <next step>
