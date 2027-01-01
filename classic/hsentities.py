"""Trusted Hearthic state projected onto HSReplay entities and numeric GameTags.

The result includes both hands, Secrets, Tracking offers and ordered decks.
Keep it private until the match ends. Each projection owns all its dictionaries
so the recorder can compare consecutive states even after an in-place transform.
"""

from __future__ import annotations

from functools import cache

from . import ids
from .catalogue import CARDS, POWERS
from .model import DEATHRATTLES, HAND_LIMIT, Card, Player
from .state import State
from .views import _exhausted

# The Classic catalogue synthesizes aliases for a few tokens with no VAN_ row.
# Retain genuine VAN_ IDs, as their modern counterparts can have different text.
_PRINTED = {
    "HERO_JARAXXUS": "EX1_323h",
    "HERO_JARAXXUS_HP": "EX1_tk33",
    "JARAXXUS_INFERNAL": "VAN_EX1_tk34",
    "HP_SHADOWFORM_2": "EX1_625t",
    "HP_SHADOWFORM_3": "EX1_625t2",
    "VAN_EX1_130t": "VAN_EX1_130a",
    "VAN_PRO_001a": "PRO_001a",
    "VAN_PRO_001b": "PRO_001b",
}
for _token in (
    "CS2_013t",
    "CS2_082_H1",
    "EX1_014t",
    "EX1_025t",
    "EX1_116t",
    "EX1_131t",
    "EX1_158t",
    "EX1_160t",
    "EX1_317t",
    "EX1_323w",
    "EX1_383t",
    "EX1_398t",
    "EX1_409t",
    "EX1_534t",
    "EX1_538t",
    "EX1_573t",
    "EX1_614t",
    "NEW1_040t",
):
    _PRINTED["VAN_" + _token] = _token
for _n in range(1, 5):
    _PRINTED[f"VAN_EX1_112t{_n}"] = f"Mekka{_n}"
for _n, _legacy in enumerate(
    (
        "CS2_102",
        "CS2_049",
        "CS2_083b",
        "CS2_101",
        "DS1h_292",
        "CS2_017",
        "CS2_056",
        "CS2_034",
        "CS1h_001",
    ),
    1,
):
    _hero = f"HERO_{_n:02d}"
    _class = CARDS[_hero].card_class
    _PRINTED["HERO_" + _class] = _hero
    _PRINTED[POWERS[_class]] = _PRINTED[_legacy] = f"VAN_{_hero}bp"


def card_id(key: str) -> str:
    """Translate a catalogue key, preserving printed portrait and token IDs."""
    return _PRINTED.get(key, key)


# Wire values from HearthSim/python-hearthstone, hearthstone/enums.py.
_CLASS = {
    "DRUID": 2,
    "HUNTER": 3,
    "MAGE": 4,
    "PALADIN": 5,
    "PRIEST": 6,
    "ROGUE": 7,
    "SHAMAN": 8,
    "WARLOCK": 9,
    "WARRIOR": 10,
    "NEUTRAL": 12,
}
_RACE = {"NONE": 0, "MURLOC": 14, "DEMON": 15, "BEAST": 20, "TOTEM": 21, "PIRATE": 23, "DRAGON": 24}
_TYPE = {"HERO": 3, "MINION": 4, "SPELL": 5, "WEAPON": 7, "HERO_POWER": 10}
_ZONE = {
    "hero": 1,
    "hero_power": 1,
    "board": 1,
    "weapon": 1,
    "deck": 2,
    "hand": 3,
    "graveyard": 4,
    "removed": 5,
    "tracking": 6,
    "secrets": 7,
}
_MECHANIC = {
    "TRIGGER_VISUAL": 32,
    "WINDFURY": 189,
    "TAUNT": 190,
    "STEALTH": 191,
    "DIVINE_SHIELD": 194,
    "CHARGE": 197,
    "FREEZE": 208,
    "DEATHRATTLE": 217,
    "BATTLECRY": 218,
    "SECRET": 219,
    "COMBO": 220,
    "CANT_ATTACK": 227,
    "IMMUNE": 240,
    "SILENCE": 339,
    "ADJACENT_BUFF": 350,
    "AURA": 362,
    "POISONOUS": 363,
    "AFFECTED_BY_SPELL_POWER": 370,
    "CHOOSE_ONE": 443,
    "ELUSIVE": 1211,
}


def _playstate(state: State, player: Player) -> int:
    if not state.over:
        return 1  # PLAYING
    if state.winner is None:
        return 6  # TIED
    return 4 if state.winner == player.id else 5  # WON / LOST


def _spellpower(card: Card) -> int:
    return card.tag("SPELL_DAMAGE") + (0 if card.silenced else card.definition.spell_damage)


def _player(state: State, player: Player) -> dict[int, int]:
    controller = player.id + 1
    current = player is state.active
    first = current == (state.turn % 2 == 1)
    turns = 0 if state.phase == "MULLIGAN" else (state.turn + int(current)) // 2
    # The recorder can observe a partial deal, or the gap while replacing a hero.
    hero: Card | None = getattr(player, "hero", None)
    power: Card | None = getattr(player, "hero_power", None)
    return {
        17: _playstate(state, player),
        20: turns,
        22: player.fatigue,
        23: int(current),
        24: int(first),
        25: max(0, player.max_mana + player.temp_mana - player.mana - player.overload_locked),
        26: player.max_mana,
        27: hero.entity_id + 3 if hero else 0,
        28: HAND_LIMIT,
        29: 3 if first else 4,
        30: controller,  # PLAYER_ID
        31: controller,  # TEAM_ID
        49: 1,
        50: controller,
        53: player.id + 2,
        176: 10,  # MAXRESOURCES
        202: 2,  # PLAYER
        266: int(player.cards_played > 0),
        269: player.cards_played,
        291: sum(_spellpower(c) for c in player.board),
        295: player.temp_mana,
        296: player.overload_owed,
        305: 4 if player.mulligan_submitted else 1,  # DONE / INPUT
        317: player.minions_played,
        326: player.count(ids.AUCHENAI_SOULPRIEST),
        334: player.weapon.entity_id + 3 if player.weapon else 0,
        393: player.overload_locked,
        406: int(player.hero_power_used),
        1646: power.entity_id + 3 if power else 0,
    }


@cache
def _printed_tags(key: str, silenced: bool) -> dict[int, int]:
    """Cache printed data only. The caller takes a copy for every entity."""
    definition = CARDS[key]
    tags = {
        48: definition.cost,
        199: _CLASS[definition.card_class],
        200: _RACE[definition.tribe],
        202: _TYPE[definition.type],
    }
    if definition.collectible:
        tags[321] = 1
        if definition.limit == 1:
            tags[114] = 1  # ELITE
            tags[203] = 5  # LEGENDARY
    if definition.type in ("MINION", "HERO", "WEAPON"):
        tags[47] = definition.attack
        tags[45] = definition.health
        tags[188] = int(silenced)
        tags[192] = 0 if silenced else definition.spell_damage
    if not silenced:
        if definition.overload:
            tags[215] = definition.overload
        for keyword in sorted(definition.keywords):
            # Consumed Divine Shields and broken Stealth stay off until granted again.
            if keyword in _MECHANIC and keyword not in ("DIVINE_SHIELD", "STEALTH"):
                tags[_MECHANIC[keyword]] = 1
    return tags


def _card(state: State, card: Card, position: int) -> dict[int, int]:
    player = card.player
    definition = card.definition
    hero: Card | None = getattr(player, "hero", None)
    hero_power: Card | None = getattr(player, "hero_power", None)
    # A replacement power is also present in the engine's removed list.
    power = card is hero_power
    zone = 1 if power else _ZONE[card.zone] if card.zone else 6
    controller = card.owner_id if card.death_record else player.id
    tags = _printed_tags(card.id, card.silenced).copy()
    tags[49] = zone
    tags[50] = controller + 1
    tags[51] = card.owner_id + 1
    tags[53] = card.entity_id + 3
    tags[263] = position
    if card.zone == "hand":
        if hero:
            tags[48] = card.cost
        if card.entered_hand >= 0:
            tags[273] = max(0, state.turn - card.entered_hand)
    if card.zone == "board":
        tags[271] = max(0, state.turn - card.entered_play)
        tags[360] = int(card.destroyed)
        if player.commanding_shout:
            tags[337] = 1  # HEALTH_MINIMUM
    if zone == 1 and hero_power and hero:
        tags[43] = int(_exhausted(state, player, card))
    if power:
        tags[406] = int(player.hero_power_used)
        if hero:
            tags[313] = hero.entity_id + 3  # CREATOR
    if card.type in ("MINION", "HERO", "WEAPON"):
        if zone == 1 or card.modifiers or card.damage:
            tags[47] = card.visible_attack
            tags[45] = card.visible_health
        tags[44] = card.damage
        tags[297] = card.attacks
        tags[260] = int(bool(card.tag("FROZEN")))
        tags[192] += card.tag("SPELL_DAMAGE")
    if card.type == "HERO":
        tags[292] = player.armor if card is hero else 0
        if card is not hero:
            tags[47] = definition.attack
        elif player is not state.active and player.weapon and player.weapon.durability:
            tags[47] = max(0, tags[47] - player.weapon.attack)
    elif card.type == "WEAPON":
        # Readers use HEALTH or the older DURABILITY, both before damage.
        tags[45] = tags[187] = card.durability + card.durability_lost
        tags[44] = card.durability_lost
    for keyword in card.tags:
        if keyword in _MECHANIC and card.has(keyword):
            tags[_MECHANIC[keyword]] = 1
    for modifier in card.modifiers:
        if modifier.keyword in _MECHANIC:
            tags[_MECHANIC[modifier.keyword]] = 1
        if modifier.keyword in DEATHRATTLES:
            tags[217] = 1
        if modifier.enrage:
            tags[212] = 1
    if card.zone == "board" and card.has("CHARGE"):
        tags[197] = 1  # Includes continuous effects from other cards.
    if 1211 in tags:
        tags[311] = tags[332] = 1  # Classic spell and hero power restrictions
    if card.zone == "hero" and card.attack_limit == 2:
        tags[189] = 1
    return tags


def project(state: State) -> dict[int, tuple[str, dict[int, int]]]:
    """Return all entities. A missing tag has value zero when diffing frames."""
    game = {
        19: {"MULLIGAN": 4, "MAIN": 10, "COMPLETED": 15}[state.phase],
        20: state.turn,
        49: 1,  # PLAY
        53: 1,  # ENTITY_ID
        202: 1,  # GAME
        204: 3 if state.over else 2,  # COMPLETE / RUNNING
    }
    entities = {1: ("", game)}
    positions: dict[Card, int] = {}
    for player in state.players:
        entities[player.id + 2] = ("", _player(state, player))
        for zone in (player.hand, player.deck, player.board, player.secrets):
            positions.update((card, i) for i, card in enumerate(zone, 1))
    positions.update((card, i) for i, card in enumerate(state.tracking, 1))
    for card in state.cards.values():
        tags = _card(state, card, positions.get(card, 0))
        entities[card.entity_id + 3] = (card_id(card.id), tags)
    return entities
