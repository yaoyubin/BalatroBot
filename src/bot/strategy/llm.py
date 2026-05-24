"""LLM-driven strategy.

Sends the current GameState to Claude on every decision. Claude must respond by
calling the `take_action` tool — strict tool use forces a valid schema. On any
failure (API error, malformed tool args, illegal action, timeout) we fall back
to the heuristic strategy so a game never crashes mid-run.

Cost shape:
- The system prompt (Balatro rules + state schema) is frozen and cached via
  prompt_caching's `cache_control` — first call pays full price, subsequent
  calls pay ~0.1x for that portion.
- The user message is a compact JSON of the current state — uncached.
- Each call returns a single tool_use block; we never let the model emit free text.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import anthropic
from dotenv import load_dotenv

from bot.strategy.base import Action
from bot.strategy.heuristic import HeuristicStrategy

# override=True so .env always wins over any pre-existing env var. Default behavior
# leaves an empty-string `ANTHROPIC_API_KEY` (set by some launch wrappers) in place
# and causes a silent 401 instead of using the key the user put in .env.
load_dotenv(override=True)

logger = logging.getLogger(__name__)

# Hardcoded per user decision. Bump this string to change models.
MODEL_ID = "claude-sonnet-4-6"

# Pricing (USD per 1M tokens) for the cost log. Update if the model changes.
_INPUT_USD_PER_M = 3.0
_OUTPUT_USD_PER_M = 15.0
_CACHE_WRITE_MULT = 1.25  # 5-minute TTL write surcharge
_CACHE_READ_MULT = 0.1

_SYSTEM_PROMPT_PATH = Path(__file__).parent / "prompts" / "system.md"
_COST_LOG = Path("logs") / "cost.jsonl"

# All valid balatrobot RPC methods our tool can emit.
_ACTION_METHODS = [
    "play", "discard",
    "select", "skip",
    "cash_out", "next_round", "reroll",
    "buy", "sell",
    "pack", "use",
]

# Which methods are legal in each phase. Emitted in the user message so the model
# can self-steer to legal choices — strict tool enum is kept universal so the
# system+tools cache prefix never invalidates between phases.
_LEGAL_BY_PHASE: dict[str, tuple[str, ...]] = {
    "BLIND_SELECT":         ("select", "skip"),
    "SELECTING_HAND":       ("play", "discard", "use"),
    "ROUND_EVAL":           ("cash_out",),
    "SHOP":                 ("buy", "sell", "reroll", "next_round", "use"),
    "SMODS_BOOSTER_OPENED": ("pack",),
}


def _legal_methods_for(state: dict) -> tuple[str, ...]:
    """Phase legal methods, with situational hard guards.

    The model has been observed ignoring soft "never skip ante 1 round 1" prompt
    rules, so we strip `skip` at the code level when no blind has been beaten yet
    (ante==1 AND no small/big has STATUS=DEFEATED). Money + scaling are at their
    minimum and skipping forfeits the easiest round.
    """
    phase = state.get("state", "?")
    methods = _LEGAL_BY_PHASE.get(phase, _ACTION_METHODS)
    if phase == "BLIND_SELECT" and int(state.get("ante_num", 1)) == 1:
        blinds = state.get("blinds") or {}
        defeated = sum(
            1 for b in (blinds.get("small"), blinds.get("big"))
            if isinstance(b, dict) and b.get("status") == "DEFEATED"
        )
        if defeated == 0:
            methods = tuple(m for m in methods if m != "skip")
    return methods

# Single tool: model fills the relevant fields per method; we map flat -> RPC params.
# Using nullable types + all-required fields keeps strict mode happy.
_TOOL = {
    "name": "take_action",
    "description": (
        "Take exactly one action in the current Balatro turn. Use `method` to pick "
        "the action and fill only the fields relevant to that method (others are ignored). "
        "See the system prompt for which fields each method consumes."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "method":     {"type": "string", "enum": _ACTION_METHODS,
                           "description": "Which RPC to call. See system prompt for which fields each method reads."},
            "reasoning":  {"type": "string",
                           "description": "One sentence explaining the choice. For logs, not the game."},
            "cards":      {"type": ["array", "null"], "items": {"type": "integer"},
                           "description": "For play / discard / use: card indices (1-5)."},
            "card":       {"type": ["integer", "null"],
                           "description": "For buy / pack: index of the card to take."},
            "voucher":    {"type": ["integer", "null"], "description": "For buy: voucher index."},
            "pack":       {"type": ["integer", "null"], "description": "For buy: booster pack index."},
            "joker":      {"type": ["integer", "null"], "description": "For sell: joker index."},
            "consumable": {"type": ["integer", "null"],
                           "description": "For sell: consumable index. For use: which consumable to use."},
            "targets":    {"type": ["array", "null"], "items": {"type": "integer"},
                           "description": "For pack: target card indices when applying a tarot/spectral."},
            "skip":       {"type": ["boolean", "null"], "description": "For pack: skip this pack."},
        },
        "required": ["method", "reasoning", "cards", "card", "voucher", "pack",
                     "joker", "consumable", "targets", "skip"],
        "additionalProperties": False,
    },
}


def _system_blocks() -> list[dict]:
    text = _SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
    # cache_control on the last (only) block caches both tools + system together.
    return [{"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}]


def _serialize_state(state: dict) -> str:
    """Compact JSON view of the state — drop noisy fields the model doesn't need."""
    keep_top = {
        "state", "ante_num", "round_num", "money", "won",
        "round", "blinds", "hand", "jokers", "consumables",
        "shop", "vouchers", "packs", "pack", "hands",
    }
    trimmed = {k: v for k, v in state.items() if k in keep_top and v not in (None, [], {})}
    return json.dumps(trimmed, separators=(",", ":"), sort_keys=True)


def _build_user_message(state: dict, history: list[dict]) -> str:
    """Assemble the per-turn user message: memory → legal methods → state JSON.

    Memory and the legal-methods hint live in the volatile user message — they don't
    touch the cached system+tools prefix, so cache hit rate stays at ~100%.
    """
    phase = state.get("state", "?")
    legal = _legal_methods_for(state)

    parts: list[str] = []
    if history:
        lines = ["RECENT_ACTIONS (oldest first):"]
        for h in history:
            err = f"  [FAILED: {h['error']}]" if h.get("error") else ""
            reason = (h.get("reasoning") or "").strip()
            if len(reason) > 80:
                reason = reason[:80] + "..."
            lines.append(f"  - {h['phase']}: {h['method']}  // {reason}{err}")
        parts.append("\n".join(lines))

    parts.append(f"LEGAL_METHODS_THIS_TURN: {list(legal)}")
    parts.append("STATE:")
    parts.append(_serialize_state(state))
    return "\n".join(parts)


def _tool_args_to_action(args: dict) -> Action:
    """Convert the flat tool output into a balatrobot RPC Action.

    Raises ValueError if `method` is missing/unknown or required params are absent.
    """
    method = args.get("method")
    if method not in _ACTION_METHODS:
        raise ValueError(f"unknown method {method!r}")

    if method in {"play", "discard"}:
        cards = args.get("cards")
        if not isinstance(cards, list) or not cards:
            raise ValueError(f"{method} requires non-empty cards[]")
        return Action(method, {"cards": [int(c) for c in cards]})

    if method in {"select", "skip", "cash_out", "next_round", "reroll"}:
        return Action(method)

    if method == "buy":
        for key in ("card", "voucher", "pack"):
            v = args.get(key)
            if v is not None:
                return Action("buy", {key: int(v)})
        raise ValueError("buy requires exactly one of card/voucher/pack")

    if method == "sell":
        for key in ("joker", "consumable"):
            v = args.get(key)
            if v is not None:
                return Action("sell", {key: int(v)})
        raise ValueError("sell requires exactly one of joker/consumable")

    if method == "pack":
        if args.get("skip") is True:
            return Action("pack", {"skip": True})
        params: dict[str, Any] = {}
        if args.get("card") is not None:
            params["card"] = int(args["card"])
        if args.get("targets") is not None:
            params["targets"] = [int(t) for t in args["targets"]]
        if not params:
            raise ValueError("pack requires card / targets / skip")
        return Action("pack", params)

    if method == "use":
        consumable = args.get("consumable")
        if consumable is None:
            raise ValueError("use requires consumable index")
        params = {"consumable": int(consumable)}
        if args.get("cards") is not None:
            params["cards"] = [int(c) for c in args["cards"]]
        return Action("use", params)

    raise ValueError(f"unhandled method {method!r}")  # pragma: no cover


def _log_cost(phase: str, usage: anthropic.types.Usage | None, action: str, reason: str | None) -> None:
    _COST_LOG.parent.mkdir(exist_ok=True)
    input_t = getattr(usage, "input_tokens", 0) or 0
    output_t = getattr(usage, "output_tokens", 0) or 0
    cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    est_usd = (
        input_t * _INPUT_USD_PER_M / 1_000_000
        + cache_write * _INPUT_USD_PER_M * _CACHE_WRITE_MULT / 1_000_000
        + cache_read * _INPUT_USD_PER_M * _CACHE_READ_MULT / 1_000_000
        + output_t * _OUTPUT_USD_PER_M / 1_000_000
    )
    entry = {
        "ts": time.time(),
        "phase": phase,
        "model": MODEL_ID,
        "input_tokens": input_t,
        "output_tokens": output_t,
        "cache_write": cache_write,
        "cache_read": cache_read,
        "est_usd": round(est_usd, 6),
        "action": action,
        "fallback_reason": reason,
    }
    with _COST_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


class LLMStrategy:
    """Pure LLM strategy with heuristic fallback on any failure."""

    def __init__(self, client: anthropic.Anthropic | None = None,
                 fallback: Any | None = None,
                 max_tokens: int = 2048,
                 history_size: int = 10) -> None:
        # max_tokens=2048: gives headroom for the model's pre-tool reasoning text
        # plus the full tool_use JSON. We saw 512 truncate the tool_use mid-emission
        # on real runs, producing {"method": "play"} with no `cards` -> bad_args.
        # history_size=10: balatrollm's choice — long enough to maintain build coherence
        # across a SHOP visit, short enough to keep user-message tokens bounded.
        # `client=None` triggers default construction which reads ANTHROPIC_API_KEY from env.
        # Raise a clearer error if the key is missing, so users aren't confused by SDK internals.
        if client is None and not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set. Put it in .env at the project root "
                "(it's already gitignored), or export it in your shell."
            )
        self.client = client or anthropic.Anthropic()
        self.fallback = fallback or HeuristicStrategy()
        self.max_tokens = max_tokens
        self.history_size = history_size
        self._history: list[dict] = []

    def _record(self, phase: str, method: str, reasoning: str | None, error: str | None) -> None:
        self._history.append({
            "phase": phase, "method": method,
            "reasoning": reasoning or "", "error": error,
        })
        if len(self._history) > self.history_size:
            self._history = self._history[-self.history_size:]

    def notify_dispatch_error(self, action: Action, exc: Exception) -> None:
        """Runner hook: the game rejected our last action. Push the rejection into
        history so next turn's prompt shows it and the model can self-correct.
        Without this, the model would re-emit the same buy/sell that the game
        already refused (joker slots full, can't afford, etc.).
        """
        # The last history entry is the action we just tried. Annotate it with the
        # rejection rather than appending a new entry (would push out useful context).
        if self._history and self._history[-1]["method"] == action.method:
            self._history[-1]["error"] = f"game_rejected: {exc}"
        else:
            self._history.append({
                "phase": "(post-dispatch)", "method": action.method,
                "reasoning": "(game rejected)", "error": f"game_rejected: {exc}",
            })
            if len(self._history) > self.history_size:
                self._history = self._history[-self.history_size:]

    def decide(self, state: dict) -> Action:
        phase = state.get("state", "?")
        user_msg = _build_user_message(state, self._history)

        try:
            response = self.client.messages.create(
                model=MODEL_ID,
                max_tokens=self.max_tokens,
                system=_system_blocks(),
                tools=[_TOOL],
                tool_choice={"type": "tool", "name": "take_action"},
                messages=[{"role": "user", "content": user_msg}],
            )
        except (anthropic.APIConnectionError, anthropic.APITimeoutError) as e:
            return self._fallback(state, phase, None, "network", str(e))
        except anthropic.RateLimitError as e:
            return self._fallback(state, phase, None, "rate_limit", str(e))
        except anthropic.APIStatusError as e:
            return self._fallback(state, phase, None, f"api_{e.status_code}", str(e))

        # Force-tool-choice means we expect exactly one tool_use block.
        tool_blocks = [b for b in response.content if b.type == "tool_use" and b.name == "take_action"]
        if not tool_blocks:
            return self._fallback(state, phase, response.usage, "no_tool_use",
                                  f"stop_reason={response.stop_reason}")

        args = tool_blocks[0].input or {}
        try:
            action = _tool_args_to_action(args)
        except (ValueError, TypeError, KeyError) as e:
            return self._fallback(state, phase, response.usage, "bad_args", f"{e}; args={args}")

        # Reject illegal-for-phase methods at this layer too — if the model picks
        # `play` during SHOP (or `skip` at ante 1 round 0), fall back rather than
        # dispatch a guaranteed-bad-or-harmful RPC.
        legal = _legal_methods_for(state)
        if action.method not in legal:
            return self._fallback(state, phase, response.usage, "illegal_method",
                                  f"{action.method} not in {legal} for phase {phase}")

        _log_cost(phase, response.usage, action.method, reason=None)
        self._record(phase, action.method, args.get("reasoning"), error=None)
        return action

    def _fallback(self, state: dict, phase: str,
                  usage: anthropic.types.Usage | None,
                  reason: str, detail: str) -> Action:
        logger.warning("LLM strategy fallback (%s): %s", reason, detail)
        action = self.fallback.decide(state)
        _log_cost(phase, usage, action.method, reason=reason)
        # Record the FAILURE in history so the next turn's LLM call sees what
        # went wrong and can self-correct. This is balatrollm's trick — without
        # it the model keeps making the same bad call.
        self._record(phase, action.method, reasoning=f"(fallback after {reason})",
                     error=f"{reason}: {detail[:120]}")
        return action
