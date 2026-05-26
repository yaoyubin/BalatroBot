"""Unit tests for the joker-order heuristic that the runner auto-applies after
every joker buy/sell. The heuristic returns None when no change is needed (so
the runner skips the rearrange RPC) and a permutation otherwise.
"""
from __future__ import annotations

from bot.strategy.order import optimal_joker_order


def _j(key: str, effect: str = "") -> dict:
    return {
        "key": key,
        "label": key.replace("j_", "").title(),
        "value": {"effect": effect},
    }


def test_no_blueprint_no_brainstorm_is_noop():
    jokers = [_j("j_chaos", "+50 chips"), _j("j_bus", "+10 Mult")]
    assert optimal_joker_order(jokers) is None


def test_blueprint_with_no_xmult_target_is_noop():
    # Blueprint can't usefully copy anything → don't churn the order.
    jokers = [
        _j("j_chaos"),
        _j("j_blueprint", "copies right"),
        _j("j_bus", "+10 Mult"),
    ]
    assert optimal_joker_order(jokers) is None


def test_blueprint_moves_to_left_of_xmult():
    jokers = [
        _j("j_chaos", "+50 chips"),
        _j("j_blueprint", "copies right"),
        _j("j_bus", "+10 Mult"),
        _j("j_throwback", "X2 Mult currently"),
        _j("j_half", "+20 Mult"),
    ]
    order = optimal_joker_order(jokers)
    assert order is not None
    # Blueprint ends up at slot N-2, Throwback (only xMult) at slot N-1.
    assert jokers[order[-1]]["key"] == "j_throwback"
    assert jokers[order[-2]]["key"] == "j_blueprint"


def test_already_optimal_is_noop():
    jokers = [
        _j("j_chaos"), _j("j_bus"), _j("j_half"),
        _j("j_blueprint", "copies right"),
        _j("j_throwback", "X2 Mult"),
    ]
    assert optimal_joker_order(jokers) is None


def test_multiple_xmult_picks_rightmost_as_target():
    # Rightmost xMult is treated as the most-recently-acquired / strongest target.
    jokers = [
        _j("j_blueprint", "copies right"),
        _j("j_hologram", "X0.25 Mult per Joker"),
        _j("j_throwback", "X2 Mult"),
    ]
    order = optimal_joker_order(jokers)
    assert order is not None
    assert jokers[order[-1]]["key"] == "j_throwback"
    assert jokers[order[-2]]["key"] == "j_blueprint"


def test_xmult_detection_handles_lowercase_x():
    # Some joker text uses lowercase 'x' (e.g. "x1.5 Mult").
    jokers = [
        _j("j_blueprint", "copies right"),
        _j("j_chaos", "+chips"),
        _j("j_mystery", "x1.5 Mult on Pair"),
    ]
    order = optimal_joker_order(jokers)
    assert order is not None
    assert jokers[order[-1]]["key"] == "j_mystery"
