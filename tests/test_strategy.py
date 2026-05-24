"""Unit tests for the heuristic strategy. No game required — pure functions on dict state."""
from __future__ import annotations

from bot.strategy.heuristic import (
    BOSS_BLACKLIST,
    HeuristicStrategy,
    _best_play,
    _classify,
)


def _card(rank: str, suit: str) -> dict:
    return {"value": {"rank": rank, "suit": suit, "effect": ""}, "id": 0, "key": ""}


# --- _classify ---

def test_classify_flush():
    cards = [_card(r, "H") for r in ("2", "5", "9", "J", "K")]
    assert _classify(cards) == "FLUSH"


def test_classify_straight():
    cards = [_card("5", "H"), _card("6", "D"), _card("7", "C"), _card("8", "S"), _card("9", "H")]
    assert _classify(cards) == "STRAIGHT"


def test_classify_wheel_straight():
    cards = [_card("A", "H"), _card("2", "D"), _card("3", "C"), _card("4", "S"), _card("5", "H")]
    assert _classify(cards) == "STRAIGHT"


def test_classify_royal_flush():
    cards = [_card("T", "S"), _card("J", "S"), _card("Q", "S"), _card("K", "S"), _card("A", "S")]
    assert _classify(cards) == "ROYAL_FLUSH"


def test_classify_straight_with_ten():
    # 9-T-J-Q-K — straight using "T" rank
    cards = [_card("9", "H"), _card("T", "D"), _card("J", "C"), _card("Q", "S"), _card("K", "H")]
    assert _classify(cards) == "STRAIGHT"


def test_classify_full_house():
    cards = [_card("K", "H"), _card("K", "D"), _card("K", "C"), _card("2", "S"), _card("2", "H")]
    assert _classify(cards) == "FULL_HOUSE"


def test_classify_two_pair():
    cards = [_card("K", "H"), _card("K", "D"), _card("7", "C"), _card("7", "S"), _card("2", "H")]
    assert _classify(cards) == "TWO_PAIR"


def test_classify_high_card():
    cards = [_card("2", "H"), _card("5", "D"), _card("8", "C"), _card("J", "S"), _card("A", "H")]
    assert _classify(cards) == "HIGH_CARD"


# --- _best_play ---

HANDS_FIXTURE = {
    "HIGH_CARD":      {"chips": 5,   "mult": 1, "played": 0, "level": 1},
    "PAIR":           {"chips": 10,  "mult": 2, "played": 0, "level": 1},
    "TWO_PAIR":       {"chips": 20,  "mult": 2, "played": 0, "level": 1},
    "THREE_OF_A_KIND":{"chips": 30,  "mult": 3, "played": 0, "level": 1},
    "STRAIGHT":       {"chips": 30,  "mult": 4, "played": 0, "level": 1},
    "FLUSH":          {"chips": 35,  "mult": 4, "played": 0, "level": 1},
    "FULL_HOUSE":     {"chips": 40,  "mult": 4, "played": 0, "level": 1},
    "FOUR_OF_A_KIND": {"chips": 60,  "mult": 7, "played": 0, "level": 1},
    "STRAIGHT_FLUSH": {"chips": 100, "mult": 8, "played": 0, "level": 1},
    "ROYAL_FLUSH":    {"chips": 100, "mult": 8, "played": 0, "level": 1},
}


def test_best_play_prefers_flush_over_pair():
    # Hand: 5 hearts (flush) + a pair of 2s
    hand = [
        _card("3", "H"), _card("5", "H"), _card("7", "H"), _card("9", "H"), _card("K", "H"),
        _card("2", "D"), _card("2", "C"),
    ]
    indices, key, score = _best_play(hand, HANDS_FIXTURE)
    assert key == "FLUSH"
    assert sorted(indices) == [0, 1, 2, 3, 4]
    assert score == 35 * 4


# --- HeuristicStrategy.decide ---

def test_blind_select_default():
    state = {"state": "BLIND_SELECT", "blinds": {"boss": {"status": "UPCOMING", "name": "X"}}, "money": 5}
    assert HeuristicStrategy().decide(state).method == "select"


def test_blind_skip_blacklisted_boss_when_poor():
    boss_name = next(iter(BOSS_BLACKLIST))
    state = {"state": "BLIND_SELECT", "blinds": {"boss": {"status": "SELECT", "name": boss_name}}, "money": 2}
    assert HeuristicStrategy().decide(state).method == "skip"


def test_round_eval_cash_out():
    assert HeuristicStrategy().decide({"state": "ROUND_EVAL"}).method == "cash_out"


def test_shop_buys_affordable_joker():
    state = {
        "state": "SHOP",
        "money": 20,
        "ante_num": 1,
        "shop": {"cards": [
            {"set": "JOKER", "cost": {"buy": 5, "sell": 2}},
            {"set": "JOKER", "cost": {"buy": 8, "sell": 3}},
        ]},
    }
    action = HeuristicStrategy().decide(state)
    assert action.method == "buy"
    assert action.params == {"card": 0}


def test_shop_next_round_when_broke():
    state = {
        "state": "SHOP",
        "money": 3,
        "ante_num": 1,
        "shop": {"cards": [{"set": "JOKER", "cost": {"buy": 5, "sell": 2}}]},
    }
    assert HeuristicStrategy().decide(state).method == "next_round"


def test_play_phase_picks_best_hand():
    hand = [
        _card("3", "H"), _card("5", "H"), _card("7", "H"), _card("9", "H"), _card("K", "H"),
        _card("2", "D"), _card("2", "C"),
    ]
    state = {
        "state": "SELECTING_HAND",
        "hand": {"cards": hand},
        "hands": HANDS_FIXTURE,
        "round": {"hands_left": 3, "discards_left": 3},
    }
    action = HeuristicStrategy().decide(state)
    assert action.method == "play"
    assert sorted(action.params["cards"]) == [0, 1, 2, 3, 4]


def test_play_phase_discards_weak_hand():
    # All junk, no pairs, no flush, no straight — but we have multiple hands + discards.
    hand = [
        _card("2", "H"), _card("4", "D"), _card("6", "C"), _card("8", "S"),
        _card("T", "H"), _card("J", "D"), _card("Q", "C"),
    ]
    # Make HIGH_CARD/PAIR worthless so best_play returns HIGH_CARD
    weak_hands = {**HANDS_FIXTURE, "HIGH_CARD": {"chips": 0, "mult": 0, "played": 0, "level": 1},
                  "PAIR": {"chips": 0, "mult": 0, "played": 0, "level": 1}}
    # Reclassify the hand — 2,4,6,8,10 is no straight (not consecutive), no flush, no pair → HIGH_CARD
    state = {
        "state": "SELECTING_HAND",
        "hand": {"cards": hand},
        "hands": weak_hands,
        "round": {"hands_left": 3, "discards_left": 2},
    }
    action = HeuristicStrategy().decide(state)
    assert action.method == "discard"
    assert 1 <= len(action.params["cards"]) <= 5
