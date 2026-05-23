"""Entry point: uv run python -m scripts.play [--seed XYZ] [--deck RED] [--stake WHITE]"""
from __future__ import annotations

import argparse
import sys

from bot.runner import play_one_game
from bot.strategy import HeuristicStrategy


def main() -> int:
    parser = argparse.ArgumentParser(description="Play one game of Balatro with the heuristic bot.")
    parser.add_argument("--deck", default="RED")
    parser.add_argument("--stake", default="WHITE")
    parser.add_argument("--seed", default=None)
    args = parser.parse_args()

    strategy = HeuristicStrategy()
    final = play_one_game(strategy, deck=args.deck, stake=args.stake, seed=args.seed)

    if final.get("won"):
        print(f"Victory! Final ante: {final.get('ante_num')}")
        return 0
    print(f"Game over at ante {final.get('ante_num')}, round {final.get('round_num')}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
