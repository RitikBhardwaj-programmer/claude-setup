# Model data for routing cards

Source: [Artificial Analysis](https://artificialanalysis.ai/) model pages (`/models/<slug>`), Intelligence Index **v5.1.1**, and [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing). Fetched **2026-12-29**. Numbers are API prices; on a subscription plan (Pro, Max) they map roughly to how fast the 5-hour and weekly usage limits are used up.

Compare models only within one index version. The scores this file had before (v5 and v5.0.1, October and November) are not comparable with this table.

| Model | Max | Xhigh | High | Medium | Low | Cost per index task (max) | Output tokens per task (max) |
|---|---|---|---|---|---|---|---|
| Claude Opus 5.6 | 65 (#1 of 73) | 62 | 61 | 59 | 59 | $11.54 | 200k |
| Claude Fable 5.2 | 62 (#3 of 73) | 59 | 58 | 54 | 51 | $32.67 | 334k |
| Claude Sonnet 5.6 | 59 (#8 of 73) | 57 | 54 | 49 | 46 | $7.96 | 223k |
| Claude Haiku 5.5 | 34 (#10 of 36) | 31 | 26 | 22 | 17 | $2.28 | 281k |

The pages give the cost per task at max effort only.

| Model | Price per 1M tokens in / out | Cache hit | Default effort |
|---|---|---|---|
| Claude Opus 5.6 | $4 / $20 | 0.05× input ($0.20) | medium |
| Claude Fable 5.2 | $8 / $40 | 0.025× input ($0.20) | high |
| Claude Sonnet 5.6 | $2 / $10 | 0.05× input ($0.10) | medium |
| Claude Haiku 5.5, prompt ≤100K | $0.10 / $0.50 | 0.1× input ($0.01) | medium |
| Claude Haiku 5.5, prompt >100K | $0.50 / $2.50 | 0.1× input ($0.05) | medium |

All four have a 1M-token context window. Default efforts: [models overview](https://platform.claude.com/docs/en/about-claude/models/overview). It says to start with Opus 5.6 for most workloads, and to use Fable 5.2 when Opus 5.6 at higher effort still falls short.

What this means for routing (inference from the tables):
- **Opus 5.6 beats Fable 5.2 at every effort level**, by 3 to 8 points, at half the input and output price (a cache hit costs the same). At max, Fable costs about 2.8× more per task. Do not put Fable in a card by default. Keep it as a second try when Opus at high or xhigh failed on a hard reasoning task. On Pro, Fable runs only through usage credits ([claude.com/pricing](https://claude.com/pricing)), and a call without credits fails with HTTP 429 "requires usage credits" (seen 2026-12-05).
- **Opus 5.6 loses little at lower effort:** 59 at low and at medium, against 65 at max. Use high or xhigh for quiet-failure work (design, security, hard debugging) and medium for the rest.
- **Do not run Sonnet at max.** Opus at medium has the same score (59). Its cost per task is not published, so "cheaper" is not proven. If a phase needs more than Sonnet at high gives, use Opus.
- **Sonnet drops faster with effort:** 54 at high, 49 at medium, 46 at low. Sonnet at medium fits a clear plan whose failures are loud (tests). If the plan has gaps, use Sonnet at high or Opus at medium.
- **Haiku costs about 3.5× less per task than Sonnet at max** ($2.28 vs $7.96) and scores much lower. Use it for search, reading and mechanical work, where its output is easy to check. Its price goes up 5× when a prompt passes 100K tokens.
- **Effort moves cost a lot.** The only measured pair is older (Opus 5.5 on index v5, 2026-10-30): $10.04 per task at max and $0.98 at low.

Older coding data (2026-10, before the 5.6 models):
- FrontierCode 2.0 (AA, private coding tasks): Opus 5.5 46%, Sonnet 5.5 42%.
- Terminal-Bench 4.0 (vendor-reported, Anthropic launch posts): Sonnet 5.5 70.6%, Opus 5.5 66.4%, Fable 5.1 55.8%, Haiku 5.5 39.2%.

## Refresh rule
Refresh this file when it is older than 60 days, when a new Claude model appears, or when Artificial Analysis releases a new index version. Fetch `https://artificialanalysis.ai/models/<slug>` (`claude-opus-5-6`, `claude-sonnet-5-6`, `claude-fable-5-2`, `claude-haiku-5-5`); each page's model table lists every effort level. Fetch the pricing page too, then update the tables and the date. For a new model, also check its context cap (`SKILL.md`, step 5).
