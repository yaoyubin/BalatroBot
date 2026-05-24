"""Entry point: uv run python -m scripts.play [--strategy heuristic|llm] [--seed XYZ] ..."""
from __future__ import annotations

import argparse
import sys

from bot.runner import play_one_game
from bot.strategy import HeuristicStrategy, LLMStrategy


def _build_strategy(name: str):
    if name == "heuristic":
        return HeuristicStrategy()
    if name == "llm":
        return LLMStrategy()
    raise SystemExit(f"unknown strategy: {name!r}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Play one game of Balatro with the chosen bot.")
    parser.add_argument("--strategy", default="heuristic", choices=["heuristic", "llm"])
    parser.add_argument("--deck", default="RED")
    parser.add_argument("--stake", default="WHITE")
    parser.add_argument("--seed", default=None)
    args = parser.parse_args()

    strategy = _build_strategy(args.strategy)
    final = play_one_game(strategy, deck=args.deck, stake=args.stake, seed=args.seed)

    if final.get("won"):
        print(f"Victory! Final ante: {final.get('ante_num')}")
        return 0
    print(f"Game over at ante {final.get('ante_num')}, round {final.get('round_num')}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
