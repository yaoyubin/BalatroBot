"""JSON-RPC 2.0 client for the balatrobot mod.

Wraps every API method documented at https://coder.github.io/balatrobot/api/ as a
typed Python call. The transport is plain HTTP POST against 127.0.0.1:12346.
"""
from __future__ import annotations

from typing import Any

import requests

DEFAULT_URL = "http://127.0.0.1:12346"
# 30s: post-play / pack-open / cash-out animations occasionally exceed 5s.
# RPC blocks until the game finishes its animation queue and returns the new state.
DEFAULT_TIMEOUT = 30.0


class RpcError(RuntimeError):
    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.data = data


class BalatroClient:
    def __init__(self, url: str = DEFAULT_URL, timeout: float = DEFAULT_TIMEOUT):
        self.url = url
        self.timeout = timeout
        self._session = requests.Session()
        self._id = 0

    def _rpc(self, method: str, params: dict | None = None) -> Any:
        self._id += 1
        payload = {"jsonrpc": "2.0", "method": method, "params": params or {}, "id": self._id}
        try:
            response = self._session.post(self.url, json=payload, timeout=self.timeout)
        except requests.ConnectionError:
            # One retry for transient connection failures (mod restart, etc.)
            response = self._session.post(self.url, json=payload, timeout=self.timeout)
        data = response.json()
        if "error" in data:
            err = data["error"]
            raise RpcError(err.get("code", -32000), err.get("message", "unknown"), err.get("data"))
        return data["result"]

    # --- Core ---
    def health(self) -> dict:
        return self._rpc("health")

    def gamestate(self) -> dict:
        return self._rpc("gamestate")

    # --- Game control ---
    def start(self, deck: str = "RED", stake: str = "WHITE", seed: str | None = None) -> dict:
        params: dict = {"deck": deck, "stake": stake}
        if seed is not None:
            params["seed"] = seed
        return self._rpc("start", params)

    def menu(self) -> dict:
        return self._rpc("menu")

    # --- Round & blind ---
    def select(self) -> dict:
        return self._rpc("select")

    def skip(self) -> dict:
        return self._rpc("skip")

    def play(self, cards: list[int]) -> dict:
        return self._rpc("play", {"cards": cards})

    def discard(self, cards: list[int]) -> dict:
        return self._rpc("discard", {"cards": cards})

    def cash_out(self) -> dict:
        return self._rpc("cash_out")

    def endless(self) -> dict:
        """Dismiss the YOU WIN! overlay (Endless Mode button) after the ante-8 win.

        Order after clearing the ante-8 boss: cash_out() -> endless() -> resume the
        normal per-turn loop. Calling shop/pack RPCs while the win overlay is still
        up (paused) desyncs and can hard-crash the game, so always endless() first.
        """
        return self._rpc("endless")

    def next_round(self) -> dict:
        return self._rpc("next_round")

    # --- Shop & pack ---
    def buy(self, *, card: int | None = None, voucher: int | None = None, pack: int | None = None) -> dict:
        params = {k: v for k, v in {"card": card, "voucher": voucher, "pack": pack}.items() if v is not None}
        return self._rpc("buy", params)

    def sell(self, *, joker: int | None = None, consumable: int | None = None) -> dict:
        params = {k: v for k, v in {"joker": joker, "consumable": consumable}.items() if v is not None}
        return self._rpc("sell", params)

    def reroll(self) -> dict:
        return self._rpc("reroll")

    def pack(self, *, card: int | None = None, targets: list[int] | None = None, skip: bool | None = None) -> dict:
        params: dict = {}
        if card is not None:
            params["card"] = card
        if targets is not None:
            params["targets"] = targets
        if skip is not None:
            params["skip"] = skip
        return self._rpc("pack", params)

    def use(self, consumable: int, cards: list[int] | None = None) -> dict:
        params: dict = {"consumable": consumable}
        if cards is not None:
            params["cards"] = cards
        return self._rpc("use", params)

    # --- Rearrange ---
    def rearrange_jokers(self, order: list[int]) -> dict:
        """Reorder jokers. `order` is a permutation of 0..N-1 (new positions).
        Free action in SHOP or SELECTING_HAND. Use this instead of sell+rebuy
        when positioning Blueprint next to its xMult target.
        """
        return self._rpc("rearrange", {"jokers": order})

    def rearrange_hand(self, order: list[int]) -> dict:
        """Reorder hand cards. SELECTING_HAND or pack-opened only.
        Matters for first-scored-card jokers (Hanging Chad, Sock and Buskin)
        and for Glass-card placement on the first scoring slot."""
        return self._rpc("rearrange", {"hand": order})

    def rearrange_consumables(self, order: list[int]) -> dict:
        return self._rpc("rearrange", {"consumables": order})

    # --- Save / Load / Screenshot (debug aids) ---
    def save(self, path: str) -> dict:
        return self._rpc("save", {"path": path})

    def load(self, path: str) -> dict:
        return self._rpc("load", {"path": path})

    def screenshot(self, path: str) -> dict:
        return self._rpc("screenshot", {"path": path})

    # --- Debug-only mutators (cheat endpoints; use for testing/repro) ---
    def add_card(
        self,
        key: str,
        *,
        edition: str | None = None,
        enhancement: str | None = None,
        seal: str | None = None,
        eternal: bool | None = None,
        perishable: int | None = None,
    ) -> dict:
        """Inject a card by key (j_* joker, c_* consumable, v_* voucher, SUIT_RANK like H_A)."""
        params: dict = {"key": key}
        for k, v in {
            "edition": edition,
            "enhancement": enhancement,
            "seal": seal,
            "eternal": eternal,
            "perishable": perishable,
        }.items():
            if v is not None:
                params[k] = v
        return self._rpc("add", params)

    def set_state(
        self,
        *,
        money: int | None = None,
        chips: int | None = None,
        ante: int | None = None,
        round: int | None = None,  # noqa: A002 — matches API field
        hands: int | None = None,
        discards: int | None = None,
    ) -> dict:
        """Overwrite game-state values (cheat)."""
        params = {
            k: v for k, v in {
                "money": money, "chips": chips, "ante": ante,
                "round": round, "hands": hands, "discards": discards,
            }.items() if v is not None
        }
        return self._rpc("set", params)
