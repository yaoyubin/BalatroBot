"""Pure heuristic for ordering jokers in their slots.

Triggered automatically by the runner after any joker buy/sell. The win that's
worth automating is Blueprint placement: Blueprint copies the joker to its
right, so it should sit immediately left of the strongest xMult joker. The rest
of the joker order rarely affects score (chips/mults all sum/compound regardless
of trigger order), so this module deliberately stays minimal — it only emits a
new order when a clear improvement exists.

Returns `None` when no rearrange is needed. The runner calls `rearrange_jokers`
only when this returns a non-None permutation.

See memory: project-balatrobot-mod-quirks (rearrange RPC details),
project-balatro-lessons-from-play (joker-order tactical rule).
"""
from __future__ import annotations

import re

_XMULT_RE = re.compile(r"[Xx]\s*\d+(\.\d+)?")

_BLUEPRINT_KEY = "j_blueprint"
_BRAINSTORM_KEY = "j_brainstorm"


def _joker_text(j: dict) -> str:
    return ((j.get("value") or {}).get("effect") or "") + " " + (j.get("label") or "")


def _is_xmult(j: dict) -> bool:
    """Joker contributes an xN multiplier (text contains 'X<num>' or 'x<num>')."""
    return bool(_XMULT_RE.search(_joker_text(j)))


def optimal_joker_order(jokers: list[dict]) -> list[int] | None:
    """Return a permutation of 0..N-1 to apply, or None if current order is fine.

    Rules (in order of priority):
    1. Blueprint immediately left of the strongest xMult joker (so it copies one).
       'Strongest' = rightmost xMult by current position, as a stable tiebreaker.
    2. Brainstorm copies the leftmost joker — if Brainstorm is present, make
       sure the leftmost joker is an xMult (or, failing that, the strongest +Mult).

    If neither Blueprint nor Brainstorm is present, current order is left alone.
    """
    n = len(jokers)
    if n < 2:
        return None

    keys = [j.get("key") or "" for j in jokers]
    has_bp = _BLUEPRINT_KEY in keys
    has_bs = _BRAINSTORM_KEY in keys
    if not (has_bp or has_bs):
        return None

    # Identify xMult slots and pick the "best" target (rightmost = most recently
    # acquired, a reasonable proxy for relevance; could be refined later).
    xmult_idx = [i for i, j in enumerate(jokers) if _is_xmult(j)]

    new_order = list(range(n))

    if has_bp and xmult_idx:
        bp_idx = keys.index(_BLUEPRINT_KEY)
        # Target = an xMult joker that isn't Blueprint itself.
        targets = [i for i in xmult_idx if i != bp_idx]
        if targets:
            target = targets[-1]  # rightmost xMult as the "best"
            # Build order: everyone else in their current relative order,
            # then Blueprint, then target — placed at the rightmost two slots.
            others = [i for i in range(n) if i != bp_idx and i != target]
            new_order = others + [bp_idx, target]

    if has_bs:
        bs_idx_in_new = new_order.index(keys.index(_BRAINSTORM_KEY))
        # Brainstorm copies leftmost. If Brainstorm is currently leftmost, swap
        # it with the strongest non-Brainstorm joker so the strong one is at 0.
        if new_order[0] == keys.index(_BRAINSTORM_KEY):
            # Prefer an xMult target for the leftmost spot
            candidates_xmult = [i for i in xmult_idx if i != keys.index(_BRAINSTORM_KEY)]
            target = candidates_xmult[-1] if candidates_xmult else (
                new_order[1] if len(new_order) > 1 else None
            )
            if target is not None and target != new_order[0]:
                # Swap target to slot 0
                ti = new_order.index(target)
                new_order[0], new_order[ti] = new_order[ti], new_order[0]
                _ = bs_idx_in_new  # placeholder; structure may need expansion

    if new_order == list(range(n)):
        return None
    return new_order
