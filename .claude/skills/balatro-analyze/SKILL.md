---
name: balatro-analyze
description: Aggregate analysis across multiple Claude-Code Balatro runs in logs/cc-runs/*.md — produce a per-run table, recurring mistakes, archetype statistics, and concrete strategy-improvement candidates for the system prompt or memory files. Use after a batch of `/balatro-play` runs is complete (check `logs/cc-runs/done.txt` vs `queue.txt`). Triggers (EN/CN) — "analyze balatro runs", "汇总 balatro", "分析 10 局", "balatro 复盘", "review my balatro logs".
---

# Balatro batch run analysis

You're consolidating signal across N independent Claude-Code Balatro runs into one analysis document that can drive concrete strategy improvements.

## Step 1 — discover the runs

```bash
ls logs/cc-runs/*.md 2>/dev/null | grep -v partial_attempts | grep -v ANALYSIS
cat logs/cc-runs/queue.txt
cat logs/cc-runs/done.txt
```

If `done.txt` count < `queue.txt` count, tell the user some runs are still pending and ask whether to proceed with what's available. Each `<SEED>.md` is one run.

## Step 2 — read every log

Read each `<SEED>.md` in full (they're small, ~50-200 lines each). Extract for each run:

| Field | Where to find it |
|---|---|
| Seed | Filename or header line |
| Strategy plan declared | Header `Strategy plan:` line |
| Archetype it actually became | Infer from final jokers + hand pattern most played |
| Final ante | GAME OVER block |
| Outcome (W/L) and gap | GAME OVER block |
| Killed by (boss name) | GAME OVER block |
| Final jokers | GAME OVER block |
| Self-noted mistakes | GAME OVER `Mistakes:` |
| Self-noted new lesson | GAME OVER `New lesson:` |
| Turn count | Highest T<N> in turn log |
| Drift signal | Did "declared archetype" == "actual archetype"? |

## Step 3 — write `logs/cc-runs/ANALYSIS.md`

Structure:

```markdown
# Batch analysis — <N> runs, <DATE>

## Per-run summary table
| Seed | Declared | Actual | Ante | Outcome | Killed by | Turns | Self-mistake (1-line) |
|---|---|---|---|---|---|---|---|
| ... | ... | ... | ... | ... | ... | ... | ... |

Aggregate: win rate <X/N>, median ante <A>, archetype distribution (...).

## Recurring mistakes (mentioned in ≥2 runs)
Group self-noted mistakes by theme. For each: count, example seeds, and a *concrete behavioral fix* (something a future run could check on turn N).

## Boss debuff outcomes
Which bosses recurred and how runs handled them. Highlight any boss where ≥2 runs died — that's a cookbook gap.

## Archetype performance
For each archetype that appeared in ≥2 runs: median ante, win rate, common failure mode.

## Drift cases
Runs where declared archetype != actual. What pulled them off plan? Useful for system-prompt commitment hardening.

## Improvement candidates
Numbered list of concrete changes, each tagged with target:
1. [system.md] ...
2. [lessons-memory] ...
3. [skill] ...
4. [mod-quirks-memory] ...

Each candidate should cite ≥1 run as evidence and propose a specific edit.

## Items NOT yet conclusive
Things observed in 1 run only — log them but don't act yet. Future batches will confirm or refute.
```

## Step 4 — do NOT auto-edit memory or system.md

Surface the improvement candidates in ANALYSIS.md for the user to approve. Only edit the source files (memory or `src/bot/strategy/prompts/system.md`) after explicit user go-ahead. Wrong edits compound across future runs.

## Step 5 — report

Tell the user:
- N runs analyzed, X wins / Y losses
- Top 3 improvement candidates by impact
- Path: `logs/cc-runs/ANALYSIS.md`

Ask whether to proceed with any approved edits.
