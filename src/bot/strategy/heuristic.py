"""Rule-based strategy. Phase 3 layers L1-L4.

L1 SELECTING_HAND: pick best 5-card subset; discard if only HIGH_CARD/PAIR available.
L2 BLIND_SELECT:   select, skip only when boss effect is blacklisted and chips short.
L3 SHOP:           buy jokers under budget, otherwise next_round.
L4 SMODS_BOOSTER_OPENED: planet pack picks current most-played hand; skip the rest.
"""
from __future__ import annotations

from itertools import combinations

from bot.strategy.base import Action

# Boss blinds whose effect hard-counters a simple heuristic — skip when chips look short.
BOSS_BLACKLIST = {
    "The Needle",   # only one hand
    "The Water",    # no discards
    "The Tooth",    # -$1 per card played
}

# Rank value for straight detection (Ace can be high or low).
# Balatro's API uses single-char ranks: "T" for 10 (not "10").
_RANK_VALUE = {
    "2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "8": 8, "9": 9, "T": 10,
    "J": 11, "Q": 12, "K": 13, "A": 14,
}


def _classify(cards: list[dict]) -> str:
    """Return the poker-hand key for a 5-card subset.

    Keys match the labels in GameState['hands']: HIGH_CARD, PAIR, TWO_PAIR, THREE_OF_A_KIND,
    STRAIGHT, FLUSH, FULL_HOUSE, FOUR_OF_A_KIND, STRAIGHT_FLUSH, ROYAL_FLUSH.
    """
    if len(cards) < 5:
        # Partial hand — best we can claim is by rank multiplicity.
        ranks = [c["value"]["rank"] for c in cards]
        counts = sorted([ranks.count(r) for r in set(ranks)], reverse=True)
        if counts[0] == 4:
            return "FOUR_OF_A_KIND"
        if counts[0] == 3 and len(counts) > 1 and counts[1] == 2:
            return "FULL_HOUSE"
        if counts[0] == 3:
            return "THREE_OF_A_KIND"
        if counts[0] == 2 and len(counts) > 1 and counts[1] == 2:
            return "TWO_PAIR"
        if counts[0] == 2:
            return "PAIR"
        return "HIGH_CARD"

    suits = [c["value"]["suit"] for c in cards]
    ranks = [c["value"]["rank"] for c in cards]
    values = sorted(_RANK_VALUE[r] for r in ranks)
    counts = sorted([ranks.count(r) for r in set(ranks)], reverse=True)

    is_flush = len(set(suits)) == 1
    # Straight: 5 consecutive values, or wheel A-2-3-4-5.
    is_straight = (values == list(range(values[0], values[0] + 5))) or (values == [2, 3, 4, 5, 14])
    is_royal = is_straight and values == [10, 11, 12, 13, 14]

    if is_flush and is_royal:
        return "ROYAL_FLUSH"
    if is_flush and is_straight:
        return "STRAIGHT_FLUSH"
    if counts[0] == 4:
        return "FOUR_OF_A_KIND"
    if counts[0] == 3 and counts[1] == 2:
        return "FULL_HOUSE"
    if is_flush:
        return "FLUSH"
    if is_straight:
        return "STRAIGHT"
    if counts[0] == 3:
        return "THREE_OF_A_KIND"
    if counts[0] == 2 and counts[1] == 2:
        return "TWO_PAIR"
    if counts[0] == 2:
        return "PAIR"
    return "HIGH_CARD"


def _score_subset(cards: list[dict], hands: dict[str, dict]) -> int:
    """Expected base score = chips * mult for this subset's classified hand."""
    key = _classify(cards)
    hand = hands.get(key)
    if hand is None:
        return 0
    return int(hand.get("chips", 0)) * int(hand.get("mult", 1))


def _best_play(hand_cards: list[dict], hands: dict[str, dict]) -> tuple[list[int], str, int]:
    """Return (indices, hand_key, score) of the best 5-card subset."""
    n = len(hand_cards)
    k = min(5, n)
    best: tuple[list[int], str, int] = ([], "HIGH_CARD", -1)
    for combo in combinations(range(n), k):
        subset = [hand_cards[i] for i in combo]
        score = _score_subset(subset, hands)
        if score > best[2]:
            best = (list(combo), _classify(subset), score)
    return best


def _weakest_for_discard(hand_cards: list[dict]) -> list[int]:
    """Pick up to 5 cards to discard: keep pairs/triples and high cards, drop the rest."""
    ranks = [c["value"]["rank"] for c in hand_cards]
    rank_counts = {r: ranks.count(r) for r in set(ranks)}
    # Score each card: paired/tripled cards get a big bonus; otherwise rank value.
    scored = sorted(
        range(len(hand_cards)),
        key=lambda i: (
            -10 * rank_counts[ranks[i]] if rank_counts[ranks[i]] > 1 else 0,
            -_RANK_VALUE[ranks[i]],
        ),
    )
    # The tail of `scored` is the worst — discard up to 5 of those.
    weakest = scored[-5:] if len(scored) > 5 else scored[len(scored) // 2:]
    return sorted(weakest)


def _choose_shop_action(state: dict) -> Action:
    """L3: simple shop heuristic — buy first joker under budget, else next_round."""
    money = int(state.get("money", 0))
    ante = int(state.get("ante_num", 1))
    reserve = 4 + ante  # keep this much for rerolls / forced buys later
    budget = max(0, money - reserve)

    shop = state.get("shop") or {}
    for idx, card in enumerate(shop.get("cards") or []):
        if card.get("set") != "JOKER":
            continue
        cost = int((card.get("cost") or {}).get("buy", 999))
        if cost <= budget:
            return Action("buy", {"card": idx})

    return Action("next_round")


def _choose_pack_action(state: dict) -> Action:
    """L4: planet pack -> upgrade most-played hand; everything else -> skip."""
    pack = state.get("pack") or {}
    pack_cards = pack.get("cards") or []
    hands = state.get("hands") or {}

    # If any card is a planet that names a hand we play, take it.
    most_played = max(
        hands.items(),
        key=lambda kv: int(kv[1].get("played", 0)),
        default=(None, None),
    )[0]

    for idx, card in enumerate(pack_cards):
        if card.get("set") == "PLANET":
            label = (card.get("label") or "").upper()
            # Best-effort match: planet card label often contains the hand name.
            if most_played and most_played.replace("_", " ") in label:
                return Action("pack", {"card": idx})

    return Action("pack", {"skip": True})


def _choose_blind_action(state: dict) -> Action:
    """L2: select by default; skip only when boss is blacklisted AND we're under-chipped."""
    blinds = state.get("blinds") or {}
    boss = blinds.get("boss") or {}
    if boss.get("status") == "SELECT":
        if (boss.get("name") in BOSS_BLACKLIST) and int(state.get("money", 0)) < 10:
            return Action("skip")
    return Action("select")


def _choose_play_or_discard(state: dict) -> Action:
    """L1: pick best 5-card play; discard weakest if hand is bad and discards remain."""
    hand_cards = (state.get("hand") or {}).get("cards") or []
    hands = state.get("hands") or {}
    round_info = state.get("round") or {}
    hands_left = int(round_info.get("hands_left", 1))
    discards_left = int(round_info.get("discards_left", 0))

    indices, hand_key, _ = _best_play(hand_cards, hands)

    # If we have multiple hands AND discards AND the best is weak, throw weak cards away.
    if hands_left > 1 and discards_left > 0 and hand_key in {"HIGH_CARD", "PAIR"}:
        weak = _weakest_for_discard(hand_cards)
        if weak:
            return Action("discard", {"cards": weak})

    return Action("play", {"cards": indices})


class HeuristicStrategy:
    """Pure rule-based decision maker. No external dependencies, no side effects."""

    def decide(self, state: dict) -> Action:
        phase = state.get("state")
        if phase == "BLIND_SELECT":
            return _choose_blind_action(state)
        if phase == "SELECTING_HAND":
            return _choose_play_or_discard(state)
        if phase == "ROUND_EVAL":
            return Action("cash_out")
        if phase == "SHOP":
            return _choose_shop_action(state)
        if phase == "SMODS_BOOSTER_OPENED":
            return _choose_pack_action(state)
        # Unknown / transitional phase — just re-read state.
        return Action("gamestate")
