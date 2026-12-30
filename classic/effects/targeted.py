"""Spells whose selected option targets a character.

Target restrictions were checked before the spell was cast. A redirect can
put a spell on a character the player could not have selected.
"""

from .. import ids
from ..model import Card
from .common import discard_random
from .registry import Play, targeted

DAMAGE = {
    ids.MOONFIRE: 1,
    ids.FIREBALL: 6,
    ids.ARCANE_SHOT: 2,
    ids.HOLY_SMITE: 2,
    ids.BACKSTAB: 2,
    ids.LAVA_BURST: 5,
    ids.LIGHTNING_BOLT: 3,
    ids.PYROBLAST: 10,
    ids.SHADOW_BOLT: 4,
    ids.STARFALL: 5,
}
DAMAGE_AND_DRAW = {
    ids.HAMMER_OF_WRATH: 3,
    ids.ROGUES_DO_IT: 4,
    ids.SHIV: 1,
    ids.STARFIRE: 5,
}
DRAIN = {ids.DRAIN_LIFE: 2, ids.HOLY_FIRE: 5}
STATS = {
    ids.BLESSING_OF_KINGS: (4, 4),
    ids.BLESSING_OF_MIGHT: (3, 0),
    ids.RAMPAGE: (3, 3),
    ids.BANANAS: (1, 1),
}
DEMONS = (
    ids.BLOOD_IMP,
    ids.VOIDWALKER,
    ids.FLAME_IMP,
    ids.DREAD_INFERNAL,
    ids.FELSTALKER,
    ids.FELGUARD,
)


@targeted(*DAMAGE)
def direct_damage(play: Play, target: Card) -> None:
    play.spell_hit(target, DAMAGE[play.source.id])


@targeted(*DAMAGE_AND_DRAW)
def damage_and_draw(play: Play, target: Card) -> None:
    play.spell_hit(target, DAMAGE_AND_DRAW[play.source.id])
    play.state.draw(play.player, check_deaths=True)


@targeted(*DRAIN)
def drain(play: Play, target: Card) -> None:
    play.spell_hit(target, DRAIN[play.source.id])
    play.state.restore(play.source, play.player.hero, DRAIN[play.source.id])


@targeted(*STATS)
def add_stats(play: Play, target: Card) -> None:
    target.buff(*STATS[play.source.id])


@targeted(ids.ASSASSINATE, ids.EXECUTE, ids.SHADOW_WORD_DEATH, ids.SHADOW_WORD_PAIN)
def destroy(play: Play, target: Card) -> None:
    target.destroy()


@targeted(ids.DREAM, ids.SAP, ids.SHADOWSTEP)
def bounce(play: Play, target: Card) -> None:
    play.state.bounce(target, -2 if play.source.id == ids.SHADOWSTEP else 0)


@targeted(ids.SILENCE)
def silence(play: Play, target: Card) -> None:
    play.state.silence(target)


@targeted(ids.FROST_SHOCK, ids.FROSTBOLT)
def damage_and_freeze(play: Play, target: Card) -> None:
    play.spell_hit(target, 1 if play.source.id == ids.FROST_SHOCK else 3)
    if target.health or target.type == "HERO":
        target.tags["FROZEN"] = 1


@targeted(ids.ICE_LANCE)
def ice_lance(play: Play, target: Card) -> None:
    if target.tag("FROZEN"):
        play.spell_hit(target, 4)
    else:
        target.tags["FROZEN"] = 1


@targeted(ids.EARTH_SHOCK)
def earth_shock(play: Play, target: Card) -> None:
    play.state.silence(target)
    if target.zone == "board":
        play.spell_hit(target, 1)


@targeted(ids.EVISCERATE)
def eviscerate(play: Play, target: Card) -> None:
    play.spell_hit(target, 4 if play.combo else 2)


@targeted(ids.INNER_RAGE)
def inner_rage(play: Play, target: Card) -> None:
    play.spell_hit(target, 1)
    target.buff(2)


@targeted(ids.KILL_COMMAND)
def kill_command(play: Play, target: Card) -> None:
    play.spell_hit(target, 5 if any(c.tribe == "BEAST" for c in play.player.board) else 3)


@targeted(ids.MORTAL_STRIKE)
def mortal_strike(play: Play, target: Card) -> None:
    play.spell_hit(target, 6 if play.player.hero.health <= 12 else 4)


@targeted(ids.SHIELD_SLAM)
def shield_slam(play: Play, target: Card) -> None:
    play.spell_hit(target, play.player.armor)


@targeted(ids.SAVAGERY)
def savagery(play: Play, target: Card) -> None:
    play.spell_hit(target, play.player.hero.attack)


@targeted(ids.SOULFIRE)
def soulfire(play: Play, target: Card) -> None:
    play.spell_hit(target, 4)
    discard_random(play.state, play.player, 1)


@targeted(ids.WRATH)
def wrath(play: Play, target: Card) -> None:
    play.spell_hit(target, 1 if play.choice == "draw" else 3)
    if play.choice == "draw":
        play.state.draw(play.player, check_deaths=True)


@targeted(ids.MORTAL_COIL, ids.SLAM)
def conditional_draw(play: Play, target: Card) -> None:
    coil = play.source.id == ids.MORTAL_COIL
    play.spell_hit(target, 1 if coil else 2)
    if (target.health == 0) == coil:
        play.state.draw(play.player, check_deaths=True)


@targeted(ids.BANE_OF_DOOM)
def bane_of_doom(play: Play, target: Card) -> None:
    state = play.state
    player = play.player
    play.spell_hit(target, 2)
    if not target.health and not player.full:
        state.summon(player, state.rng.choice(DEMONS))


@targeted(ids.HOLY_WRATH)
def holy_wrath(play: Play, target: Card) -> None:
    drawn = play.state.draw(play.player, check_deaths=True)
    if drawn:
        play.spell_hit(target, drawn.definition.cost)


@targeted(ids.DEMONFIRE)
def demonfire(play: Play, target: Card) -> None:
    if target.player is play.player and target.tribe == "DEMON":
        target.buff(2, 2)
    else:
        play.spell_hit(target, 2)


@targeted(ids.SWIPE)
def swipe(play: Play, target: Card) -> None:
    player = play.player
    hits = [(target, player.spell_damage(4))]
    hits.extend(
        (other, player.spell_damage(1)) for other in target.player.characters if other is not target
    )
    play.state.damage_group(play.source, hits)


@targeted(ids.EXPLOSIVE_SHOT)
def explosive_shot(play: Play, target: Card) -> None:
    adjacent = target.adjacent()
    play.spell_hit(target, 5)
    for other in adjacent:
        play.spell_hit(other, 2)


@targeted(ids.CONE_OF_COLD)
def cone_of_cold(play: Play, target: Card) -> None:
    if target.zone == "board":
        slot = target.position
        amount = play.player.spell_damage(1)
        for other in target.player.board[max(0, slot - 1) : slot + 2]:
            play.state.damage(play.source, other, amount)
            if other.health:
                other.tags["FROZEN"] = 1


@targeted(ids.BETRAYAL)
def betrayal(play: Play, target: Card) -> None:
    damage = target.attack
    for other in target.adjacent():
        play.state.damage(target, other, damage)


@targeted(ids.SHADOWFLAME)
def shadowflame(play: Play, target: Card) -> None:
    player = play.player
    amount = player.spell_damage(target.attack)
    target.destroy()
    for other in player.enemy.board:
        play.state.damage(play.source, other, amount)


@targeted(ids.HEALING_TOUCH, ids.HOLY_LIGHT, ids.LAY_ON_HANDS)
def restore_health(play: Play, target: Card) -> None:
    state = play.state
    state.restore(play.source, target, 6 if play.source.id == ids.HOLY_LIGHT else 8)
    if play.source.id == ids.LAY_ON_HANDS:
        state.draw_many(play.player, 3)


@targeted(ids.NATURALIZE)
def naturalize(play: Play, target: Card) -> None:
    target.destroy()
    play.state.draw_many(play.player.enemy, 2)


@targeted(ids.SACRIFICIAL_PACT, ids.SIPHON_SOUL)
def destroy_and_heal(play: Play, target: Card) -> None:
    player = play.player
    target.destroy()
    if target is not player.hero:
        play.state.restore(
            play.source, player.hero, 5 if play.source.id == ids.SACRIFICIAL_PACT else 3
        )


@targeted(ids.MIND_CONTROL)
def mind_control(play: Play, target: Card) -> None:
    play.state.take_control(target, play.player)


@targeted(ids.SHADOW_MADNESS)
def shadow_madness(play: Play, target: Card) -> None:
    state = play.state
    previous = target.player
    if state.take_control(target, play.player):
        target.tags["RETURN_CONTROLLER_END_TURN"] = previous.id + 1
        target.tags["RETURN_CONTROLLER_ORDER"] = state.order()
        target.buff(
            keyword="CHARGE", temporary=True, source=play.source.instance_id + ":shadow_madness"
        )
        target.attacks = 0


@targeted(ids.HEX)
def hex(play: Play, target: Card) -> None:
    play.state.transform(target, ids.FROG)


@targeted(ids.POLYMORPH)
def polymorph(play: Play, target: Card) -> None:
    play.state.transform(target, ids.SHEEP)


@targeted(ids.CORRUPTION, ids.NIGHTMARE)
def destroy_next_turn(play: Play, target: Card) -> None:
    if play.source.id == ids.NIGHTMARE:
        target.buff(5, 5)
    # Keep the first application for each caster. The next play order marks
    # the boundary without changing the order numbers in existing replays.
    target.tags.setdefault(f"DESTROY_START_P{play.player.id + 1}", play.state.next_order)


@targeted(ids.BLESSING_OF_WISDOM)
def blessing_of_wisdom(play: Play, target: Card) -> None:
    tag = f"WISDOM_CONTROLLER_{play.player.id}"
    target.tags[tag] = target.tag(tag) + 1


@targeted(ids.ANCESTRAL_SPIRIT)
def ancestral_spirit(play: Play, target: Card) -> None:
    target.tags["ANCESTRAL_SPIRIT"] = target.tag("ANCESTRAL_SPIRIT") + 1


@targeted(ids.POWER_OVERWHELMING)
def power_overwhelming(play: Play, target: Card) -> None:
    target.buff(4, 4, temporary=True)
    target.tags["DESTROY_END_TURN"] = 1


@targeted(ids.BLESSED_CHAMPION)
def blessed_champion(play: Play, target: Card) -> None:
    target.buff(target.attack)


@targeted(ids.DIVINE_SPIRIT)
def divine_spirit(play: Play, target: Card) -> None:
    target.buff(0, target.health)


@targeted(ids.COLD_BLOOD)
def cold_blood(play: Play, target: Card) -> None:
    target.buff(4 if play.combo else 2)


@targeted(ids.HAND_OF_PROTECTION)
def hand_of_protection(play: Play, target: Card) -> None:
    target.tags["DIVINE_SHIELD"] = 1


@targeted(ids.HUMILITY)
def humility(play: Play, target: Card) -> None:
    target.buff(set_attack=1)


@targeted(ids.HUNTERS_MARK)
def hunters_mark(play: Play, target: Card) -> None:
    target.set_health(1)


@targeted(ids.INNER_FIRE)
def inner_fire(play: Play, target: Card) -> None:
    target.buff(set_attack=target.health)


@targeted(ids.ANCESTRAL_HEALING)
def ancestral_healing(play: Play, target: Card) -> None:
    play.state.restore(play.source, target, target.damage)
    target.buff(keyword="TAUNT")


@targeted(ids.BESTIAL_WRATH)
def bestial_wrath(play: Play, target: Card) -> None:
    target.buff(2, keyword="IMMUNE", temporary=True)


@targeted(ids.CHARGE)
def charge(play: Play, target: Card) -> None:
    target.buff(2, keyword="CHARGE", source=play.source.instance_id)


@targeted(ids.MARK_OF_THE_WILD)
def mark_of_the_wild(play: Play, target: Card) -> None:
    target.buff(2, 2, keyword="TAUNT")


@targeted(ids.POWER_WORD_SHIELD)
def power_word_shield(play: Play, target: Card) -> None:
    target.buff(0, 2)
    play.state.draw(play.player, check_deaths=True)


@targeted(ids.ROCKBITER_WEAPON)
def rockbiter_weapon(play: Play, target: Card) -> None:
    target.buff(3, temporary=True)


@targeted(ids.WINDFURY)
def windfury(play: Play, target: Card) -> None:
    target.buff(keyword="WINDFURY")


@targeted(ids.MARK_OF_NATURE)
def mark_of_nature(play: Play, target: Card) -> None:
    if play.choice == "health_taunt":
        target.buff(0, 4, keyword="TAUNT")
    else:
        target.buff(4)
