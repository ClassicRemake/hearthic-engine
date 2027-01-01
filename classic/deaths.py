"""Remove a whole wave, then resolve each death and its reactions in entry order."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import ids
from .listeners import Listener, age
from .model import DEATHRATTLES, Card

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
    card.death_record = True
    if attack or health:
        card.buff(attack, health)
    card.tags.pop("STEALTH_UNTIL_NEXT_TURN", None)
    if not card.tags.pop("PRESERVE_ENRAGE_ON_DEATH", 0):
        card.remove_enrage()


def _printed(state: State, dead: Card, right: list[Card]) -> list[Card]:
    p = dead.player
    tokens: list[Card] = []
    if dead.silenced:
        return tokens
    for token in TOKENS.get(dead.id, ()):
        placed = state.summon(p, token, _position(dead, right))
        if placed:
            tokens.append(placed)
    if dead.id == ids.SYLVANAS_WINDRUNNER:
        living = [c for c in p.enemy.board if c.living]
        if living:
            state.take_control(state.rng.choice(living), p)
    elif dead.id == ids.TIRION_FORDRING:
        state.equip(p, ids.ASHBRINGER)
    elif dead.id in (ids.LOOT_HOARDER, ids.BLOODMAGE_THALNOS):
        state.draw(p)
    elif dead.id == ids.LEPER_GNOME:
        state.damage(dead, p.enemy.hero, 2)
    elif dead.id == ids.ABOMINATION:
        state.damage_group(dead, [(c, 2) for c in state.characters])
    elif dead.id == ids.THE_BEAST:
        state.summon(p.enemy, ids.PIP_QUICKWIT)
    return tokens


def _react(state: State, listener: Listener) -> None:
    if not listener.active():
        return
    card = listener.card
    with state.block("trigger", card):
        if card.id == ids.CULT_MASTER:
            state.draw(card.player)
        elif card.id == ids.SCAVENGING_HYENA:
            card.buff(2, 1)
        elif card.id == ids.FLESHEATING_GHOUL:
            card.buff(1)


def _resolve(
    state: State,
    dead: Card,
    entered: tuple[int, int],
    right: list[Card],
    observers: list[Listener],
) -> None:
    p = dead.player
    # Merge printed and granted Deathrattles with surviving observers. Consecutive
    # grants can share a date, meaning "before the next permanent of this age".
    pending = iter(observers)
    current = next(pending, None)
    while current and (current.play_order, current.card.entity_id) < entered:
        _react(state, current)
        current = next(pending, None)

    with state.block("trigger", dead):
        tokens = _printed(state, dead, right)
    for grant in dead.modifiers:
        if grant.keyword not in DEATHRATTLES:
            continue
        while current and current.play_order < grant.order:
            _react(state, current)
            current = next(pending, None)
        with state.block("trigger", dead):
            if grant.keyword == "ANCESTRAL_SPIRIT":
                state.summon(p, dead.id, _position(dead, tokens + right))
            else:
                token = state.summon(p, ids.SOUL_OF_THE_FOREST_TREANT, _position(dead, right))
                if token:
                    tokens.append(token)
    if current:
        _react(state, current)
    for listener in pending:
        _react(state, listener)

    redemption = p.secret(ids.REDEMPTION) if p is not state.active and not p.full else None
    if redemption:
        state.reveal(redemption)
        copy = state.summon(p, dead.id, _position(dead, right))
        if copy:
            copy.damage = max(0, copy.max_health - 1)
            if copy.damage:
                copy.enrage()


def _batch(state: State, dying: list[Card]) -> None:
    dying.sort(key=age)
    layout = {c: (age(c), c.player.board[c.position + 1 :]) for c in dying}
    bonuses = {c: (c.attack_aura, c.health_aura) for c in dying}
    for dead in dying:
        if dead.destroyed:
            dead.damage = dead.max_health
    for dead in dying:
        _leave_play(state, dead, *bonuses[dead])

    # Capture the entire wave before a summon or control change can add a listener.
    survivors = sorted(state.minions, key=age)
    queues = {
        dead: [
            Listener(c)
            for c in survivors
            if c.active(ids.FLESHEATING_GHOUL)
            or (
                c.player is dead.player
                and (
                    c.active(ids.CULT_MASTER)
                    or (c.active(ids.SCAVENGING_HYENA) and dead.tribe == "BEAST")
                )
            )
        ]
        for dead in dying
    }
    for dead in dying:
        _resolve(state, dead, *layout[dead], queues[dead])


def resolve_deaths(state: State) -> None:
    while True:
        dying = [m for m in state.minions if not m.living]
        if dying:
            with state.block("deaths"):
                _batch(state, dying)
        defeated = [p for p in state.players if not p.hero.health]
        if defeated:
            state.finish(None if len(defeated) == 2 else defeated[0].enemy.id)
        if not dying:
            return
