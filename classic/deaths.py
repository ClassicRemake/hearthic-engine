"""Death phases. Remove a whole batch before any of its triggers resolve."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import ids
from .model import Card

if TYPE_CHECKING:
    from .state import State

TOKENS = {
    ids.SAVANNAH_HIGHMANE: (ids.HYENA, ids.HYENA),
    ids.CAIRNE_BLOODHOOF: (ids.BAINE_BLOODHOOF,),
    ids.HARVEST_GOLEM: (ids.DAMAGED_GOLEM,),
}


def _position(parent: Card, neighbors: list[Card]) -> int:
    """The first surviving neighbor to the right moves as tokens enter play."""
    for card in neighbors:
        if card.zone == "board" and card.player is parent.player:
            return card.position
    return -1


def _leave_play(state: State, card: Card, attack: int, health: int) -> None:
    controller = card.player
    state.move(card, "graveyard", to=state.players[card.owner_id])
    # Deathrattles resolve for the last controller, even in the owner's graveyard.
    card.player = controller
    if attack or health:
        card.buff(attack, health)
    card.tags.pop("STEALTH_UNTIL_NEXT_TURN", None)
    if not card.tags.pop("PRESERVE_ENRAGE_ON_DEATH", 0):
        card.remove_enrage()
    if card.id == ids.FROTHING_BERSERKER and state.attacker is None:
        card.modifiers = [
            m for m in card.modifiers if m.source != card.instance_id + ":frothing_damage"
        ]


def _deathrattles(state: State, dead: Card, right: list[Card]) -> bool:
    p = dead.player
    tokens = []
    if not dead.silenced:
        for token in TOKENS.get(dead.id, ()):
            if not p.full:
                tokens.append(state.summon(p, token, _position(dead, right)))
        if dead.id == ids.SYLVANAS_WINDRUNNER:
            living = [c for c in p.enemy.board if c.health]
            if living:
                state.take_control(state.rng.choice(living), p)
        elif dead.id == ids.TIRION_FORDRING:
            state.equip(p, ids.ASHBRINGER)

    redemption = p.secret(ids.REDEMPTION) if p is not state.active else None
    if redemption:
        state.reveal(redemption)

    if dead.active(ids.LOOT_HOARDER) or dead.active(ids.BLOODMAGE_THALNOS):
        state.draw(p)
    elif dead.active(ids.LEPER_GNOME):
        state.damage(dead, p.enemy.hero, 2)
    elif dead.active(ids.ABOMINATION):
        for target in state.characters:
            if target.type == "HERO" or target.health:
                state.damage(dead, target, 2)
    elif dead.active(ids.THE_BEAST) and not p.enemy.full:
        state.summon(p.enemy, ids.PIP_QUICKWIT)

    # Enchantments granted after Silence still work. Ancestral Spirit places
    # the parent to the left of the printed Deathrattle's tokens.
    for _ in range(dead.tag("ANCESTRAL_SPIRIT")):
        if not p.full:
            state.summon(p, dead.id, _position(dead, tokens + right))
    for _ in range(dead.tag("SOUL_OF_FOREST")):
        if not p.full:
            state.summon(p, ids.SOUL_OF_THE_FOREST_TREANT, _position(dead, right))
    return redemption is not None


def _batch(state: State, dying: list[Card]) -> None:
    dying.sort(key=lambda c: (c.play_order, c.entity_id))
    right = {c: c.player.board[c.position + 1 :] for c in dying}
    bonuses = {c: (c.attack_aura, c.health_aura) for c in dying}
    for dead in dying:
        _leave_play(state, dead, *bonuses[dead])

    revivals = []
    for dead in dying:
        # A newly summoned observer cannot react to the death that created it.
        present = set(state.minions)
        if _deathrattles(state, dead, right[dead]):
            revivals.append(dead)
        for trigger in dead.player.board:
            if trigger not in present:
                continue
            if trigger.active(ids.CULT_MASTER):
                state.draw(dead.player)
            if trigger.active(ids.SCAVENGING_HYENA) and dead.tribe == "BEAST":
                trigger.buff(2, 1)
        for trigger in state.minions:
            if trigger in present and trigger.active(ids.FLESHEATING_GHOUL):
                trigger.buff(1)

    for dead in revivals:
        if not dead.player.full:
            copy = state.summon(dead.player, dead.id, _position(dead, right[dead]))
            copy.damage = max(0, copy.max_health - 1)
            if copy.damage:
                copy.enrage()


def resolve_deaths(state: State) -> None:
    while True:
        dying = [m for m in state.minions if not m.health]
        if dying:
            _batch(state, dying)
        for player in state.players:
            for secret in player.secrets.copy():
                if secret.tags.pop("PENDING_ICE_BLOCK", 0):
                    state.reveal(secret)
        defeated = [p for p in state.players if not p.hero.health]
        if defeated:
            state.finish(None if len(defeated) == 2 else defeated[0].enemy.id)
        if not dying:
            return
