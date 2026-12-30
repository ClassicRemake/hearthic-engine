"""The ordered phases of a card play and hero power activation."""

from . import ids
from .actions import available_totems
from .catalogue import power_id
from .effects import resolve
from .model import Card, Player
from .state import State


def _spend(p: Player, amount: int) -> None:
    p.temp_mana = max(0, p.temp_mana - amount)
    p.mana -= amount


def _on_play(state: State, source: Card, friendly: list[Card], enemy: list[Card]) -> None:
    p = state.active
    for trigger in friendly:
        if trigger.zone != "board" or trigger.silenced:
            continue
        if trigger.id == ids.QUESTING_ADVENTURER:
            trigger.buff(1, 1)
        elif trigger.id == ids.ILLIDAN_STORMRAGE:
            state.summon_right(trigger, ids.XAVIAN_SATYR)
        if source.type != "SPELL":
            continue
        if trigger.id == ids.VIOLET_TEACHER:
            state.summon_right(trigger, ids.VIOLET_APPRENTICE)
        elif trigger.id == ids.LOREWALKER_CHO:
            state.give(p.enemy, source.id)
        elif trigger.id == ids.ARCHMAGE_ANTONIDAS:
            state.give(p, ids.FIREBALL)
        elif trigger.id == ids.GADGETZAN_AUCTIONEER:
            state.draw(p, check_deaths=True)
        elif trigger.id == ids.MANA_ADDICT:
            trigger.buff(2, temporary=True)
        elif trigger.id == ids.MANA_WYRM:
            trigger.buff(1)
    if source.type == "SPELL":
        for trigger in enemy:
            if trigger.zone == "board" and trigger.active(ids.LOREWALKER_CHO):
                state.give(p.enemy, source.id)


def _minion_secrets(state: State, source: Card, original_id: str) -> None:
    p = state.active
    defender = p.enemy
    jaraxxus = original_id == ids.LORD_JARAXXUS and p.hero.id == "HERO_JARAXXUS"
    target = p.hero if jaraxxus else source
    secrets = defender.secrets.copy()
    for secret in secrets:
        if state.over or target.player is not p or (not jaraxxus and target.zone != "board"):
            break
        if secret.zone != "secrets":
            continue
        if secret.id == ids.MIRROR_ENTITY and target.health and not defender.full:
            state.reveal(secret)
            if jaraxxus:
                state.summon(defender, original_id)
            else:
                state.summon_copy(defender, source)
            state.deaths()
        elif secret.id == ids.REPENTANCE:
            state.reveal(secret)
            target.set_health(1)
        elif secret.id == ids.SNIPE:
            state.reveal(secret)
            state.damage(secret, target, defender.spell_damage(4))
    if secrets:
        state.deaths()


def play(state: State, source: Card, target: Card | None, position: int, choice: str) -> None:
    p = state.active
    printed = source.definition
    secret = "SECRET" in printed.keywords
    spell = printed.type == "SPELL"
    friendly = sorted(p.board, key=lambda c: c.play_order)
    enemy = p.enemy.board.copy()
    _spend(p, source.cost)
    p.cards_played += 1
    if secret:
        p.free_secret = False
    if spell:
        p.next_spell_discount = 0
        counter = p.enemy.secret(ids.COUNTERSPELL)
        if counter:
            state.reveal(counter)
            state.move(source, "graveyard")
            return

    p.overload_owed += printed.overload
    if printed.type == "MINION":
        p.minions_played += 1
        source.entered_play = state.turn
        state.move(source, "board", position)
        state.grant_charge(source)
    elif printed.type == "WEAPON":
        state.equip(p, source)
    else:
        state.move(source, "secrets" if secret else "removed")

    _on_play(state, source, friendly, enemy)
    if spell and target and target.type == "MINION" and not p.enemy.full:
        bender = p.enemy.secret(ids.SPELLBENDER)
        if bender:
            state.reveal(bender)
            target = state.summon(p.enemy, ids.SPELLBENDER_TOKEN)
    resolve(state, source, target, choice)
    state.deaths()

    # Secrets see the result of the Battlecry. A killed or stolen minion
    # never reaches the original controller's after-summon triggers.
    if not state.over and printed.type == "MINION":
        _minion_secrets(state, source, printed.card_id)
        if not state.over and source.zone == "board" and source.player is p:
            state.after_summon(source, p)
    if secret:
        for trigger in friendly + enemy:
            if trigger.zone == "board" and trigger.active(ids.SECRETKEEPER):
                trigger.buff(1, 1)
    if printed.overload:
        for trigger in friendly:
            if trigger.zone == "board" and trigger.active(ids.UNBOUND_ELEMENTAL):
                trigger.buff(1, 1)
    if spell:
        for trigger in friendly:
            if trigger.zone == "board" and trigger.active(ids.WILD_PYROMANCER):
                state.damage_group(trigger, [(m, 1) for m in state.minions])
    state.deaths()
    if spell and not secret and source is not state.tracking_source and source.zone == "removed":
        state.move(source, "graveyard")


def use_power(state: State, target: Card | None) -> None:
    p = state.active
    _spend(p, 2)
    p.hero_power_used = True
    source = p.hero_power
    power = power_id(source.definition)
    if power == "HP_DRUID_SHAPESHIFT":
        p.hero.buff(1, temporary=True)
        p.armor += 1
    elif power == "HP_HUNTER_STEADY_SHOT":
        state.damage(source, p.enemy.hero, p.velen(2))
    elif power == "HP_MAGE_FIREBLAST" and target:
        state.damage(source, target, p.velen(1))
    elif power == "HP_PALADIN_REINFORCE":
        state.summon(p, ids.SILVER_HAND_RECRUIT)
    elif power == "HP_PRIEST_LESSER_HEAL" and target:
        state.restore(source, target, 2)
    elif power == "HP_ROGUE_DAGGER_MASTERY":
        state.equip(p, ids.WICKED_KNIFE)
    elif power == "HP_SHAMAN_TOTEMIC_CALL":
        state.summon(p, state.rng.choice(available_totems(p)))
    elif power == "HP_WARLOCK_LIFE_TAP":
        state.damage(source, p.hero, p.velen(2))
        state.draw(p)
    elif power == "HP_WARRIOR_ARMOR_UP":
        p.armor += 2
    elif power == "HERO_JARAXXUS_HP":
        state.summon(p, "JARAXXUS_INFERNAL" if source.id == power else ids.INFERNAL)
    elif power in ("HP_SHADOWFORM_2", "HP_SHADOWFORM_3") and target:
        state.damage(source, target, p.velen(int(power[-1])))
    state.deaths()
