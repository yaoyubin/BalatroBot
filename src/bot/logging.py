"""JSONL game log — append one line per RPC for post-mortem analysis."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

LOG_DIR = Path("logs")


class GameLog:
    def __init__(self, seed: str):
        LOG_DIR.mkdir(exist_ok=True)
        # Stamp by start time so re-running the same seed doesn't clobber/append to
        # the prior trace. Format: run-<seed>-YYYYmmdd-HHMMSS.jsonl
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.path = LOG_DIR / f"run-{seed}-{stamp}.jsonl"
        self._fh = self.path.open("w", encoding="utf-8")

    def record(self, phase: str, action: str, params: dict | None, summary: dict[str, Any]) -> None:
        entry = {
            "ts": time.time(),
            "phase": phase,
            "action": action,
            "params": params or {},
            "summary": summary,
        }
        self._fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self._fh.flush()

    def close(self) -> None:
        self._fh.close()


def state_summary(state: dict) -> dict[str, Any]:
    """Compact, log-friendly view of a GameState."""
    round_info = state.get("round") or {}
    return {
        "state": state.get("state"),
        "ante": state.get("ante_num"),
        "round": state.get("round_num"),
        "money": state.get("money"),
        "hands_left": round_info.get("hands_left"),
        "discards_left": round_info.get("discards_left"),
        "chips": round_info.get("chips"),
    }
