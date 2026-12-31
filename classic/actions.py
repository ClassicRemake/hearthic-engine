"""Generate concrete actions in turn order and validate against the same rules."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from . import ids
from .catalogue import BANNED, power_id
from .model import BOARD_LIMIT, SECRET_LIMIT, Card, Player
from .state import State


class IllegalAction(ValueError):
    """The submitted action cannot be played in this position."""


@dataclass(frozen=True, slots=True)
class Action:
    type: str
    player_id: int
    source: int = 0
    target: int = 0
    position: int = -1
    choice: str = ""
    choices: tuple[int, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "player_id": self.player_id,
            "source": self.source,
            "target": self.target,
            "position": self.position,
            "choice": self.choice,
            "replacements": [],
            "choices": list(self.choices),
        }

    @classmethod
    def parse(cls, data: Mapping[str, Any] | Action) -> Action:
        if not isinstance(data, (Action, Mapping)):
            raise IllegalAction("Expected an action mapping or Action")
        try:
            values = data.to_dict() if isinstance(data, Action) else dict(data)
            if values.pop("replacements", None):
                raise IllegalAction("Replacement entities cannot be supplied by a player")
            choices = values.get("choices", ())
            if not isinstance(choices, (list, tuple)):
                raise IllegalAction("Expected a sequence of mulligan choices")
            values["choices"] = tuple(choices)
            if values.get("choice") is None:
                values["choice"] = ""
            action = cls(**values)
        except TypeError as exc:
            raise IllegalAction("Malformed action") from exc
        numbers = (action.player_id, action.source, action.target, action.position, *action.choices)
        if any(type(n) is not int for n in numbers) or action.player_id not in (0, 1):
            raise IllegalAction("Invalid player, position or entity number")
        if not isinstance(action.type, str) or not isinstance(action.choice, str):
            raise IllegalAction("Expected action type and choice strings")
        return action


# The two options are in the same order as the actions offered to a player.
CHOOSE_ONE = {
    ids.ANCIENT_OF_LORE: ("draw", "heal"),
    ids.ANCIENT_OF_WAR: ("attack", "health_taunt"),
    ids.CENARIUS: ("buff", "treants"),
    ids.DRUID_OF_THE_CLAW: ("charge", "taunt"),
    ids.KEEPER_OF_THE_GROVE: ("damage", "silence"),
    ids.MARK_OF_NATURE: ("attack", "health_taunt"),
    ids.NOURISH: ("mana", "draw"),
    ids.POWER_OF_THE_WILD: ("buff", "panther"),
    ids.STARFALL: ("damage", "aoe"),
    ids.WRATH: ("damage", "draw"),
}

TOTEMS = (ids.HEALING_TOTEM, ids.SEARING_TOTEM, ids.STONECLAW_TOTEM, ids.WRATH_OF_AIR_TOTEM)
TARGETED_POWERS = {
    "HP_MAGE_FIREBLAST",
    "HP_PRIEST_LESSER_HEAL",
    "HP_SHADOWFORM_2",
    "HP_SHADOWFORM_3",
}
# Spells with a minimum board space requirement. Neither summoning
# Power Chord has that requirement in the June 2014 card definitions.
SUMMON_SPELLS = {
    ids.MIRROR_IMAGE,
    ids.FERAL_SPIRIT,
    ids.FORCE_OF_NATURE,
    ids.MINDGAMES,
    ids.UNLEASH_THE_HOUNDS,
    ids.ANIMAL_COMPANION,
    ids.MIND_CONTROL,
    ids.SHADOW_MADNESS,
}

TARGET_GROUPS = {
    "friendly_minion": {
        ids.ARGENT_PROTECTOR,
        ids.ANCIENT_BREWMASTER,
        ids.CHARGE,
        ids.HOUNDMASTER,
        ids.MASTER_OF_DISGUISE,
        ids.SHATTERED_SUN_CLERIC,
        ids.WINDSPEAKER,
        ids.YOUTHFUL_BREWMASTER,
        ids.TEMPLE_ENFORCER,
        ids.POWER_OVERWHELMING,
        ids.SHADOWFLAME,
        ids.SHADOWSTEP,
    },
    "enemy_minion": {
        ids.CABAL_SHADOW_PRIEST,
        ids.ALDOR_PEACEKEEPER,
        ids.ASSASSINATE,
        ids.BETRAYAL,
        ids.CORRUPTION,
        ids.MIND_CONTROL,
        ids.SAP,
        ids.SHADOW_MADNESS,
        ids.THE_BLACK_KNIGHT,
        ids.EXECUTE,
    },
    "any_minion": {
        ids.ABUSIVE_SERGEANT,
        ids.CRAZED_ALCHEMIST,
        ids.CRUEL_TASKMASTER,
        ids.DARK_IRON_DWARF,
        ids.BIG_GAME_HUNTER,
        ids.EXPLOSIVE_SHOT,
        ids.ANCESTRAL_HEALING,
        ids.ANCESTRAL_SPIRIT,
        ids.BACKSTAB,
        ids.BLESSED_CHAMPION,
        ids.BLESSING_OF_KINGS,
        ids.BLESSING_OF_MIGHT,
        ids.BLESSING_OF_WISDOM,
        ids.CONE_OF_COLD,
        ids.DEMONFIRE,
        ids.COLD_BLOOD,
        ids.DIVINE_SPIRIT,
        ids.EARTH_SHOCK,
        ids.HAND_OF_PROTECTION,
        ids.HEX,
        ids.HUMILITY,
        ids.HUNTERS_MARK,
        ids.INNER_FIRE,
        ids.INNER_RAGE,
        ids.MARK_OF_THE_WILD,
        ids.FACELESS_MANIPULATOR,
        ids.HUNGRY_CRAB,
        ids.IRONBEAK_OWL,
        ids.KIDNAPPER,
        ids.BANANAS,
        ids.SPELLBREAKER,
        ids.DREAM,
        ids.NIGHTMARE,
        ids.MORTAL_COIL,
        ids.NATURALIZE,
        ids.POLYMORPH,
        ids.POWER_WORD_SHIELD,
        ids.RAMPAGE,
        ids.SAVAGERY,
        ids.SHADOW_BOLT,
        ids.SHADOW_WORD_DEATH,
        ids.SHADOW_WORD_PAIN,
        ids.SHIELD_SLAM,
        ids.SILENCE,
        ids.SIPHON_SOUL,
        ids.SLAM,
        ids.WINDFURY,
        ids.BESTIAL_WRATH,
        ids.MARK_OF_NATURE,
        ids.WRATH,
    },
    "friendly_character": {
        ids.ROCKBITER_WEAPON,
    },
    "enemy_character": {
        ids.FROST_SHOCK,
        ids.SWIPE,
    },
    "any_character": {
        ids.EARTHEN_RING_FARSEER,
        ids.ELVEN_ARCHER,
        ids.ARCANE_SHOT,
        ids.BANE_OF_DOOM,
        ids.DRAIN_LIFE,
        ids.KILL_COMMAND,
        ids.EVISCERATE,
        ids.FIREBALL,
        ids.FROSTBOLT,
        ids.HAMMER_OF_WRATH,
        ids.HEALING_TOUCH,
        ids.HOLY_FIRE,
        ids.HOLY_LIGHT,
        ids.HOLY_SMITE,
        ids.ICE_LANCE,
        ids.FIRE_ELEMENTAL,
        ids.HOLY_WRATH,
        ids.LAVA_BURST,
        ids.LIGHTNING_BOLT,
        ids.MOONFIRE,
        ids.LAY_ON_HANDS,
        ids.FROST_ELEMENTAL,
        ids.SI_7_AGENT,
        ids.STORMPIKE_COMMANDO,
        ids.VOODOO_DOCTOR,
        ids.MORTAL_STRIKE,
        ids.PYROBLAST,
        ids.ROGUES_DO_IT,
        ids.SHIV,
        ids.SOULFIRE,
        ids.STARFIRE,
        ids.IRONFORGE_RIFLEMAN,
        ids.PERDITIONS_BLADE,
        ids.SACRIFICIAL_PACT,
    },
    "any_hero": {ids.ALEXSTRASZA},
}
TARGETS = {card_id: kind for kind, group in TARGET_GROUPS.items() for card_id in group}


def _target_kind(card: Card, choice: str) -> str | None:
    if card.id == ids.ANCIENT_OF_LORE:
        return "any_character" if choice == "heal" else None
    if card.id == ids.KEEPER_OF_THE_GROVE:
        return "any_minion" if choice == "silence" else "any_character"
    if card.id == ids.STARFALL:
        return "any_minion" if choice == "damage" else None
    if card.id in (ids.KIDNAPPER, ids.SI_7_AGENT) and not card.player.cards_played:
        return None
    return TARGETS.get(card.id)


def _allowed(card: Card, target: Card) -> bool:
    if target.player is not card.player and (target.has("STEALTH") or target.has("IMMUNE")):
        return False
    if card.type in ("SPELL", "HERO_POWER") and target.has("ELUSIVE"):
        return False
    if card.id == ids.CABAL_SHADOW_PRIEST:
        return target.attack <= 2
    if card.id == ids.BIG_GAME_HUNTER:
        return target.attack >= 7
    if card.id == ids.SHADOW_WORD_DEATH:
        return target.attack >= 5
    if card.id in (ids.SHADOW_MADNESS, ids.SHADOW_WORD_PAIN):
        return target.attack <= 3
    if card.id == ids.BACKSTAB:
        return target.damage == 0
    if card.id in (ids.EXECUTE, ids.RAMPAGE):
        return target.damage > 0
    if card.id == ids.THE_BLACK_KNIGHT:
        return target.has("TAUNT")
    if card.id in (ids.BESTIAL_WRATH, ids.HOUNDMASTER):
        return target.tribe == "BEAST"
    if card.id == ids.HUNGRY_CRAB:
        return target.tribe == "MURLOC"
    if card.id == ids.SACRIFICIAL_PACT:
        return target.tribe == "DEMON" or target.id == "HERO_JARAXXUS"
    return True


def _targets(card: Card, kind: str | None) -> list[int]:
    if not kind:
        return [0]
    p = card.player
    scope, category = kind.split("_")
    players = {"friendly": (p,), "enemy": (p.enemy,), "any": (p, p.enemy)}[scope]
    targets = []
    for side in players:
        if category != "minion" and _allowed(card, side.hero):
            targets.append(side.hero.entity_id)
        if category != "hero":
            targets.extend(t.entity_id for t in side.board if _allowed(card, t))
    if not targets and card.type == "MINION" and card.id not in CHOOSE_ONE:
        return [0]  # An ordinary Battlecry may be skipped only with no legal target.
    return targets


def _playable(card: Card) -> bool:
    p = card.player
    if card.type in ("HERO", "HERO_POWER") or card.id in BANNED or card.cost > p.mana:
        return False
    if p.full and (card.type == "MINION" or card.id in SUMMON_SPELLS):
        return False
    if card.has("SECRET") and (len(p.secrets) >= SECRET_LIMIT or p.secret(card.id)):
        return False
    if card.id in (ids.DEADLY_POISON, ids.BLADE_FLURRY):
        return bool(p.weapon and p.weapon.durability)
    if card.id in (ids.CLEAVE, ids.FORKED_LIGHTNING, ids.MULTI_SHOT):
        return len(p.enemy.board) >= 2
    if card.id in (ids.DEADLY_SHOT, ids.UNLEASH_THE_HOUNDS):
        return bool(p.enemy.board)
    if card.id == ids.BRAWL:
        return len(p.board) + len(p.enemy.board) >= 2
    if card.id == ids.CABAL_SHADOW_PRIEST and len(p.board) == BOARD_LIMIT - 1:
        return not any(_allowed(card, t) for t in p.enemy.board)
    return True


def _plays(card: Card) -> Iterator[Action]:
    if not _playable(card):
        return
    p = card.player
    positions = range(len(p.board) + 1) if card.type == "MINION" else (-1,)
    for choice in CHOOSE_ONE.get(card.id, ("",)):
        if choice == "panther" and p.full:
            continue
        targets = _targets(card, _target_kind(card, choice))
        for position in positions:
            for target in targets:
                yield Action("play_card", p.id, card.entity_id, target, position, choice)


def available_totems(p: Player) -> list[str]:
    present = {c.id for c in p.board}
    return [card_id for card_id in TOTEMS if card_id not in present]


def _powers(p: Player) -> Iterator[Action]:
    if p.hero_power_used or p.mana < 2:
        return
    power = power_id(p.hero_power.definition)
    if power in ("HP_PALADIN_REINFORCE", "HERO_JARAXXUS_HP", "HP_SHAMAN_TOTEMIC_CALL") and p.full:
        return
    if power == "HP_SHAMAN_TOTEMIC_CALL" and not available_totems(p):
        return
    kind = "any_character" if power in TARGETED_POWERS else None
    for target in _targets(p.hero_power, kind):
        yield Action("hero_power", p.id, p.hero_power.entity_id, target)


def decision_player(state: State) -> Player:
    if state.phase == "MULLIGAN" and state.active.mulligan_submitted:
        return state.active.enemy
    return state.active


def legal_actions(state: State) -> Iterator[Action]:
    if state.over:
        return
    p = decision_player(state)
    if state.tracking:
        for card in state.tracking:
            yield Action("tracking_choice", p.id, card.entity_id)
        return
    if state.phase == "MULLIGAN":
        for mask in range(1 << len(p.hand)):
            choices = tuple(c.entity_id for i, c in enumerate(p.hand) if mask & (1 << i))
            yield Action("mulligan", p.id, choices=choices)
        return
    yield Action("end_turn", p.id)
    defenders = [c for c in p.enemy.board if not c.has("STEALTH") and not c.has("IMMUNE")]
    taunts = [c for c in defenders if c.has("TAUNT")]
    if not p.enemy.hero.has("IMMUNE"):
        defenders.append(p.enemy.hero)
    for attacker in [*p.board, p.hero]:
        if attacker.can_attack(state.turn):
            for target in taunts or defenders:
                yield Action("attack", p.id, attacker.entity_id, target.entity_id)
    for card in p.hand:
        yield from _plays(card)
    yield from _powers(p)


def validate(state: State, submitted: Mapping[str, Any] | Action) -> Action:
    action = Action.parse(submitted)
    if state.over:
        raise IllegalAction("Game is complete")
    if action.choices and action.type != "mulligan":
        raise IllegalAction("Only a mulligan accepts replacement choices")
    if action.choice and action.type != "play_card":
        raise IllegalAction("Only a card play accepts a Choose One selection")
    p = state.players[action.player_id]
    if action.type == "concede":
        return action
    if state.phase == "MULLIGAN":
        if action.type == "start_game":
            return action
        selected = set(action.choices)
        if (
            action.type == "mulligan"
            and not p.mulligan_submitted
            and len(selected) == len(action.choices)
            and selected <= {c.entity_id for c in p.hand}
        ):
            return action
        raise IllegalAction("Invalid mulligan")
    if p is not state.active:
        raise IllegalAction("Inactive player")
    if action.type == "play_card" and action.source in state.cards:
        card = state.cards[action.source]
        choice = action.choice
        if card.id in CHOOSE_ONE:
            options = CHOOSE_ONE[card.id]
            suffixes = (
                "ba"
                if card.id in (ids.ANCIENT_OF_WAR, ids.POWER_OF_THE_WILD, ids.STARFALL)
                else "ab"
            )
            aliases = {card.id + suffix: opt for suffix, opt in zip(suffixes, options)}
            if card.id == ids.DRUID_OF_THE_CLAW:
                aliases.update({ids.CAT_FORM: "charge", ids.BEAR_FORM: "taunt"})
            choice = aliases.get(choice, choice or options[0])
        position = action.position
        if position == -1 and card.type == "MINION":
            position = len(p.board)
        action = Action("play_card", p.id, card.entity_id, action.target, position, choice)
    if action not in legal_actions(state):
        raise IllegalAction(f"Illegal {action.type!r} action for player {p.id}")
    return action
