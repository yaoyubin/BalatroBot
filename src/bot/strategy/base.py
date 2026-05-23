"""Strategy protocol — decide(state) -> Action."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class Action:
    """A decision returned by a Strategy.

    `method` is the balatrobot RPC name; `params` is its argument dict.
    The runner is responsible for dispatching `client._rpc(method, params)`.
    """
    method: str
    params: dict[str, Any] = field(default_factory=dict)


class Strategy(Protocol):
    def decide(self, state: dict) -> Action: ...
