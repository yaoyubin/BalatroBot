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

load_dotenv()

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
                 max_tokens: int = 2048) -> None:
        # max_tokens=2048: gives headroom for the model's pre-tool reasoning text
        # plus the full tool_use JSON. We saw 512 truncate the tool_use mid-emission
        # on real runs, producing {"method": "play"} with no `cards` -> bad_args.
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

    def decide(self, state: dict) -> Action:
        phase = state.get("state", "?")
        user_msg = _serialize_state(state)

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

        _log_cost(phase, response.usage, action.method, reason=None)
        return action

    def _fallback(self, state: dict, phase: str,
                  usage: anthropic.types.Usage | None,
                  reason: str, detail: str) -> Action:
        logger.warning("LLM strategy fallback (%s): %s", reason, detail)
        action = self.fallback.decide(state)
        _log_cost(phase, usage, action.method, reason=reason)
        return action
