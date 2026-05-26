# BalatroBot

A Python bot that plays Balatro via the [coder/balatrobot](https://github.com/coder/balatrobot) mod's JSON-RPC API.

## Quick start

```powershell
# 1. Start Balatro with the balatrobot mod loaded
.\scripts\serve.ps1

# 2. In another terminal, run the bot
uv run python -m scripts.play                        # heuristic (default, free)
uv run python -m scripts.play --strategy llm         # Claude Sonnet 4.6 (needs API key)
```

> If `.\scripts\serve.ps1` errors with "execution policy", run
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.
> Works on both Windows PowerShell 5.1 (`powershell.exe`) and PowerShell 7 (`pwsh`).

The `serve.ps1` wrapper exists because upstream `uvx balatrobot serve` cannot
auto-detect Balatro outside the default Steam location and silently ignores
`BALATROBOT_BALATRO_PATH`. The wrapper injects `--love-path` / `--lovely-path`
for you.

## Modes

- `scripts/bot-mode.ps1`     — enable Lovely/Steamodded/balatrobot (achievements disabled)
- `scripts/vanilla-mode.ps1` — disable mods, play vanilla (achievements restored)

If your Balatro install isn't at the Steam default, set one env var that
`serve.ps1` and the mode-switch scripts all use:

```powershell
setx BALATROBOT_BALATRO_PATH "E:\Games\steamapps\common\Balatro"   # your path here
```

(Open a new PowerShell after `setx` for it to take effect.)

## Strategy layers

1. **Heuristic** (`src/bot/strategy/heuristic.py`) — rule-based, fast, deterministic, free.
2. **LLM** (`src/bot/strategy/llm.py`) — `claude-sonnet-4-6` via Anthropic SDK. Strict tool use forces a valid action every turn; any failure (API error, malformed args, illegal action) silently falls back to the heuristic so a game never crashes. Frozen system prompt is cached, so token cost per turn after the first call is dominated by the state JSON (~0.1× input pricing on cached portion).
3. **Hybrid** (planned) — heuristic for routine play, LLM for high-leverage decisions (jokers, vouchers, boss blinds).

### LLM setup

1. Copy `.env.example` → `.env`
2. Put your key in: `ANTHROPIC_API_KEY=sk-ant-...`
3. `.env` is gitignored. The strategy reads it on import via `python-dotenv`.

Each LLM call is logged to `logs/cost.jsonl` with token counts and an estimated USD cost. Fallbacks are logged with `fallback_reason`.

See `~/.claude/plans/balatro-play-bot-bot-https-github-com-c-optimized-clock.md` for the full plan.

## Roadmap / TODO

- **`scripts/score.py` — scoring estimator for the `balatro-play` skill** (the Claude-Code-as-player workflow in `.claude/skills/balatro-play`, distinct from the Python strategies above). Moves chip×mult estimation out of the model's "thinking" and into code: read the current `gamestate` (jokers/editions, `hand_levels`, money for Bootstraps, current Ramen value, boss effect) and print the predicted score per candidate hand type, so the player just checks "≥ target". Goal is to cut output tokens **and** improve accuracy.
  - **Build it as a conservative lower-bound, not a precise engine.** Replicating Balatro's exact scoring pipeline is hard — live hand-math repeatedly mispredicts Photograph / Glass / held xMults. Discount uncertain multipliers to ~×0.6–0.7 of tooltip (see the calibration notes in `memory/project_balatrobot_mod_quirks.md`); only treat "≥ target on the discounted bound" as a safe one-shot. A precise-but-subtly-wrong calculator is *worse* than honest hand-math because it invites blind trust.
  - Compute the reliable chain exactly: base hand level, card chips, flat additive mults (Bootstraps), reliable flat xMults (Polychrome, Ramen), Clever/Foil chips. Model boss effects (Flint halves base; suit/face debuffs zero those scoring cards; Cerulean Bell forced card). Note Flower Pot counts only *scoring* cards. Field paths: `modifier.edition`, `modifier.enhancement`, `state.debuff`, `state.highlight`.
  - Keep the skill's ">10% observed-vs-predicted → stop and re-derive" calibration check; log actual-vs-predicted each play and fix the script when it drifts; use `save`/`load` to measure true scores. Ship the deterministic-chain version first, calibrate against one real run, then decide whether to expand.
- **Hybrid strategy** (see Strategy layers above) — heuristic for routine play, LLM for high-leverage decisions (jokers, vouchers, boss blinds).

## Troubleshooting

Logs live under `C:\Users\<you>\logs\<timestamp>\12346.log` (relative to wherever
you ran `serve.ps1`). The last 80 lines usually pin down mod-load failures.

### `Balatro executable not found: C:\Program Files (x86)\Steam\...`
The CLI fell through to its hard-coded default. Either run `serve.ps1` (it
passes the right flags) or pass `--love-path` / `--lovely-path` yourself.
Note: `BALATROBOT_BALATRO_PATH` is read by `config.py` but shadowed by
Typer's auto-detected CLI default — setting the env var alone is **not**
enough.

### `Mod balatrobot was unable to load: Missing Dependencies: Steamodded (>=1.*)`
Upstream `balatrobot.json` declares `Steamodded (>=1.*)`, which Steamodded's
SemVer parser treats as rejecting prereleases like `1.0.0-beta-XXXXa`. Fix
by relaxing the constraint in
`%AppData%\Balatro\Mods\balatrobot-*\balatrobot.json`:

```json
"dependencies": ["Steamodded (>=0.9.0)"]
```

### `Found invalid metadata JSON file ... unexpected character '�' at line 1 col 1`
The JSON file has a UTF-8 BOM and Steamodded's Lua JSON parser rejects it.
Windows PowerShell 5.1's `Set-Content -Encoding UTF8` writes WITH BOM. Strip
it via .NET:

```powershell
$p = "<path to .json>"
[System.IO.File]::WriteAllText($p, (Get-Content $p -Raw), `
    (New-Object System.Text.UTF8Encoding $false))
```

### `Found invalid metadata JSON file ... .claude\settings.json` (or `.mux\mcp.jsonc`)
Harmless. Steamodded recursively scans `.json` files under every mod folder.
If you cloned the balatrobot repo, those tooling configs get false-flagged.
Delete `.claude\` and `.mux\` inside the mod folder to silence them.

### `Health check failed after 30.0s on 127.0.0.1:12346`
Game launched but the mod's HTTP server never came up. Always one of the
above mod-load failures — check the log file path printed in the error.
