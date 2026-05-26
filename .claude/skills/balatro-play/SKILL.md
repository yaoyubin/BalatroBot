---
name: balatro-play
description: Drive a live Balatro run via the balatrobot JSON-RPC mod — Claude Code is the player. Use this when the user wants to actually play a game (not run the bot strategies). Supports BATCH mode via `logs/cc-runs/queue.txt`: if no seed is given, auto-picks the next un-played seed from the queue and appends to `done.txt` after the game. Designed for "1 game per fresh conversation, then /clear, then next game". Triggers (EN/CN) — "play balatro", "打一局 balatro", "用 claude code 打 balatro", "玩一局", "balatro 新一局", "start a balatro run", "drive a balatro game".
---

# Playing Balatro through Claude Code

You are the player. The game runs in Balatro.exe; you talk to it via JSON-RPC at `127.0.0.1:12346` through the Python client at `src/bot/client.py`. Each decision is: **inspect state → think (do the chip × mult math) → emit one RPC → read new state → repeat**. You hold the "game memory" (which Glass cards are still in deck, what blinds you've skipped, when Seltzer expires) in your conversation context — there's no persistent layer below you.

The tactical lessons live in memory files; this skill is the *workflow*.

## Step 0 — pick the seed (BATCH MODE)

If the user gave you a specific seed (e.g., `/balatro-play OPUS47CC`), use that.

**Otherwise**, you're in batch mode — pick the next un-played seed:

```bash
# Read the first queued seed that isn't in done.txt yet
python -c "
done = set(open('logs/cc-runs/done.txt').read().split())
for s in open('logs/cc-runs/queue.txt'):
    s = s.strip()
    if s and s not in done:
        print(s); break
else:
    print('QUEUE_EMPTY')
"
```

If output is `QUEUE_EMPTY`, tell the user all queued seeds are done and stop (suggest they run an analysis pass over `logs/cc-runs/*.md`).

Once you have the seed, **announce it to the user** ("Playing seed XXX — round N/10 of the queue") so they know what's running. The chosen seed is `<SEED>` everywhere below.

## Knowledge files to load before deciding

These are stored as project memory and may already be in context. If not, read them once at the start of the run:

- [memory/project_balatro_lessons_from_play.md](C:\Users\Yao\.claude\projects\C--Codes-BalatroBot\memory\project_balatro_lessons_from_play.md) — high-ROI patterns, S-tier tags, boss debuff cookbook, late-game ceiling break
- [memory/project_balatrobot_mod_quirks.md](C:\Users\Yao\.claude\projects\C--Codes-BalatroBot\memory\project_balatrobot_mod_quirks.md) — RPC field paths (modifier.edition not .edition!), mechanical edge cases (Glass fires once/hand, Steel unverified)
- [memory/project_balatro_strategy_archetypes.md](C:\Users\Yao\.claude\projects\C--Codes-BalatroBot\memory\project_balatro_strategy_archetypes.md) — 5 named build patterns (Pair-stack, Flush, Straight, Money, Enhancement) — commit to one, don't drift

## Step 1 — health check, start the run, init the log file

Verify the mod server is up. If `curl 127.0.0.1:12346` returns any HTTP code, the server is up (even 405 = wrong method = server alive). If it times out:

```
.\scripts\serve.ps1     # in a separate terminal, in the BalatroBot project
```

Then start a fresh game with the seed from Step 0:

```python
uv run python -c "
from bot.client import BalatroClient
c = BalatroClient()
c.menu()                                            # reset to menu if a game is in progress
s = c.start(deck='RED', stake='WHITE', seed='<SEED>')
print(s.get('state'), s.get('ante_num'), s.get('seed'), s.get('money'))
"
```

Default to **RED deck + WHITE stake** unless the user specifies. RED gives +1 discard which makes early antes much smoother.

**Initialize the per-seed log** at `logs/cc-runs/<SEED>.md` (create or overwrite — fresh run, fresh log):

```python
from datetime import datetime
header = f'''# Run <SEED>
- Started: {datetime.now().isoformat(timespec="seconds")}
- Deck: RED, Stake: WHITE
- Strategy plan: <fill 1-2 sentences after looking at ante 1 boss / starting hand — which archetype are you aiming for and why>

## Turn log
'''
open('logs/cc-runs/<SEED>.md', 'w', encoding='utf-8').write(header)
```

This markdown log is the **persistent record** of your decisions — the conversation context will be cleared after this game, so the log is the only thing analysis can read later. Keep it terse but informative.

## Step 2 — the per-turn loop

Use `scripts/inspect_state.py` as the canonical state dump — it filters to the fields that matter for the current phase:

```
uv run python -m scripts.inspect_state
```

Output is compact JSON: `phase`, `ante`, `round`, `money`, `hand`, `jokers` (indexed for rearrange), `consumables`, `blinds` (only in BLIND_SELECT), `shop` (only in SHOP including packs and vouchers), `hand_levels` (only non-default).

Then decide — but **keep the reasoning short; thinking is the single biggest token cost of a run**:

- **Scoring math = ONE line.** Identify the single best hand, write the formula once and plug numbers: `(base + cards + clever + foil) × (base_mult + bootstraps + per-card mults) × ramen × flowerpot × photo`. State the result, compare to the remaining target, done. Don't re-derive the formula or re-explain *why* each joker fires.
- **No enumeration.** Pick the best hand and commit. Do NOT write "Option A vs B vs C" walls weighing every candidate — if two plays are close, take the higher one in one sentence.
- **Mechanics are settled** (they live in the memory files): apply them, don't re-litigate them in thinking — e.g. Flower Pot counts only *scoring* cards, Photograph X2 is unreliable, Glass/held-xMult ≈ ×0.6–0.7 of tooltip, "contains Two Pair" fires on Full House too.
- **Budget ≤ ~3 sentences** of reasoning for a routine play/discard. Spend longer thinking ONLY on genuine resource/risk calls: fish-vs-bank, which discards to keep, decay-joker/Ramen budget, and boss one-shot planning.

Then dispatch one action AND log it atomically in the same Bash call (saves an extra tool call per turn):

```python
uv run python -c "
from bot.client import BalatroClient
c = BalatroClient()
s = c.play([0, 1])          # or c.discard([...]) / c.buy(card=N) / c.use(consumable=N, cards=[...]) / ...
print('round:', s.get('round'), 'money:', s.get('money'))
# Append a one-line turn log — replace T<N>, action, reasoning summary
open('logs/cc-runs/<SEED>.md','a',encoding='utf-8').write(
    f'T<N> phase={s.get(\"state\")} ante={s.get(\"ante_num\")} r={s.get(\"round_num\")} \${s.get(\"money\")} | play([0,1]) Two Pair AsKs | chips={s.get(\"round\",{}).get(\"chips\")} \\n'
)
"
```

Track `<N>` (turn counter) yourself — increment by 1 every RPC dispatch. The log line format is flexible but include: turn number, phase, ante, round, money, action with args, one-line reasoning, key result (chips / money delta / joker bought). **Also append a compact `| state:` tail carrying whatever volatile counters you're holding in your head (Step 3) whenever any are active** — e.g. `| state: Ramen X1.40, aces 2 left, skips 1, Seltzer 6h`. This mirrors your mental scratchpad into the durable log, so a context compaction (or `/clear`) can't silently lose it — and after a compaction you recover the counters by reading the log's last lines + a fresh `gamestate`.

Avoid printing full state after each action — only the deltas you need (round chips, money, new hand). Saves context tokens for the long game.

## Step 3 — what to track in your head (no in-game tracking exists for these)

Maintain a running scratchpad — but **don't keep it only in your replies; mirror it into the turn-log `| state:` tail (Step 2) every turn it changes.** The conversation can be compacted or `/clear`ed at any time; the log is the only durable copy of these counters. If you ever resume and your mental scratchpad is gone, rebuild it from the last few log lines + a fresh `gamestate`. After every action, update:

| Variable | Why it matters | Got bitten by this? |
|---|---|---|
| **Decay-joker counters** | Seltzer = 10 hands, Ice Cream = 20 hands, Popcorn = 5 rounds. They EXPIRE silently — your scoring math will be wrong if you forget. | OPUS47CC lost ante 7 boss because Seltzer expired mid-Ante-7-Big and the planned 21K play scored 12K. |
| **Skip count** | Throwback gains ×0.25 per skip. If you own Throwback, track it. | — |
| **Pending tags** | Tags attach to the FIRST joker in the next shop's INITIAL roll. After skipping for a Foil/Negative/Polychrome tag, **DO NOT REROLL** until you've seen whether the initial cards include a joker. Reroll consumes the tag silently. | OPUS47CC wasted Foil + Negative + Polychrome tags by rerolling first. |
| **Enhanced cards in deck** | Glass AS, Lucky AH, Steel 2S etc. cycle back into hand after each round. Plan boss attempts around drawing them. | — |
| **Aces left in deck** | Critical for 1-hand bosses (The Needle). Count down as Aces get played. | — |

## Step 4 — checkpoint each ante with `save`

Before selecting the boss blind in each ante, save the run. If the boss attempt fails, `load` to retry with a different approach.

```python
c.save('C:/Codes/BalatroBot/logs/save-<SEED>-ante<N>.json')
# ... try boss ...
# if loss:
c.load('C:/Codes/BalatroBot/logs/save-<SEED>-ante<N>.json')
```

Note: `save`/`load` are stronger than just "retry" — you can also use them to **probe scoring math** by saving, playing a hand to see exact chip output, loading back, and playing a different hand.

## Step 5 — shop discipline (the lesson collection)

**Apply these by rote — don't re-argue the same trade-offs every shop (that's where thinking balloons):**

- **Buy priority**: planet for your main scoring hand > a new xMult joker > economy (Golden/Bootstraps) > flat +mult > filler. Commit in one line.
- **Joker-full + want a joker from a pack/tag → SELL in the shop FIRST to open a slot, THEN open the pack.** You can't sell mid-pack (lost Shoot the Moon / Flower Pot this way).
- **Hoard-mult jokers (Bootstraps/Bull)**: spending lowers them — only spend when a buy's *permanent* value beats the mult you'd lose.
- **Reroll cap 1–2/shop**; never below your money floor.
- After any buy, note your one-line clear bar ("one-shot hand ≈ X now") so you don't re-derive feasibility every blind.

Then, in order:

1. **`gamestate`** to see the initial roll. **Don't reroll first.**
2. **Check `shop.packs` and `shop.vouchers`** — these often have the highest EV in shop:
   - Spectral Pack: Hex (give joker Polychrome), Ankh (copy joker), Aura (random edition on card), Sigil/Ouija/Hieroglyph (deck transforms). Game-changing.
   - Buffoon Pack: direct joker pick from 2-3 options.
   - Tarot Pack: Magician/Justice/Strength etc. — enhance cards.
   - Voucher: PERMANENT effects (+1 discard, +1 hand size, half-price reroll, +1 joker slot, etc.). Always evaluate.
3. **If a pending edition tag exists** (skipped Foil/Negative/Polychrome/Holo last blind): look at the joker in the initial cards. If present, that joker has the tag — buy it. If no joker in initial roll, the tag is dead, accept that.
4. **Joker buy/sell**: the runner auto-rearranges via `optimal_joker_order`, but if you're driving via direct RPC (this skill), call `client.rearrange_jokers([permutation])` yourself after each joker change to position Blueprint left of any xMult target.
5. **Decay joker about to die?** Sell it this shop for its current sell value rather than letting it self-destruct for $0.
6. **Use planets / no-target tarots IN THE SHOP** (it works! `use` accepts state SHOP). This lets you see leveled hand stats before buying more planets, and chains buy-then-use.
7. **Free reroll discipline**: Chaos the Clown gives 1 free reroll per shop. After Chaos's first reroll, additional rerolls cost $5 each. Set a money floor (e.g., don't reroll below $20 unless desperate).

## Step 6 — boss debuff cookbook (quick reference; see memory for full)

| Boss | Effect | Response |
|---|---|---|
| The Hook | Discards 2 random cards per hand played | Use all discards early; play biggest patterns first |
| The Head / Wall / Plant / Club / Goad / Window | All [suit] debuffed | Discard that suit aggressively. Pair plays still work with debuffed filler. |
| The Tooth | Lose $1 per card played | Minimize cards/hand. Pair (2 cards) > Two Pair (4 cards). |
| The Needle | **Play only 1 hand** (4 discards intact!) | Use all 4 discards to fish for the strongest possible play. Plan for Pair of Aces + Glass AS = ~54K one-shot. |
| The Water | **Start with 0 discards** | Play 4 hands of whatever you draw; no fishing. |
| The Mouth | First hand sets the type for all subsequent hands | Pick the type with the highest reliable score (usually Pair). |
| The Fish | Cards drawn face down after each hand | API quirk: faces ARE visible. Just play normally. |

## Step 7 — boss-blind 1-hand play: the Pair-of-Aces ceiling math

With a Pair-stack build (Half Joker + Throwback + Foil Scholar + Odd Todd + a retrigger like Hanging Chad/Seltzer), Pair of Aces typically scores **25K-40K**. Add Glass AS and you double that. Lucky AH adds ~+20 mult avg per scoring event.

For ante 7-8 bosses (35K-70K targets), plan multi-turn:
- If 2 Aces + AS Glass in hand: pair them = single-hand clear.
- If 1 Ace + AS Glass: play AS alone (High Card with Pluto-leveled HC + Scholar + Odd Todd + Glass ×2) = ~17-25K.
- If no Ace: any odd pair (3/5/7/9) with Odd Todd = 6-15K. Need 2-3 hands.

When you don't have 2 Aces, **use all 4 discards** to fish before settling for a fallback play. Track Aces remaining in deck.

## Step 8 — beating the ante 8 boss is the WIN, then KEEP PLAYING (endless mode)

Beating the **ante 8 boss is the GOAL — that's a WIN** (you'll see `state.won == True` and the **YOU WIN!** screen). Endless mode (ante 9+) is an optional *bonus*.

🛑 **CRITICAL ORDER after the win:** the YOU WIN! overlay is up and the game is **paused**. Calling `buy`/`pack`/shop RPCs while it's up desyncs and **hard-crashes the game** (`attempt to index field 'round_eval'` → LÖVE crash → dead RPC server). You MUST dismiss the overlay first. The mod now has a **`client.endless()`** endpoint (added 2026-05) that reproduces the "Endless Mode" button (`G.FUNCS.exit_overlay_menu()`) — no human click needed. Correct sequence: **clear ante-8 boss → `cash_out()` → `endless()` → resume the normal per-turn loop.** Endless antes scale ~1.6×/ante; take the death once a boss clearly exceeds your ceiling. If you don't want endless, skip `endless()` and go to Step 9 (then `menu()`). If `client.endless()` is missing/old, fall back to asking the user to click "Endless Mode" manually before any shop RPC.

The moment you clear the ante 8 boss (`state.won == True`):

1. **Log the WIN milestone** and **mark the seed done immediately** (the goal is secured, so the batch record is safe even if the endless tail crashes the session):

   ```python
   uv run python -c "
   open('logs/cc-runs/<SEED>.md','a',encoding='utf-8').write(
     '\n## WIN -- cleared ante 8 boss (continuing into endless)\n'
     '- Won @ <chips>/<target> on <boss name>\n'
     '- Build at win: <jokers + editions, key deck enhancements, hand levels>\n'
   )
   "
   ```
   ```bash
   echo "<SEED>" >> logs/cc-runs/done.txt
   ```

2. **Tell the user**: "🏆 WON seed `<SEED>` — beat the ante 8 boss. The win is banked. Endless mode needs you to click the on-screen **Endless Mode** button manually (the RPC can't); want to continue endless, or wrap up here?"

3. **Continue endless via `cash_out()` then `endless()`.** `cash_out()` collects the win round and advances the underlying state to the ante-9 shop (overlay still up); `endless()` dismisses the overlay and unpauses. Then probe `gamestate` — you're in a real ante-9 shop — and resume Step 2's per-turn loop (save before each endless boss; take the death once a boss clearly exceeds your ceiling). NEVER issue a shop/`buy`/`pack` RPC between `cash_out()` and `endless()`. If the user declines endless, skip both and go to Step 9.

## Step 9 — post-game routine (runs on GAME_OVER / death)

When the run finally ends in **GAME_OVER** — either a loss **before** ante 8, or death in **endless** after the ante-8 win — do all of these **in order**:

1. **Append the final GAME OVER block** to `logs/cc-runs/<SEED>.md`:

   ```python
   uv run python -c "
   block = '''
   ## GAME OVER
   - Peak ante reached: <A>   (ante 8 cleared = WIN; ante 9+ = endless bonus)
   - Final round: <R>
   - Outcome: <WON ante 8, then died in endless on <blind> @ <chips>/<target>>  |  or  <LOST before ante 8 on <blind> @ <chips>/<target>, gap <X>>
   - Final jokers: <list with editions>
   - Final deck enhancements: <Glass/Steel/Lucky count>
   - Build review: <2-3 sentences — which archetype, what worked, where the (endless) ceiling hit>
   - Mistakes: <1-3 concrete decisions you'd redo>
   - New lesson (if any): <one sentence — empty if nothing new>
   '''
   open('logs/cc-runs/<SEED>.md','a',encoding='utf-8').write(block)
   "
   ```

2. **Mark the seed done if not already** (Step 8 already marks it for ante-8 wins; this covers a loss that never reached ante 8). Duplicates are harmless — the queue reader dedupes with `set()` — but the guard keeps `done.txt` clean:

   ```bash
   grep -qx "<SEED>" logs/cc-runs/done.txt || echo "<SEED>" >> logs/cc-runs/done.txt
   ```

3. **Reset the game to menu** so the next session's `c.menu()` is a no-op safe net:

   ```python
   uv run python -c "from bot.client import BalatroClient; BalatroClient().menu()"
   ```

4. **Report briefly** to the user (4-6 lines): seed, **whether the ante-8 WIN was secured**, peak endless ante reached + death cause, 1-line biggest takeaway. Then **explicitly suggest**:
   - If queue not empty: *"Run `/clear` then `/balatro-play` for the next queued seed (N done / 10)."*
   - If queue empty: *"All 10 queued seeds done. Open a fresh session and ask me to analyze `logs/cc-runs/*.md`."*

5. **Update memory only for game-changing discoveries** — most runs don't warrant a memory edit. Trigger an edit only if:
   - Mechanical surprise contradicting [project_balatrobot_mod_quirks.md](C:\Users\Yao\.claude\projects\C--Codes-BalatroBot\memory\project_balatrobot_mod_quirks.md)
   - Tactical pattern that recurs and isn't in [project_balatro_lessons_from_play.md](C:\Users\Yao\.claude\projects\C--Codes-BalatroBot\memory\project_balatro_lessons_from_play.md)
   - New build pattern not in [project_balatro_strategy_archetypes.md](C:\Users\Yao\.claude\projects\C--Codes-BalatroBot\memory\project_balatro_strategy_archetypes.md)
   - Workflow improvement → THIS skill file

   For batch runs (10 games), prefer to defer per-game memory edits; let the aggregation pass at the end synthesize patterns across all 10 logs.

## Common pitfalls (specifically how I — Claude Code — have failed before)

- **Reading edition wrong**: `joker['edition']` is None; the real field is `joker['modifier']['edition']`. Same for `enhancement`. Always go through `modifier.*`.
- **`hand` is a dict, not a list**: iterate `state['hand']['cards']`, not `state['hand']`. Same for `jokers.cards`, `consumables.cards`.
- **Forgetting Seltzer counter**: write it in your reply ("Seltzer: 7 hands left after this play") every time you use a hand with it active.
- **Two-skip-in-a-row trap**: skipping > 2 blinds straight kills your shop scaling. Track this.
- **Over-rerolling**: each reroll is $5 after Chaos's freebie. 3 rerolls = $15 = the cost of a strong joker. Set a hard limit per shop (usually 1-2).
- **Ignoring packs**: my ante-7 run lost partly because I never bought a single pack across 16 rounds. Spectrals/Buffoons are usually the strongest item in shop.
- **Math errors**: write the score formula as ONE explicit line before playing (not a multi-paragraph derivation). If observed score deviates >10% from expected, **stop and re-derive** before the next hand — something in your model is wrong and will compound. This calibration check matters MORE now that routine reasoning is kept short — it's the safety net that lets the brevity be safe.
- **Treating mod behavior as bugs prematurely**: many "this didn't work" things were actually misunderstood mechanics (tag-on-first-roll, Blueprint-copies-ability-not-edition). Before declaring something broken, check `C:\Users\Yao\AppData\Roaming\Balatro\Mods\balatrobot-1.4.1\src\lua\endpoints\<name>.lua` for the actual spec.

## Quick RPC reference (full list in `src/bot/client.py`)

| Phase | Common calls |
|---|---|
| MENU → run start | `c.menu()`, `c.start(deck, stake, seed)` |
| BLIND_SELECT | `c.select()`, `c.skip()` |
| SELECTING_HAND | `c.play([indices])`, `c.discard([indices])`, `c.use(consumable=N, cards=[...])`, `c.rearrange_hand([order])` |
| ROUND_EVAL | `c.cash_out()` |
| Post-cash | `c.next_round()` |
| SHOP | `c.buy(card=N)` / `c.buy(pack=N)` / `c.buy(voucher=N)`, `c.sell(joker=N)` / `c.sell(consumable=N)`, `c.reroll()`, `c.use(consumable=N)`, `c.rearrange_jokers([order])` |
| Pack opened (SMODS_BOOSTER_OPENED) | `c.pack(card=N, targets=[...], skip=False)` |
| Any time | `c.gamestate()`, `c.save(path)`, `c.load(path)`, `c.screenshot(path)` |
