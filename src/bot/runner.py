"""Main game loop. Reads state, hands it to a Strategy, dispatches the chosen RPC."""
from __future__ import annotations

import logging

from bot.client import BalatroClient, RpcError
from bot.logging import GameLog, state_summary
from bot.strategy.base import Action, Strategy
from bot.strategy.order import optimal_joker_order

logger = logging.getLogger(__name__)

_MAX_CONSECUTIVE_DISPATCH_ERRORS = 5

# Actions that can change the joker lineup. After any of these, the runner
# auto-checks joker order and issues `rearrange` if a better one exists.
_JOKER_MUTATING_METHODS = {"buy", "sell", "pack", "use"}
_REARRANGE_VALID_STATES = {"SHOP", "SELECTING_HAND", "SMODS_BOOSTER_OPENED"}


def play_one_game(
    strategy: Strategy,
    *,
    deck: str = "RED",
    stake: str = "WHITE",
    seed: str | None = None,
    client: BalatroClient | None = None,
    max_steps: int = 5000,
) -> dict:
    """Play a single game from menu to GAME_OVER. Returns the final state.

    Robustness: when the game rejects an action (RpcError, e.g. "joker slots full",
    "can't afford"), we don't crash. We notify the strategy (so it can self-correct
    on the next turn — LLMStrategy will push the error into its memory buffer),
    refresh state, and continue. After N consecutive dispatch errors at the same
    state, we bail to avoid an infinite loop.
    """
    client = client or BalatroClient()
    client.menu()
    state = client.start(deck=deck, stake=stake, seed=seed)

    log = GameLog(seed=state.get("seed", "unknown"))
    log.record("START", "start", {"deck": deck, "stake": stake, "seed": seed}, state_summary(state))

    consecutive_errors = 0

    try:
        for _ in range(max_steps):
            if state.get("state") == "GAME_OVER":
                break
            action = strategy.decide(state)
            try:
                state = client._rpc(action.method, action.params)
                consecutive_errors = 0
                state = _maybe_rearrange_jokers(client, state, action, log)
            except RpcError as e:
                consecutive_errors += 1
                logger.warning(
                    "dispatch rejected (%s/%s): %s %s -> %s",
                    consecutive_errors, _MAX_CONSECUTIVE_DISPATCH_ERRORS,
                    action.method, action.params, e,
                )
                _notify_dispatch_error(strategy, action, e)
                log.record(state.get("state", "?"), action.method, action.params,
                           {**state_summary(state), "rpc_error": str(e)})
                if consecutive_errors >= _MAX_CONSECUTIVE_DISPATCH_ERRORS:
                    raise RuntimeError(
                        f"{consecutive_errors} consecutive dispatch errors at "
                        f"phase={state.get('state')}; bailing"
                    ) from e
                # Refresh state and let the strategy try again next iteration.
                state = client.gamestate()
                continue
            log.record(state.get("state", "?"), action.method, action.params, state_summary(state))
        else:
            raise RuntimeError(f"hit max_steps={max_steps} without GAME_OVER")
    finally:
        log.close()

    return state


def _maybe_rearrange_jokers(
    client: BalatroClient, state: dict, action: Action, log: GameLog
) -> dict:
    """If the just-dispatched action could have changed the joker lineup AND we're
    in a state where `rearrange` is legal, run the order heuristic and apply it.

    Returns the (possibly updated) game state. Silent no-op when nothing to do.
    """
    if action.method not in _JOKER_MUTATING_METHODS:
        return state
    if state.get("state") not in _REARRANGE_VALID_STATES:
        return state
    jokers = (state.get("jokers") or {}).get("cards") or []
    new_order = optimal_joker_order(jokers)
    if new_order is None:
        return state
    try:
        new_state = client.rearrange_jokers(new_order)
        logger.info("auto-rearrange jokers: %s", new_order)
        log.record(new_state.get("state", "?"), "rearrange",
                   {"jokers": new_order}, state_summary(new_state))
        return new_state
    except RpcError as e:
        # Mod rejected the rearrange — keep going with the un-rearranged state.
        logger.warning("auto-rearrange failed: %s", e)
        return state


def _notify_dispatch_error(strategy: Strategy, action: Action, exc: RpcError) -> None:
    """Best-effort hook: if the strategy implements `notify_dispatch_error`, call it."""
    hook = getattr(strategy, "notify_dispatch_error", None)
    if callable(hook):
        try:
            hook(action, exc)
        except Exception:  # pragma: no cover
            logger.exception("strategy.notify_dispatch_error raised")
