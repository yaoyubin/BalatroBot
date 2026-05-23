# BalatroBot

A Python bot that plays Balatro via the [coder/balatrobot](https://github.com/coder/balatrobot) mod's JSON-RPC API.

## Quick start

```powershell
# 1. Start Balatro with the balatrobot mod loaded
uvx balatrobot serve

# 2. In another terminal, run the bot
uv run python -m scripts.play
```

## Modes

- `scripts/bot-mode.ps1`   — enable Lovely/Steamodded/balatrobot (achievements disabled)
- `scripts/vanilla-mode.ps1` — disable mods, play vanilla (achievements restored)

If your Balatro install isn't at the Steam default, set one env var that both
`uvx balatrobot serve` and the mode-switch scripts use:

```powershell
setx BALATROBOT_BALATRO_PATH "E:\Games\steamapps\common\Balatro"   # your path here
```

(Open a new PowerShell after `setx` for it to take effect.)

## Strategy layers

1. **Heuristic** (`src/bot/strategy/heuristic.py`) — rule-based, fast, deterministic
2. **LLM** (planned) — Claude-driven, parsed via structured output, with heuristic fallback
3. **Hybrid** (planned) — heuristic for routine play, LLM for high-leverage decisions (jokers, vouchers, boss blinds)

See `~/.claude/plans/balatro-play-bot-bot-https-github-com-c-optimized-clock.md` for the full plan.
