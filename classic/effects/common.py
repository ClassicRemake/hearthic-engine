"""Shared actions for card text involving hands and hero powers."""

from ..model import HAND_LIMIT, Player
from ..state import State


def tutor(state: State, player: Player, tribe: str) -> bool:
    candidates = [c for c in player.deck if c.tribe == tribe]
    if not candidates:
        return False
    drawn = state.rng.choice(candidates)
    drawn.entered_hand = state.turn
    state.move(drawn, "hand" if len(player.hand) < HAND_LIMIT else "removed")
    return True


def discard_random(state: State, player: Player, count: int) -> None:
    for _ in range(min(count, len(player.hand))):
        state.discard(state.rng.choice(player.hand))


def replace_power(state: State, player: Player, power: str) -> None:
    state.move(player.hero_power, "removed")
    # A replacement power also occupies a removed-zone slot in Classic snapshots.
    replacement = state.create(power, player)
    state.move(replacement, "removed")
    player.hero_power = replacement
    player.hero_power_used = False
