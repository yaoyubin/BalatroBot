"""Main game loop. Reads state, hands it to a Strategy, dispatches the chosen RPC."""
from __future__ import annotations

from bot.client import BalatroClient
from bot.logging import GameLog, state_summary
from bot.strategy.base import Strategy


def play_one_game(
    strategy: Strategy,
    *,
    deck: str = "RED",
    stake: str = "WHITE",
    seed: str | None = None,
    client: BalatroClient | None = None,
    max_steps: int = 5000,
) -> dict:
    """Play a single game from menu to GAME_OVER. Returns the final state."""
    client = client or BalatroClient()
    client.menu()
    state = client.start(deck=deck, stake=stake, seed=seed)

    log = GameLog(seed=state.get("seed", "unknown"))
    log.record("START", "start", {"deck": deck, "stake": stake, "seed": seed}, state_summary(state))

    try:
        for _ in range(max_steps):
            if state.get("state") == "GAME_OVER":
                break
            action = strategy.decide(state)
            # Dispatch through the client's RPC interface.
            state = client._rpc(action.method, action.params)
            log.record(state.get("state", "?"), action.method, action.params, state_summary(state))
        else:
            raise RuntimeError(f"hit max_steps={max_steps} without GAME_OVER")
    finally:
        log.close()

    return state
