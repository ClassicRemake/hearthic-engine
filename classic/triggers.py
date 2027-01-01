"""Play and summon reactions captured before a card enters play."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import ids
from .listeners import Listener, age
from .model import Card, Player

if TYPE_CHECKING:
    from .state import State


def _reacts_to_play(card: Card, source: Card, friendly: bool) -> bool:
    if friendly and card.id in (ids.QUESTING_ADVENTURER, ids.ILLIDAN_STORMRAGE):
        return True
    if friendly and card.id == ids.UNBOUND_ELEMENTAL:
        return source.definition.overload > 0
    if source.type != "SPELL":
        return False
    if card.id == ids.LOREWALKER_CHO:
        return True
    if card.id == ids.SECRETKEEPER:
        return source.has("SECRET")
    return friendly and card.id in (
        ids.VIOLET_TEACHER,
        ids.ARCHMAGE_ANTONIDAS,
        ids.GADGETZAN_AUCTIONEER,
        ids.MANA_ADDICT,
        ids.MANA_WYRM,
    )


class PlayTriggers:
    """A nested summon takes its own snapshot while the outer play is resolving."""

    def __init__(self, state: State, source: Card, player: Player, *, played: bool):
        self.state = state
        self.source = source
        self.player = player
        self._play: list[Listener] = []
        self._summon: list[Listener] = []
        self._after_summon: list[Listener] = []
        self._after_play: list[Listener] = []

        candidates = state.minions
        if player.weapon:
            candidates.append(player.weapon)
        for card in sorted(candidates, key=age):
            if card.silenced:
                continue
            friendly = card.player is player
            if played:
                if _reacts_to_play(card, source, friendly):
                    self._play.append(Listener(card))
                elif friendly and card.id == ids.WILD_PYROMANCER and source.type == "SPELL":
                    self._after_play.append(Listener(card))

            if source.type != "MINION":
                continue
            if card.id == ids.MURLOC_TIDECALLER and source.tribe == "MURLOC":
                self._summon.append(Listener(card))
            elif friendly:
                if (card.id == ids.WARSONG_COMMANDER and source.attack <= 3) or (
                    card.id == ids.STARVING_BUZZARD and source.tribe == "BEAST"
                ):
                    self._summon.append(Listener(card))
                elif card.id in (ids.KNIFE_JUGGLER, ids.SWORD_OF_JUSTICE):
                    self._after_summon.append(Listener(card))

    def opening(self) -> None:
        """Complete the played card's early reactions before resolving its effect."""
        for listener in self._play:
            if not listener.active():
                continue
            card = listener.card
            with self.state.block("trigger", card):
                if card.id in (ids.QUESTING_ADVENTURER, ids.SECRETKEEPER, ids.UNBOUND_ELEMENTAL):
                    card.buff(1, 1)
                elif card.id == ids.ILLIDAN_STORMRAGE:
                    self.state.summon_right(card, ids.XAVIAN_SATYR)
                elif card.id == ids.VIOLET_TEACHER:
                    self.state.summon_right(card, ids.VIOLET_APPRENTICE)
                elif card.id == ids.LOREWALKER_CHO:
                    self.state.give(self.player.enemy, self.source.id)
                elif card.id == ids.ARCHMAGE_ANTONIDAS:
                    self.state.give(self.player, ids.FIREBALL)
                elif card.id == ids.GADGETZAN_AUCTIONEER:
                    self.state.draw(self.player)
                elif card.id == ids.MANA_ADDICT:
                    card.buff(2, temporary=True)
                elif card.id == ids.MANA_WYRM:
                    card.buff(1)
        if self.source.type == "MINION":
            self.on_summon()
        if self._play or self._summon:
            self.state.deaths()

    def on_summon(self) -> None:
        for listener in self._summon:
            if not listener.active():
                continue
            card = listener.card
            with self.state.block("trigger", card):
                if card.id == ids.WARSONG_COMMANDER:
                    self.source.buff(keyword="CHARGE", source=card.instance_id + ":warsong")
                elif card.id == ids.STARVING_BUZZARD:
                    self.state.draw(self.player)
                elif card.id == ids.MURLOC_TIDECALLER:
                    card.buff(1)

    def after_summon(self) -> None:
        if self.source.zone != "board" or self.source.player is not self.player:
            return
        for listener in self._after_summon:
            if not listener.active():
                continue
            card = listener.card
            with self.state.block("trigger", card):
                if card.id == ids.SWORD_OF_JUSTICE:
                    self.source.buff(1, 1)
                    card.durability_lost += 1
                    if not card.durability:
                        self.state.move(card, "graveyard")
                elif card.id == ids.KNIFE_JUGGLER:
                    targets = [c for c in self.player.enemy.characters if c.living]
                    if targets:
                        self.state.damage(card, self.state.rng.choice(targets), 1)

    def after_play(self) -> None:
        for listener in self._after_play:
            if listener.active():
                with self.state.block("trigger", listener.card):
                    self.state.damage_group(listener.card, [(m, 1) for m in self.state.minions])
