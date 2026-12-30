"""Opening deal, turn boundaries and their ordered trigger queues."""

from . import ids
from .model import HAND_LIMIT, Card, Player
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
        targets = [c for c in [*enemy.board, enemy.hero] if c.health]
        if targets:
            state.damage(source, state.rng.choice(targets), 8)
    elif source.id == ids.BARON_GEDDON:
        for target in state.characters:
            if target is not source:
                state.damage(source, target, 2)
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
        others = [c for c in player.board if c is not source]
        if others:
            stats = (1, 0) if source.id == ids.MASTER_SWORDSMITH else (0, 1)
            state.rng.choice(others).buff(*stats)
    elif source.id == ids.HEALING_TOTEM:
        for target in player.board.copy():
            state.restore(source, target, 1)
    elif source.id in (ids.REPAIR_BOT, ids.REPAIR_BOT_ALT):
        wounded = [c for c in state.characters if c.damage]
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


def _end_queue(state: State) -> None:
    # A Shadow Madness return is ordered at the time the enchantment was cast.
    events = []
    for c in state.minions:
        if c.player is state.active or c.id == ids.GRUUL:
            events.append((c.play_order, c.entity_id, False))
        if c.tag("RETURN_CONTROLLER_END_TURN"):
            events.append((max(c.play_order, c.tag("RETURN_CONTROLLER_ORDER")), c.entity_id, True))
    for _, entity, returning in sorted(events):
        card = state.cards[entity]
        if returning:
            previous = card.tags.pop("RETURN_CONTROLLER_END_TURN") - 1
            card.tags.pop("RETURN_CONTROLLER_ORDER", None)
            if previous != card.player.id:
                state.take_control(card, state.players[previous])
        elif card.zone == "board" and not card.silenced:
            _end_effect(state, card)


def _expire_minions(state: State, marker: str) -> None:
    for card in state.minions:
        if card.tag(marker):
            card.tags.pop("FROZEN", None)
            card.damage = card.max_health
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


def _start_queue(state: State) -> None:
    player = state.active
    enemy = player.enemy
    for card in player.board:
        if card.tags.pop("STEALTH_UNTIL_NEXT_TURN", 0):
            card.tags.pop("STEALTH", None)
    destroy = f"DESTROY_START_P{player.id + 1}"
    pending = {c: c.tags[destroy] for c in state.minions if destroy in c.tags}
    can_swap = any(c.type == "MINION" for c in player.hand)
    buzzard_queue: set[Card] | None = None
    if any(c.id in POULTRYIZERS and not c.silenced for c in player.board):
        buzzard_queue = set()
    for source in sorted(player.board, key=lambda c: c.play_order):
        if source.zone != "board" or source.silenced:
            continue
        if source.id == ids.DOOMSAYER:
            # Summons later in the queue escape this Doomsayer.
            pending = dict.fromkeys(state.minions, source.play_order)
        elif source.id in (ids.HOMING_CHICKEN, ids.HOMING_CHICKEN_ALT):
            pending[source] = source.play_order
            state.draw_many(player, 3)
        elif source.id in POULTRYIZERS and buzzard_queue is not None:
            # Transform can remove a later Corruption or Nightmare, but cannot
            # rescue a minion already marked for destruction.
            candidates = [
                c
                for c in state.minions
                if c.health and (c not in pending or source.play_order < pending[c])
            ]
            if candidates:
                target = state.rng.choice(candidates)
                pending.pop(target, None)
                state.transform(target, ids.CHICKEN)
                target.cost_adjust = 0
                target.play_order = state.order()
                buzzard_queue.add(target)
        elif source.id == ids.ALARM_O_BOT and can_swap:
            hand = [c for c in player.hand if c.type == "MINION"]
            if hand:
                card = state.rng.choice(hand)
                slot = source.position
                state.move(card, "removed")
                state.bounce(source)
                pending.pop(source, None)
                state.summon(
                    player, card, slot, pending=tuple(pending), buzzard_queue=buzzard_queue
                )
        elif source.id == ids.DEMOLISHER:
            targets = [c for c in [*enemy.board, enemy.hero] if c.health and c not in pending]
            if targets:
                state.damage(source, state.rng.choice(targets), 2)
        elif source.id == ids.LIGHTWELL:
            wounded = [c for c in player.characters if c.damage]
            if wounded:
                state.restore(source, state.rng.choice(wounded), 3)
        elif source.id == ids.NAT_PAGLE and state.rng.index(2) == 0:
            state.draw(player)
    # Poultryizer triggers Buzzard without activating Sword of Justice or Knife
    # Juggler. A minion pulled by Alarm-o-Bot and transformed in this phase
    # counts once, in its final form, before mortally wounded minions leave play.
    if buzzard_queue:
        for card in sorted(buzzard_queue, key=lambda c: c.play_order):
            state.trigger_buzzards(card, include_dying=True)
    for card in pending:
        if card.zone == "board":
            card.damage = card.max_health
    state.deaths()


def end_turn(state: State) -> None:
    ending = state.active
    ending.free_secret = ending.free_spells = False
    ending.next_spell_discount = 0
    _end_queue(state)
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
    _start_queue(state)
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
        character.summoning_sick = False
    state.draw(player, check_deaths=True)
