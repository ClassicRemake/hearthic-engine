"""Opening deal, turn boundaries and their ordered trigger queues."""

from . import ids
from .listeners import Listener
from .model import HAND_LIMIT, Card, Modifier, Player
from .state import State

POULTRYIZERS = (ids.POULTRYIZER, ids.POULTRYIZER_ALT)


def mulligan(state: State, player: Player, rejected: list[Card]) -> None:
    slots = sorted(player.hand.index(c) for c in rejected)
    for card in rejected:
        state.move(card, "removed", reset=False)
    for slot in slots:
        drawn = state.draw(player, check_deaths=True)
        if drawn:
            state.move(drawn, "hand", slot)
    for card in rejected:
        state.move(card, "deck")
    state.rng.shuffle(player.deck)
    player.mulligan_submitted = True
    if player.enemy.mulligan_submitted:
        start_game(state)


def start_game(state: State) -> None:
    first = state.active
    first.mulligan_submitted = first.enemy.mulligan_submitted = True
    coin = state.create(ids.THE_COIN, first.enemy)
    state.move(coin, "hand" if len(first.enemy.hand) < HAND_LIMIT else "graveyard")
    first.max_mana = first.mana = 1
    state.phase = "MAIN"
    state.draw(first, check_deaths=True)


def _end_effect(state: State, source: Card) -> None:
    player = state.active
    enemy = player.enemy
    if source.id == ids.GRUUL:
        source.buff(1, 1)
    elif source.id == ids.RAGNAROS_THE_FIRELORD:
        targets = [c for c in [*enemy.board, enemy.hero] if c.living]
        if targets:
            state.damage(source, state.rng.choice(targets), 8)
    elif source.id == ids.BARON_GEDDON:
        state.damage_group(source, [(c, 2) for c in state.characters if c is not source])
    elif source.id == ids.ETHEREAL_ARCANIST and player.secrets:
        source.buff(2, 2)
    elif source.id == ids.HOGGER:
        state.summon_right(source, ids.GNOLL)
    elif source.id == ids.IMP_MASTER:
        state.damage(source, source, 1)
        state.summon_right(source, ids.IMP)
    elif source.id == ids.MANA_TIDE_TOTEM:
        state.draw(player)
    elif source.id in (ids.MASTER_SWORDSMITH, ids.YOUNG_PRIESTESS, ids.BLOOD_IMP):
        others = state.turn_buff_targets(source)
        if others:
            stats = (1, 0) if source.id == ids.MASTER_SWORDSMITH else (0, 1)
            state.rng.choice(others).buff(*stats)
    elif source.id == ids.HEALING_TOTEM:
        state.restore_group(source, player.board, 1)
    elif source.id in (ids.REPAIR_BOT, ids.REPAIR_BOT_ALT):
        # Seeded healing rolls index both heroes before the minions.
        heroes = [p.hero for p in state.players]
        wounded = [c for c in heroes + state.minions if c.damage]
        if wounded:
            state.restore(source, state.rng.choice(wounded), 6)
    elif source.id in (ids.EMBOLDENER_3000, ids.EMBOLDENER_3000_ALT):
        state.rng.choice(state.minions).buff(1, 1)
    elif source.id == ids.YSERA:
        dreams = (
            ids.LAUGHING_SISTER,
            ids.YSERA_AWAKENS,
            ids.EMERALD_DRAKE,
            ids.DREAM,
            ids.NIGHTMARE,
        )
        state.give(player, state.rng.choice(dreams))


def _turn_queue(state: State, *, starting: bool) -> None:
    """Capture printed effects and dated grants together, before any of them fire."""
    events: list[tuple[int, int, Listener, Modifier | None]] = []
    player = state.active
    can_swap = starting and any(c.type == "MINION" for c in player.hand)
    for card in state.minions:
        friendly = card.player is player
        eligible = friendly or (not starting and card.id == ids.GRUUL)
        if starting and card.id == ids.ALARM_O_BOT:
            eligible = friendly and can_swap
        if eligible and not card.silenced:
            events.append((card.play_order, card.entity_id, Listener(card), None))
        for grant in card.modifiers:
            if starting:
                if grant.keyword != "DESTROY_START" or grant.caster != player.id:
                    continue
            elif grant.keyword != "SHADOW_MADNESS":
                continue
            # A copied grant cannot fire before its new host.
            order = max(card.play_order, grant.order)
            events.append((order, card.entity_id, Listener(card), grant))

    for _, _, listener, effect in sorted(events, key=lambda event: event[:2]):
        card = listener.card
        if not listener.active(effect):
            continue
        with state.block("trigger", card):
            if effect is None:
                if starting:
                    _start_effect(state, card)
                else:
                    _end_effect(state, card)
            elif starting:
                card.destroy(direct=False)
            else:
                card.modifiers.remove(effect)
                if effect.caster != card.player.id:
                    state.take_control(card, state.players[effect.caster])


def _expire_minions(state: State, marker: str) -> None:
    for card in state.minions:
        if card.tag(marker):
            card.tags.pop("FROZEN", None)
            card.destroy(direct=False)
    state.deaths()


def _cleanup(state: State) -> None:
    ending = state.active
    ending.mana = max(0, ending.mana - ending.temp_mana)
    ending.temp_mana = 0
    _expire_minions(state, "FORCE_OF_NATURE")
    for character in state.characters:
        character.modifiers = [m for m in character.modifiers if not m.temporary]
    for character in ending.characters:
        # Freeze must cost an attack opportunity, including after gaining Windfury.
        if character.attacks >= character.attack_limit:
            continue
        if character.entered_play == state.turn and not character.has("CHARGE"):
            continue
        character.tags.pop("FROZEN", None)
    if state.over:
        return
    if state.turn >= 89:
        state.finish(None)
        return
    for card in ending.graveyard.copy():
        if card.tag("HEADCRACK_RETURN") == ending.id + 1:
            del card.tags["HEADCRACK_RETURN"]
            if len(ending.hand) < HAND_LIMIT:
                state.bounce(card)


def _start_effect(state: State, source: Card) -> None:
    player = state.active
    enemy = player.enemy
    if source.id == ids.DOOMSAYER:
        for card in state.minions:
            card.destroy(direct=False)
    elif source.id in (ids.HOMING_CHICKEN, ids.HOMING_CHICKEN_ALT):
        source.destroy(direct=False)
        state.draw_many(player, 3)
    elif source.id in POULTRYIZERS:
        # A transform can save a mortally wounded minion, but never a destroyed one.
        candidates = [c for c in state.minions if not c.destroyed]
        if candidates:
            state.transform(state.rng.choice(candidates), ids.CHICKEN)
    elif source.id == ids.ALARM_O_BOT:
        hand = [c for c in player.hand if c.type == "MINION"]
        if hand:
            selected = state.rng.choice(hand)
            slot = source.position
            state.move(selected, "removed")
            state.bounce(source)
            state.summon(player, selected, slot)
    elif source.id == ids.DEMOLISHER:
        targets = [c for c in [*enemy.board, enemy.hero] if c.living]
        if targets:
            state.damage(source, state.rng.choice(targets), 2)
    elif source.id == ids.LIGHTWELL:
        wounded = [c for c in player.characters if c.damage and c.living]
        if wounded:
            state.restore(source, state.rng.choice(wounded), 3)
    elif source.id == ids.NAT_PAGLE and state.rng.index(2) == 0:
        state.draw(player)


def end_turn(state: State) -> None:
    ending = state.active
    ending.free_secret = ending.free_spells = False
    ending.next_spell_discount = 0
    _turn_queue(state, starting=False)
    _expire_minions(state, "DESTROY_END_TURN")
    if state.over:
        return
    _cleanup(state)
    if state.over:
        return
    ending.commanding_shout = False
    state.active = player = ending.enemy
    state.turn += 1
    player.free_spells, player.free_spells_next_turn = player.free_spells_next_turn, False
    for card in player.board:
        if card.tags.pop("STEALTH_UNTIL_NEXT_TURN", 0):
            card.tags.pop("STEALTH", None)
    _turn_queue(state, starting=True)
    state.deaths()
    if state.over:
        return
    player.max_mana = min(10, player.max_mana + 1)
    player.overload_locked = min(player.max_mana, player.overload_owed)
    player.overload_owed = 0
    player.mana = player.max_mana - player.overload_locked
    player.hero_power_used = False
    player.cards_played = player.minions_played = 0
    for character in player.characters:
        character.attacks = 0
    state.draw(player, check_deaths=True)
