"""Tests for the LLM strategy's pure logic — no live API calls.

We test:
- _tool_args_to_action: every method shape parses correctly, and bad shapes raise.
- LLMStrategy.decide: falls back to heuristic on API error, missing tool_use, or bad args.

The Anthropic client is mocked end-to-end so these run offline and in CI.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import anthropic

from bot.strategy.base import Action
from bot.strategy.llm import LLMStrategy, _build_user_message, _tool_args_to_action


# --- _tool_args_to_action ---

@pytest.mark.parametrize("args, expected", [
    ({"method": "play",       "cards": [0, 1, 2, 3, 4]},                     Action("play",       {"cards": [0, 1, 2, 3, 4]})),
    ({"method": "discard",    "cards": [0, 3]},                              Action("discard",    {"cards": [0, 3]})),
    ({"method": "select"},                                                   Action("select")),
    ({"method": "skip"},                                                     Action("skip")),
    ({"method": "cash_out"},                                                 Action("cash_out")),
    ({"method": "next_round"},                                               Action("next_round")),
    ({"method": "reroll"},                                                   Action("reroll")),
    ({"method": "buy",        "card": 2},                                    Action("buy",        {"card": 2})),
    ({"method": "buy",        "voucher": 0},                                 Action("buy",        {"voucher": 0})),
    ({"method": "buy",        "pack": 1},                                    Action("buy",        {"pack": 1})),
    ({"method": "sell",       "joker": 3},                                   Action("sell",       {"joker": 3})),
    ({"method": "sell",       "consumable": 0},                              Action("sell",       {"consumable": 0})),
    ({"method": "pack",       "skip": True},                                 Action("pack",       {"skip": True})),
    ({"method": "pack",       "card": 0},                                    Action("pack",       {"card": 0})),
    ({"method": "pack",       "card": 0, "targets": [1, 2]},                 Action("pack",       {"card": 0, "targets": [1, 2]})),
    ({"method": "use",        "consumable": 1},                              Action("use",        {"consumable": 1})),
    ({"method": "use",        "consumable": 1, "cards": [0]},                Action("use",        {"consumable": 1, "cards": [0]})),
])
def test_parses_every_method_shape(args, expected):
    got = _tool_args_to_action(args)
    assert got.method == expected.method
    assert got.params == expected.params


@pytest.mark.parametrize("args, msg", [
    ({"method": "lalala"},                          "unknown method"),
    ({"method": "play"},                            "non-empty cards"),
    ({"method": "play", "cards": []},               "non-empty cards"),
    ({"method": "buy"},                             "buy requires"),
    ({"method": "sell"},                            "sell requires"),
    ({"method": "pack"},                            "pack requires"),
    ({"method": "use"},                             "use requires"),
])
def test_rejects_bad_shapes(args, msg):
    with pytest.raises(ValueError, match=msg):
        _tool_args_to_action(args)


# --- LLMStrategy.decide fallback paths ---

def _stub_state() -> dict:
    return {
        "state": "ROUND_EVAL",  # heuristic returns Action("cash_out") here — easy to assert
        "ante_num": 1, "round_num": 1, "money": 4,
        "round": {"hands_left": 4, "discards_left": 4, "chips": 0},
    }


def _mock_client(*, content=None, exc=None) -> MagicMock:
    client = MagicMock(spec=anthropic.Anthropic)
    client.messages = MagicMock()
    if exc is not None:
        client.messages.create.side_effect = exc
    else:
        client.messages.create.return_value = SimpleNamespace(
            content=content or [],
            stop_reason="end_turn",
            usage=SimpleNamespace(
                input_tokens=10, output_tokens=5,
                cache_creation_input_tokens=0, cache_read_input_tokens=0,
            ),
        )
    return client


def test_fallback_on_api_connection_error(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = _mock_client(exc=anthropic.APIConnectionError(request=MagicMock()))
    s = LLMStrategy(client=client)
    action = s.decide(_stub_state())
    assert action.method == "cash_out"  # heuristic's ROUND_EVAL answer


def test_fallback_on_missing_tool_use(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # Response with no tool_use block → fallback
    client = _mock_client(content=[SimpleNamespace(type="text", text="I refuse")])
    s = LLMStrategy(client=client)
    action = s.decide(_stub_state())
    assert action.method == "cash_out"


def test_fallback_on_bad_tool_args(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    bad_tool = SimpleNamespace(type="tool_use", name="take_action", input={"method": "play"})
    client = _mock_client(content=[bad_tool])
    s = LLMStrategy(client=client)
    action = s.decide(_stub_state())
    assert action.method == "cash_out"


def test_happy_path_returns_llm_action(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    good_tool = SimpleNamespace(
        type="tool_use", name="take_action",
        input={"method": "cash_out", "reasoning": "round done"},
    )
    client = _mock_client(content=[good_tool])
    s = LLMStrategy(client=client)
    action = s.decide(_stub_state())
    assert action.method == "cash_out"
    assert action.params == {}


# --- per-phase legal-method gating ---

def test_illegal_method_for_phase_falls_back(tmp_path, monkeypatch):
    """Model picks `play` while in SHOP → fallback (would otherwise crash the RPC)."""
    monkeypatch.chdir(tmp_path)
    bad_tool = SimpleNamespace(
        type="tool_use", name="take_action",
        input={"method": "play", "reasoning": "wrong phase", "cards": [0, 1, 2, 3, 4]},
    )
    client = _mock_client(content=[bad_tool])
    s = LLMStrategy(client=client)
    shop_state = {
        "state": "SHOP", "ante_num": 1, "money": 3,
        "shop": {"cards": [{"set": "JOKER", "cost": {"buy": 5, "sell": 2}}]},
    }
    action = s.decide(shop_state)
    # Heuristic for SHOP with $3 money and ante 1 returns next_round (broke).
    assert action.method == "next_round"


# --- user message structure ---

def test_user_message_includes_legal_methods_and_state():
    state = {"state": "SELECTING_HAND", "round": {"hands_left": 4}, "hand": {"cards": []}}
    msg = _build_user_message(state, history=[])
    assert "LEGAL_METHODS_THIS_TURN" in msg
    assert "'play'" in msg and "'discard'" in msg
    assert "'select'" not in msg  # not legal in SELECTING_HAND
    assert "STATE:" in msg
    assert "RECENT_ACTIONS" not in msg  # empty history


def test_skip_hard_gated_in_ante_1_first_blind():
    """Real-run observation: model violated `never skip ante 1` prompt rule.
    Code now strips `skip` from LEGAL_METHODS until at least one blind defeated."""
    state = {
        "state": "BLIND_SELECT", "ante_num": 1, "round_num": 0,
        "blinds": {
            "small": {"status": "SELECT", "name": "Small Blind"},
            "big":   {"status": "UPCOMING", "name": "Big Blind"},
            "boss":  {"status": "UPCOMING", "name": "The Hook"},
        },
    }
    msg = _build_user_message(state, history=[])
    assert "'select'" in msg
    assert "'skip'" not in msg


def test_skip_allowed_after_first_blind_defeated():
    state = {
        "state": "BLIND_SELECT", "ante_num": 1, "round_num": 1,
        "blinds": {
            "small": {"status": "DEFEATED", "name": "Small Blind"},
            "big":   {"status": "SELECT", "name": "Big Blind"},
            "boss":  {"status": "UPCOMING", "name": "The Hook"},
        },
    }
    msg = _build_user_message(state, history=[])
    assert "'skip'" in msg


def test_skip_allowed_in_ante_2_plus():
    state = {
        "state": "BLIND_SELECT", "ante_num": 2, "round_num": 4,
        "blinds": {
            "small": {"status": "SELECT", "name": "Small Blind"},
            "big":   {"status": "UPCOMING", "name": "Big Blind"},
            "boss":  {"status": "UPCOMING", "name": "The Hook"},
        },
    }
    msg = _build_user_message(state, history=[])
    assert "'skip'" in msg


def test_llm_skip_in_ante_1_falls_back_to_heuristic():
    """End-to-end: model picks skip in ante 1 round 0 → illegal_method → fallback returns select."""
    bad_tool = SimpleNamespace(
        type="tool_use", name="take_action",
        input={"method": "skip", "reasoning": "tag hunting"},
    )
    client = _mock_client(content=[bad_tool])
    s = LLMStrategy(client=client)
    state = {
        "state": "BLIND_SELECT", "ante_num": 1, "round_num": 0, "money": 4,
        "blinds": {
            "small": {"status": "SELECT", "name": "Small Blind"},
            "big":   {"status": "UPCOMING", "name": "Big Blind"},
            "boss":  {"status": "UPCOMING", "name": "The Hook"},
        },
    }
    action = s.decide(state)
    assert action.method == "select"  # heuristic default in BLIND_SELECT


def test_user_message_includes_history_when_present():
    state = {"state": "ROUND_EVAL"}
    history = [
        {"phase": "BLIND_SELECT", "method": "select", "reasoning": "default", "error": None},
        {"phase": "SELECTING_HAND", "method": "play", "reasoning": "flush",   "error": None},
    ]
    msg = _build_user_message(state, history=history)
    assert "RECENT_ACTIONS" in msg
    assert "BLIND_SELECT: select" in msg
    assert "SELECTING_HAND: play" in msg


def test_user_message_marks_failed_history_entries():
    """Failed turns must be tagged so the model self-corrects."""
    state = {"state": "SELECTING_HAND", "hand": {"cards": []}, "round": {"hands_left": 1}}
    history = [{
        "phase": "SELECTING_HAND", "method": "play",
        "reasoning": "(fallback after bad_args)",
        "error": "bad_args: play requires non-empty cards[]",
    }]
    msg = _build_user_message(state, history=history)
    assert "[FAILED: bad_args" in msg


# --- history ring buffer ---

def test_history_ring_buffer_caps_at_history_size(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    good_tool = SimpleNamespace(
        type="tool_use", name="take_action",
        input={"method": "cash_out", "reasoning": "x"},
    )
    client = _mock_client(content=[good_tool])
    s = LLMStrategy(client=client, history_size=3)
    for _ in range(5):
        s.decide(_stub_state())
    assert len(s._history) == 3


def test_history_records_fallback_with_error(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # Bad args → fallback. History should remember the failure.
    bad_tool = SimpleNamespace(
        type="tool_use", name="take_action", input={"method": "play"},
    )
    client = _mock_client(content=[bad_tool])
    s = LLMStrategy(client=client)
    s.decide(_stub_state())
    assert len(s._history) == 1
    assert s._history[0]["error"] is not None
    assert "bad_args" in s._history[0]["error"]


def test_notify_dispatch_error_annotates_last_history_entry(tmp_path, monkeypatch):
    """Runner reports game rejection (e.g. joker slots full) → strategy must remember it."""
    monkeypatch.chdir(tmp_path)
    good_tool = SimpleNamespace(
        type="tool_use", name="take_action",
        input={"method": "buy", "reasoning": "want this joker", "card": 0},
    )
    client = _mock_client(content=[good_tool])
    s = LLMStrategy(client=client)
    s.decide({"state": "SHOP", "ante_num": 1, "money": 20,
              "shop": {"cards": [{"set": "JOKER", "cost": {"buy": 5}}]}})
    # Simulate runner getting a -32001 from the game.
    s.notify_dispatch_error(Action("buy", {"card": 0}),
                            RuntimeError("joker slots are full. Current: 5, Limit: 5"))
    assert s._history[-1]["error"] is not None
    assert "game_rejected" in s._history[-1]["error"]
    assert "joker slots are full" in s._history[-1]["error"]
