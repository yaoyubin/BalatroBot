"""Helper for Claude Code direct-play sessions.

Compactly summarizes a gamestate dict for use in agent reasoning.
Each tool call should be lean: state in, decision, action.
"""
from __future__ import annotations
import json
from typing import Any


def card_short(c: dict) -> str:
    """Short string for a hand card. e.g. 'AS' for Ace of Spades."""
    v = c.get("value", {})
    rank = v.get("rank", "?")
    suit = v.get("suit", "?")
    enh = (c.get("modifier") or {}).get("enhancement")
    ed = (c.get("modifier") or {}).get("edition")
    extra = ""
    if enh and enh != "Default Base":
        extra += f"[{enh[:3]}]"
    if ed and ed != "Default Base":
        extra += f"({ed[:3]})"
    return f"{rank}{suit}{extra}"


def joker_short(j: dict) -> str:
    name = j.get("label", "?")
    ed = (j.get("modifier") or {}).get("edition")
    sell = j.get("cost", {}).get("sell")
    extra = f"(${sell})" if sell is not None else ""
    if ed and ed != "Default Base":
        extra = f"({ed[:3]},${sell})"
    return f"{name}{extra}"


def shop_short(c: dict) -> str:
    name = c.get("label", "?")
    cost = c.get("cost", {}).get("buy")
    s = c.get("set", "?")
    return f"{name}[{s}]${cost}"


def summarize(state: dict) -> str:
    s = state.get("state", "?")
    out = [f"phase={s} ante={state.get('ante_num')} round={state.get('round_num')} $={state.get('money')}"]
    r = state.get("round") or {}
    if r:
        out.append(f"  round: chips={r.get('chips')} hands_left={r.get('hands_left')} discards_left={r.get('discards_left')} reroll=${r.get('reroll_cost')}")
    blinds = state.get("blinds") or {}
    for k in ("small", "big", "boss"):
        b = blinds.get(k) or {}
        if b:
            tag = b.get("tag_name", "")
            status = b.get("status", "")
            effect = b.get("effect", "")
            out.append(f"  {k}: {b.get('name','?')} score={b.get('score')} status={status} tag={tag} effect={effect}")
    hand = (state.get("hand") or {}).get("cards") or []
    if hand:
        out.append("  hand: " + " ".join(f"{i}:{card_short(c)}" for i, c in enumerate(hand)))
    jokers = (state.get("jokers") or {}).get("cards") or []
    if jokers:
        out.append("  jokers: " + " | ".join(f"{i}:{joker_short(j)}" for i, j in enumerate(jokers)))
    cons = (state.get("consumables") or {}).get("cards") or []
    if cons:
        out.append("  consum: " + " | ".join(f"{i}:{c.get('label','?')}" for i, c in enumerate(cons)))
    shop = (state.get("shop") or {}).get("cards") or []
    if shop:
        out.append("  shop: " + " | ".join(f"{i}:{shop_short(c)}" for i, c in enumerate(shop)))
    packs = (state.get("packs") or {}).get("cards") or []
    if packs:
        out.append("  packs: " + " | ".join(f"{i}:{shop_short(c)}" for i, c in enumerate(packs)))
    vouchers = (state.get("vouchers") or {}).get("cards") or []
    if vouchers:
        out.append("  vouch: " + " | ".join(f"{i}:{shop_short(c)}" for i, c in enumerate(vouchers)))
    pack = (state.get("pack") or {}).get("cards") or []
    if pack:
        out.append("  opened_pack: " + " | ".join(f"{i}:{shop_short(c)}" for i, c in enumerate(pack)))
    hands = state.get("hands") or {}
    if hands:
        played = {h: hands[h].get("played", 0) for h in hands}
        # show only non-zero / relevant
        played_str = ", ".join(f"{h}:lvl{hands[h].get('level',1)}/{hands[h].get('played',0)}p" for h in hands if hands[h].get('played',0) > 0 or hands[h].get('level',1) > 1)
        if played_str:
            out.append("  hand-lvls: " + played_str)
    return "\n".join(out)


if __name__ == "__main__":
    import sys
    from bot.client import BalatroClient
    c = BalatroClient()
    state = c.gamestate()
    print(summarize(state))
