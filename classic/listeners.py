"""Identity of a printed or granted ability captured for a later trigger window."""

from dataclasses import dataclass, field

from .model import Card, Modifier, Player, Zone


def age(card: Card) -> tuple[int, int]:
    return card.play_order, card.entity_id


@dataclass(frozen=True, slots=True)
class Listener:
    card: Card
    player: Player = field(init=False)
    zone: Zone | None = field(init=False)
    play_order: int = field(init=False)
    form_revision: int = field(init=False)

    def __post_init__(self) -> None:
        for name in ("player", "zone", "play_order", "form_revision"):
            object.__setattr__(self, name, getattr(self.card, name))

    def active(self, grant: Modifier | None = None) -> bool:
        """A mortally wounded listener can still fire until it leaves play."""
        card = self.card
        if (
            card.player is not self.player
            or card.zone != self.zone
            or card.play_order != self.play_order
        ):
            return False
        # A silenced minion can receive new grants. A replacement with the same
        # text cannot inherit work queued by a previous copy of the grant.
        if grant is not None:
            return any(m is grant for m in card.modifiers)
        return card.form_revision == self.form_revision and not card.silenced
