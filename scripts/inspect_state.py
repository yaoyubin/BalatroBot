"""Compact human-readable dump of the current game state for live play.

Used by the `balatro-play` skill (Claude-Code-driven play) to inspect what's
on the board before deciding the next RPC. Prints only fields relevant to the
current phase to keep the output token-efficient.

Run: `uv run python -m scripts.inspect_state`
"""
from __future__ import annotations

import json
import sys

from bot.client import BalatroClient


def _card_brief(card: dict) -> str:
    v = card.get("value") or {}
    rank = v.get("rank", "?")
    suit = (v.get("suit") or "?")[0]
    mod = card.get("modifier") or {}
    enh = mod.get("enhancement")
    ed = mod.get("edition")
    seal = card.get("seal")
    extras = "".join(x for x in [
        f"[{enh}]" if enh else "",
        f"<{ed}>" if ed else "",
        f"({seal}S)" if seal else "",
    ] if x)
    return f"{rank}{suit}{extras}"


def _joker_brief(j: dict) -> dict:
    mod = j.get("modifier") or {}
    return {
        "name": j.get("label") or j.get("name"),
        "ed": mod.get("edition"),
        "eff": (j.get("value") or {}).get("effect"),
        "sell": (j.get("cost") or {}).get("sell"),
    }


def _shop_item(x: dict) -> dict:
    mod = x.get("modifier") or {}
    return {
        "name": x.get("label") or x.get("name"),
        "cost": (x.get("cost") or {}).get("buy"),
        "set": x.get("set"),
        "ed": mod.get("edition"),
        "eff": (x.get("value") or {}).get("effect"),
    }


def main() -> int:
    c = BalatroClient()
    s = c.gamestate()
    phase = s.get("state")
    out: dict = {
        "phase": phase,
        "ante": s.get("ante_num"),
        "round": s.get("round_num"),
        "money": s.get("money"),
    }

    r = s.get("round") or {}
    if r:
        out["round_info"] = {
            "hands_left": r.get("hands_left"),
            "discards_left": r.get("discards_left"),
            "chips": r.get("chips"),
            "reroll_cost": r.get("reroll_cost"),
        }

    # Hand (only useful in SELECTING_HAND)
    hand_cards = ((s.get("hand") or {}).get("cards")) or []
    if hand_cards:
        out["hand"] = [f"{i}:{_card_brief(c)}" for i, c in enumerate(hand_cards)]

    # Jokers — always include if any (need to track positions for rearrange)
    joker_cards = ((s.get("jokers") or {}).get("cards")) or []
    if joker_cards:
        out["jokers"] = {i: _joker_brief(j) for i, j in enumerate(joker_cards)}

    # Consumables
    cons_cards = ((s.get("consumables") or {}).get("cards")) or []
    if cons_cards:
        out["consumables"] = [k.get("label") or k.get("name") for k in cons_cards]

    # Blinds (in BLIND_SELECT)
    if phase == "BLIND_SELECT":
        out["blinds"] = {
            which: {
                "name": b.get("name"),
                "score": b.get("score"),
                "effect": b.get("effect"),
                "status": b.get("status"),
                "tag": b.get("tag_name"),
                "tag_effect": b.get("tag_effect"),
            }
            for which, b in (s.get("blinds") or {}).items()
        }

    # Shop (in SHOP). NOTE: in balatrobot's gamestate, `packs` and `vouchers`
    # are TOP-LEVEL keys (each a {count,limit,cards} dict), NOT nested under
    # `shop`. Reading shop.packs/shop.vouchers silently yields [] and hides
    # the highest-EV shop items. Always pull them from the top level.
    shop = s.get("shop") or {}
    packs = s.get("packs") or {}
    vouchers = s.get("vouchers") or {}
    if shop or packs or vouchers:
        out["shop"] = {
            "reroll_cost": shop.get("reroll_cost"),
            "cards": [_shop_item(x) for x in (shop.get("cards") or [])],
            "packs": [_shop_item(x) for x in (packs.get("cards") or [])],
            "vouchers": [_shop_item(x) for x in (vouchers.get("cards") or [])],
        }

    # Pack-opened (SMODS_BOOSTER_OPENED)
    pack = s.get("pack")
    if pack:
        out["pack"] = pack

    # Hand levels — only show non-default-level hands to save tokens
    hand_levels = s.get("hands") or {}
    leveled = {
        name: {"lvl": h.get("level"), "chips": h.get("chips"), "mult": h.get("mult"),
               "played": h.get("played")}
        for name, h in hand_levels.items()
        if h.get("level", 1) > 1 or h.get("played", 0) > 0
    }
    if leveled:
        out["hand_levels"] = leveled

    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
