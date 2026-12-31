"""One effect per card and targeting mode. A Choose One card can have both."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from ..model import Card, Player
from ..state import State


@dataclass(frozen=True, slots=True)
class Play:
    state: State
    source: Card
    choice: str

    @property
    def player(self) -> Player:
        return self.source.player

    @property
    def enemy(self) -> Player:
        return self.player.enemy

    @property
    def combo(self) -> bool:
        # The current play was counted when its cost was paid.
        return self.player.cards_played > 1

    def spell_hit(self, target: Card, amount: int) -> None:
        self.state.damage(self.source, target, self.player.spell_damage(amount))

    def spell_hits(self, targets: Iterable[Card], base: int) -> None:
        """Resolve simultaneous spell hits before any of their reactions."""
        amount = self.player.spell_damage(base)
        self.state.damage_group(self.source, [(target, amount) for target in targets])


Targeted = Callable[[Play, Card], None]
Untargeted = Callable[[Play], None]
TARGETED: dict[str, Targeted] = {}
UNTARGETED: dict[str, Untargeted] = {}


def targeted(*card_ids: str) -> Callable[[Targeted], Targeted]:
    def register(effect: Targeted) -> Targeted:
        for key in card_ids:
            TARGETED[key] = effect
        return effect

    return register


def untargeted(*card_ids: str) -> Callable[[Untargeted], Untargeted]:
    def register(effect: Untargeted) -> Untargeted:
        for key in card_ids:
            UNTARGETED[key] = effect
        return effect

    return register
