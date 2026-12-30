"""Minion and weapon plays. Summoning a token never runs its Battlecry."""

from .. import ids
from ..catalogue import CARDS
from ..model import Card
from .common import discard_random, replace_power, tutor
from .registry import Play, targeted, untargeted

DAMAGE = {
    ids.FIRE_ELEMENTAL: 3,
    ids.IRONFORGE_RIFLEMAN: 1,
    ids.STORMPIKE_COMMANDO: 2,
    ids.ELVEN_ARCHER: 1,
}
HEAL = {ids.EARTHEN_RING_FARSEER: 3, ids.VOODOO_DOCTOR: 2, ids.ANCIENT_OF_LORE: 5}
COMPANIONS = {
    ids.MURLOC_TIDEHUNTER: ids.MURLOC_SCOUT,
    ids.RAZORFEN_HUNTER: ids.BOAR,
    ids.SILVER_HAND_KNIGHT: ids.SQUIRE,
    ids.DRAGONLING_MECHANIC: ids.MECHANICAL_DRAGONLING,
}
INVENTIONS = (ids.HOMING_CHICKEN, ids.REPAIR_BOT, ids.EMBOLDENER_3000, ids.POULTRYIZER)
POWER_CHORDS = (ids.I_AM_MURLOC, ids.ROGUES_DO_IT, ids.POWER_OF_THE_HORDE)


@targeted(*DAMAGE)
def direct_damage(play: Play, target: Card) -> None:
    play.state.damage(play.source, target, DAMAGE[play.source.id])


@targeted(*HEAL)
def healing(play: Play, target: Card) -> None:
    play.state.restore(play.source, target, HEAL[play.source.id])


@targeted(ids.PERDITIONS_BLADE)
def perditions_blade(play: Play, target: Card) -> None:
    play.state.damage(play.source, target, 2 if play.combo else 1)


@targeted(ids.SI_7_AGENT)
def si_7_agent(play: Play, target: Card) -> None:
    play.state.damage(play.source, target, 2)


@targeted(ids.KEEPER_OF_THE_GROVE)
def keeper_of_the_grove(play: Play, target: Card) -> None:
    state = play.state
    if play.choice == "silence":
        state.silence(target)
    else:
        state.damage(play.source, target, 2)


@targeted(ids.BIG_GAME_HUNTER)
def big_game_hunter(play: Play, target: Card) -> None:
    if target.attack >= 7:
        target.destroy()


@targeted(ids.THE_BLACK_KNIGHT)
def black_knight(play: Play, target: Card) -> None:
    if target.has("TAUNT"):
        target.destroy()


@targeted(ids.CABAL_SHADOW_PRIEST)
def cabal_shadow_priest(play: Play, target: Card) -> None:
    if target.attack <= 2:
        play.state.take_control(target, play.player)


@targeted(ids.CRUEL_TASKMASTER)
def cruel_taskmaster(play: Play, target: Card) -> None:
    play.state.damage(play.source, target, 1)
    target.buff(2)


@targeted(ids.ABUSIVE_SERGEANT, ids.DARK_IRON_DWARF)
def temporary_attack(play: Play, target: Card) -> None:
    target.buff(2, temporary=True)


@targeted(ids.ALDOR_PEACEKEEPER)
def aldor_peacekeeper(play: Play, target: Card) -> None:
    target.buff(set_attack=1)


@targeted(ids.ARGENT_PROTECTOR)
def argent_protector(play: Play, target: Card) -> None:
    target.tags["DIVINE_SHIELD"] = 1


@targeted(ids.CRAZED_ALCHEMIST)
def crazed_alchemist(play: Play, target: Card) -> None:
    target.set_health(target.attack, target.health)


@targeted(ids.FROST_ELEMENTAL)
def frost_elemental(play: Play, target: Card) -> None:
    target.tags["FROZEN"] = 2 if target is play.player.hero else 1


@targeted(ids.IRONBEAK_OWL, ids.SPELLBREAKER)
def silence(play: Play, target: Card) -> None:
    play.state.silence(target)


@targeted(ids.WINDSPEAKER)
def windspeaker(play: Play, target: Card) -> None:
    target.buff(keyword="WINDFURY")


@targeted(ids.SHATTERED_SUN_CLERIC)
def shattered_sun_cleric(play: Play, target: Card) -> None:
    target.buff(1, 1)


@targeted(ids.HOUNDMASTER)
def houndmaster(play: Play, target: Card) -> None:
    if target.tribe == "BEAST":
        target.buff(2, 2, keyword="TAUNT")


@targeted(ids.HUNGRY_CRAB)
def hungry_crab(play: Play, target: Card) -> None:
    if target.tribe == "MURLOC":
        target.destroy()
        play.source.buff(2, 2)


@targeted(ids.FACELESS_MANIPULATOR)
def faceless_manipulator(play: Play, target: Card) -> None:
    play.source.definition = target.definition
    play.source.tags = target.tags.copy()
    play.source.damage = target.damage
    play.source.modifiers = target.modifiers.copy()
    play.source.summoning_sick = not play.source.has("CHARGE")


@targeted(ids.ALEXSTRASZA)
def alexstrasza(play: Play, target: Card) -> None:
    target.damage = max(0, target.max_health - 15)


@targeted(ids.ANCIENT_BREWMASTER, ids.YOUTHFUL_BREWMASTER, ids.KIDNAPPER)
def return_to_hand(play: Play, target: Card) -> None:
    play.state.bounce(target)


@targeted(ids.TEMPLE_ENFORCER)
def temple_enforcer(play: Play, target: Card) -> None:
    target.buff(0, 3)


@targeted(ids.MASTER_OF_DISGUISE)
def master_of_disguise(play: Play, target: Card) -> None:
    target.tags["STEALTH"] = 1
    target.tags.pop("STEALTH_UNTIL_NEXT_TURN", None)


@untargeted(*COMPANIONS)
def summon_companion(play: Play) -> None:
    play.state.summon_right(play.source, COMPANIONS[play.source.id])


@untargeted(ids.GELBIN_MEKKATORQUE)
def gelbin_mekkatorque(play: Play) -> None:
    if not play.player.full:
        play.state.summon_right(play.source, play.state.rng.choice(INVENTIONS))


@untargeted(ids.ELITE_TAUREN_CHIEFTAIN)
def elite_tauren_chieftain(play: Play) -> None:
    for player in (play.player, play.enemy):
        play.state.give(player, play.state.rng.choice(POWER_CHORDS))


@untargeted(ids.DEFIAS_RINGLEADER)
def defias_ringleader(play: Play) -> None:
    if play.combo:
        play.state.summon_right(play.source, ids.DEFIAS_BANDIT)


@untargeted(ids.LEEROY_JENKINS)
def leeroy_jenkins(play: Play) -> None:
    enemy = play.enemy
    for _ in range(2):
        if not enemy.full:
            play.state.summon(enemy, ids.WHELP)


@untargeted(ids.ONYXIA)
def onyxia(play: Play) -> None:
    player = play.player
    right = True
    while not player.full:
        play.state.summon(player, ids.WHELP, play.source.position + int(right))
        right = not right


@untargeted(ids.DRUID_OF_THE_CLAW)
def druid_of_the_claw(play: Play) -> None:
    play.source.definition = CARDS[ids.CAT_FORM if play.choice == "charge" else ids.BEAR_FORM]
    play.source.summoning_sick = not play.source.has("CHARGE")


@untargeted(ids.ANCIENT_OF_WAR)
def ancient_of_war(play: Play) -> None:
    if play.choice == "health_taunt":
        play.source.buff(0, 5, keyword="TAUNT")
    else:
        play.source.buff(5)


@untargeted(ids.CENARIUS)
def cenarius(play: Play) -> None:
    state = play.state
    player = play.player
    if play.choice == "treants":
        state.summon_right(play.source, ids.CENARIUS_TREANT)
        if not player.full:
            state.summon(player, ids.CENARIUS_TREANT, play.source.position)
    else:
        for other in player.board:
            if other is not play.source:
                other.buff(2, 2)


@untargeted(ids.LORD_JARAXXUS)
def lord_jaraxxus(play: Play) -> None:
    state = play.state
    player = play.player
    attacks = player.hero.attacks
    state.move(player.hero, "graveyard")
    player.armor = 0
    state.move(state.create("HERO_JARAXXUS", player), "hero")
    player.hero.attacks = attacks
    state.equip(player, ids.BLOOD_FURY)
    replace_power(state, player, "HERO_JARAXXUS_HP")
    state.move(play.source, "graveyard")


@untargeted(ids.AZURE_DRAKE, ids.GNOMISH_INVENTOR, ids.NOVICE_ENGINEER)
def draw_card(play: Play) -> None:
    play.state.draw(play.player, check_deaths=True)


@untargeted(ids.ANCIENT_OF_LORE)
def ancient_of_lore(play: Play) -> None:
    state = play.state
    player = play.player
    state.draw(player)
    state.draw(player)


@untargeted(ids.COLDLIGHT_ORACLE)
def coldlight_oracle(play: Play) -> None:
    state = play.state
    state.draw_many(play.player, 2)
    state.draw_many(play.enemy, 2)


@untargeted(ids.CAPTAINS_PARROT)
def captains_parrot(play: Play) -> None:
    tutor(play.state, play.player, "PIRATE")


@untargeted(ids.KING_MUKLA)
def king_mukla(play: Play) -> None:
    for _ in range(2):
        play.state.give(play.enemy, ids.BANANAS)


@untargeted(ids.FELSTALKER, ids.DOOMGUARD)
def discard(play: Play) -> None:
    discard_random(play.state, play.player, 1 if play.source.id == ids.FELSTALKER else 2)


@untargeted(ids.DEATHWING)
def deathwing(play: Play) -> None:
    state = play.state
    for minion in state.minions:
        if minion is not play.source:
            minion.destroy()
    for card in play.player.hand.copy():
        state.discard(card)


@untargeted(ids.MIND_CONTROL_TECH)
def mind_control_tech(play: Play) -> None:
    state = play.state
    enemy = play.enemy
    if len(enemy.board) >= 4:
        state.take_control(state.rng.choice(enemy.board), play.player)


@untargeted(ids.STAMPEDING_KODO)
def stampeding_kodo(play: Play) -> None:
    victims = [c for c in play.enemy.board if c.attack <= 2]
    if victims:
        play.state.rng.choice(victims).destroy()


@untargeted(ids.TINKMASTER_OVERSPARK)
def tinkmaster_overspark(play: Play) -> None:
    state = play.state
    candidates = [m for m in state.minions if m is not play.source]
    if candidates:
        state.transform(
            state.rng.choice(candidates), state.rng.choice((ids.SQUIRREL, ids.DEVILSAUR))
        )


@untargeted(ids.MAD_BOMBER)
def mad_bomber(play: Play) -> None:
    state = play.state
    for _ in range(3):
        targets = [c for c in state.characters if c is not play.source and c.health]
        if targets:
            state.damage(play.source, state.rng.choice(targets), 1)


@untargeted(ids.DREAD_INFERNAL)
def dread_infernal(play: Play) -> None:
    state = play.state
    for character in state.characters:
        if character is not play.source:
            state.damage(play.source, character, 1)


@untargeted(ids.FLAME_IMP, ids.PIT_LORD)
def damage_own_hero(play: Play) -> None:
    play.state.damage(play.source, play.player.hero, 3 if play.source.id == ids.FLAME_IMP else 5)


@untargeted(ids.NIGHTBLADE)
def nightblade(play: Play) -> None:
    play.state.damage(play.source, play.enemy.hero, 3)


@untargeted(ids.INJURED_BLADEMASTER)
def injured_blademaster(play: Play) -> None:
    play.state.damage(play.source, play.source, 4)


@untargeted(ids.DARKSCALE_HEALER)
def darkscale_healer(play: Play) -> None:
    for character in play.player.characters:
        play.state.restore(play.source, character, 2)


@untargeted(ids.GUARDIAN_OF_KINGS, ids.PRIESTESS_OF_ELUNE)
def heal_own_hero(play: Play) -> None:
    play.state.restore(
        play.source, play.player.hero, 6 if play.source.id == ids.GUARDIAN_OF_KINGS else 4
    )


@untargeted(ids.COLDLIGHT_SEER)
def coldlight_seer(play: Play) -> None:
    for minion in play.state.minions:
        if minion is not play.source and minion.tribe == "MURLOC":
            minion.buff(0, 2)


@untargeted(ids.BLOOD_KNIGHT)
def blood_knight(play: Play) -> None:
    shields = sum(c.tags.pop("DIVINE_SHIELD", 0) > 0 for c in play.state.minions)
    play.source.buff(3 * shields, 3 * shields)


@untargeted(ids.ANCIENT_MAGE)
def ancient_mage(play: Play) -> None:
    for minion in play.source.adjacent():
        minion.tags["SPELL_DAMAGE"] = minion.tag("SPELL_DAMAGE") + 1


@untargeted(ids.VOID_TERROR)
def void_terror(play: Play) -> None:
    attack = health = 0
    for minion in play.source.adjacent():
        attack += minion.attack
        health += minion.health
        minion.destroy()
    play.source.buff(attack, health)


@untargeted(ids.DEFENDER_OF_ARGUS, ids.SUNFURY_PROTECTOR)
def adjacent_taunt(play: Play) -> None:
    bonus = 1 if play.source.id == ids.DEFENDER_OF_ARGUS else 0
    for minion in play.source.adjacent():
        minion.buff(bonus, bonus, keyword="TAUNT")


@untargeted(ids.TWILIGHT_DRAKE)
def twilight_drake(play: Play) -> None:
    play.source.buff(0, len(play.player.hand))


@untargeted(ids.FROSTWOLF_WARLORD)
def frostwolf_warlord(play: Play) -> None:
    count = len(play.player.board) - 1
    play.source.buff(count, count)


@untargeted(ids.EDWIN_VANCLEEF)
def edwin_vancleef(play: Play) -> None:
    bonus = 2 * (play.player.cards_played - 1)
    play.source.buff(bonus, bonus)


@untargeted(ids.ACIDIC_SWAMP_OOZE, ids.HARRISON_JONES)
def destroy_weapon(play: Play) -> None:
    state = play.state
    enemy = play.enemy
    if enemy.weapon:
        count = enemy.weapon.durability
        state.move(enemy.weapon, "graveyard")
        if play.source.id == ids.HARRISON_JONES:
            for _ in range(count):
                state.draw(play.player)


@untargeted(ids.CAPTAIN_GREENSKIN)
def captain_greenskin(play: Play) -> None:
    player = play.player
    if player.weapon:
        player.weapon.buff(1, durability=1)


@untargeted(ids.BLOODSAIL_CORSAIR)
def bloodsail_corsair(play: Play) -> None:
    enemy = play.enemy
    if enemy.weapon and enemy.weapon.durability:
        enemy.weapon.durability_lost += 1
        if not enemy.weapon.durability:
            play.state.move(enemy.weapon, "graveyard")


@untargeted(ids.BLOODSAIL_RAIDER)
def bloodsail_raider(play: Play) -> None:
    player = play.player
    if player.weapon:
        play.source.buff(player.weapon.attack)


@untargeted(ids.ARATHI_WEAPONSMITH)
def arathi_weaponsmith(play: Play) -> None:
    play.state.equip(play.player, ids.BATTLE_AXE)


@untargeted(ids.KIRIN_TOR_MAGE)
def kirin_tor_mage(play: Play) -> None:
    play.player.free_secret = True


@untargeted(ids.MILLHOUSE_MANASTORM)
def millhouse_manastorm(play: Play) -> None:
    play.enemy.free_spells_next_turn = True


@untargeted(ids.ARCANE_GOLEM)
def arcane_golem(play: Play) -> None:
    enemy = play.enemy
    enemy.max_mana = min(10, enemy.max_mana + 1)


@untargeted(ids.FELGUARD)
def felguard(play: Play) -> None:
    player = play.player
    player.max_mana = max(0, player.max_mana - 1)
    player.mana = min(player.mana, player.max_mana)
