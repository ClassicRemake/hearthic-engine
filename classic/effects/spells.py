"""Spells resolved without a selected target."""

from itertools import combinations

from .. import ids
from ..catalogue import power_id
from ..model import HAND_LIMIT, Card
from ..state import State
from .common import replace_power, tutor
from .registry import Play, untargeted

SUMMONS = {
    ids.MIRROR_IMAGE: (ids.MIRROR_IMAGE_TOKEN, 2),
    ids.FORCE_OF_NATURE: (ids.FORCE_OF_NATURE_TREANT, 3),
    ids.FERAL_SPIRIT: (ids.SPIRIT_WOLF, 2),
}
COMPANIONS = (ids.MISHA, ids.LEOKK, ids.HUFFER)
HORDE_WARRIORS = (
    ids.FROSTWOLF_GRUNT,
    ids.THRALLMAR_FARSEER,
    ids.SILVERMOON_GUARDIAN,
    ids.CAIRNE_BLOODHOOF,
    ids.TAUREN_WARRIOR,
    ids.SENJIN_SHIELDMASTA,
)
HERO_ATTACK = {ids.BITE: (4, 4), ids.CLAW: (2, 2), ids.HEROIC_STRIKE: (4, 0)}
BOARD_DAMAGE = {
    ids.ARCANE_EXPLOSION: 1,
    ids.BLIZZARD: 2,
    ids.FAN_OF_KNIVES: 1,
    ids.STARFALL: 2,
}


def _copy_to_hand(s: State, original: Card) -> None:
    p = s.active
    copy = s.create(original.id, p)
    copy.entered_hand = s.turn
    s.move(copy, "hand" if len(p.hand) < HAND_LIMIT else "removed")


@untargeted(ids.THE_COIN, ids.INNERVATE)
def temporary_mana(play: Play) -> None:
    play.player.gain_temporary_mana(1 if play.source.id == ids.THE_COIN else 2)


@untargeted(*HERO_ATTACK)
def hero_attack(play: Play) -> None:
    player = play.player
    attack, armor = HERO_ATTACK[play.source.id]
    player.hero.buff(attack, temporary=True)
    player.armor += armor


@untargeted(ids.PREPARATION)
def preparation(play: Play) -> None:
    play.player.next_spell_discount = 3


@untargeted(ids.WILD_GROWTH)
def wild_growth(play: Play) -> None:
    state = play.state
    player = play.player
    if player.max_mana < 10:
        player.max_mana += 1
        player.temp_mana = max(0, player.temp_mana - 1)
    else:
        excess = state.create(ids.EXCESS_MANA, player)
        excess.entered_hand = state.turn
        state.move(excess, "hand" if len(player.hand) < HAND_LIMIT else "removed")


@untargeted(ids.NOURISH)
def nourish(play: Play) -> None:
    player = play.player
    if play.choice == "draw":
        play.state.draw_many(player, 3)
    else:
        player.max_mana = min(10, player.max_mana + 2)
        player.mana = min(player.max_mana + player.temp_mana, player.mana + 2)


@untargeted(ids.DEADLY_POISON)
def deadly_poison(play: Play) -> None:
    player = play.player
    if player.weapon:
        player.weapon.buff(2)


@untargeted(ids.UPGRADE)
def upgrade(play: Play) -> None:
    player = play.player
    if player.weapon:
        player.weapon.buff(1, durability=1)
    else:
        play.state.equip(player, ids.HEAVY_AXE)


@untargeted(ids.BLADE_FLURRY)
def blade_flurry(play: Play) -> None:
    state = play.state
    player = play.player
    if player.weapon:
        amount = player.spell_damage(player.weapon.attack)
        state.move(player.weapon, "graveyard")
        for character in play.enemy.characters:
            state.damage(play.source, character, amount)
        state.move(play.source, "graveyard")


@untargeted(ids.ARCANE_INTELLECT, ids.SPRINT)
def draw_cards(play: Play) -> None:
    play.state.draw_many(play.player, 2 if play.source.id == ids.ARCANE_INTELLECT else 4)


@untargeted(ids.EXCESS_MANA)
def excess_mana(play: Play) -> None:
    play.state.draw(play.player, check_deaths=True)


@untargeted(ids.DIVINE_FAVOR)
def divine_favor(play: Play) -> None:
    player = play.player
    play.state.draw_many(player, len(play.enemy.hand) - len(player.hand))


@untargeted(ids.BATTLE_RAGE)
def battle_rage(play: Play) -> None:
    player = play.player
    for _ in range(sum(c.damage > 0 for c in player.characters)):
        play.state.draw(player)


@untargeted(ids.SHIELD_BLOCK)
def shield_block(play: Play) -> None:
    player = play.player
    player.armor += 5
    play.state.draw(player, check_deaths=True)


@untargeted(ids.COMMANDING_SHOUT)
def commanding_shout(play: Play) -> None:
    player = play.player
    player.commanding_shout = True
    play.state.draw(player, check_deaths=True)


@untargeted(ids.FAR_SIGHT)
def far_sight(play: Play) -> None:
    drawn = play.state.draw(play.player, check_deaths=True)
    if drawn:
        drawn.cost_adjust -= 3


@untargeted(ids.SENSE_DEMONS)
def sense_demons(play: Play) -> None:
    state = play.state
    player = play.player
    for _ in range(2):
        if not tutor(state, player, "DEMON") and len(player.hand) < HAND_LIMIT:
            state.give(player, ids.WORTHLESS_IMP)


@untargeted(ids.TRACKING)
def tracking(play: Play) -> None:
    state = play.state
    player = play.player
    if player.deck:
        # While the choice is pending, Tracking follows any cards burned by cast triggers.
        state.move(play.source, "removed")
        state.tracking_source = play.source
        for card in player.deck[:3]:
            state.move(card, "tracking", reset=False)


@untargeted(ids.MIND_VISION)
def mind_vision(play: Play) -> None:
    state = play.state
    enemy = play.enemy
    if enemy.hand:
        _copy_to_hand(state, state.rng.choice(enemy.hand))


@untargeted(ids.THOUGHTSTEAL)
def thoughtsteal(play: Play) -> None:
    state = play.state
    enemy = play.enemy
    # Choose the subset in one draw. Keep the two cards in deck order.
    subsets = list(combinations(enemy.deck, min(2, len(enemy.deck))))
    for original in state.rng.choice(subsets):
        _copy_to_hand(state, original)


@untargeted(ids.SHADOWFORM)
def shadowform(play: Play) -> None:
    player = play.player
    current = power_id(player.hero_power.definition)
    if current != "HP_SHADOWFORM_3":
        replace_power(
            play.state,
            player,
            "HP_SHADOWFORM_3" if current == "HP_SHADOWFORM_2" else "HP_SHADOWFORM_2",
        )


@untargeted(*SUMMONS, ids.I_AM_MURLOC)
def summons(play: Play) -> None:
    player = play.player
    if play.source.id == ids.I_AM_MURLOC:
        token, count = ids.MURLOC, play.state.rng.choice((3, 4, 5))
    else:
        token, count = SUMMONS[play.source.id]
    for _ in range(count):
        if not player.full:
            play.state.summon(player, token)


@untargeted(ids.ANIMAL_COMPANION, ids.POWER_OF_THE_HORDE)
def summon_random_minion(play: Play) -> None:
    state = play.state
    player = play.player
    pool = COMPANIONS if play.source.id == ids.ANIMAL_COMPANION else HORDE_WARRIORS
    minion = state.rng.choice(pool)
    if not player.full:
        state.summon(player, minion)


@untargeted(ids.MINDGAMES)
def mindgames(play: Play) -> None:
    state = play.state
    player = play.player
    if not player.full:
        minions = [c.id for c in play.enemy.deck if c.type == "MINION"]
        state.summon(player, state.rng.choice(minions) if minions else ids.SHADOW_OF_NOTHING)


@untargeted(ids.UNLEASH_THE_HOUNDS)
def unleash_the_hounds(play: Play) -> None:
    player = play.player
    for _ in range(len(play.enemy.board)):
        if not player.full:
            play.state.summon(player, ids.HOUND)


@untargeted(ids.POWER_OF_THE_WILD)
def power_of_the_wild(play: Play) -> None:
    player = play.player
    if play.choice == "panther":
        if not player.full:
            play.state.summon(player, ids.PANTHER)
    else:
        for minion in player.board:
            minion.buff(1, 1)


@untargeted(ids.EQUALITY)
def equality(play: Play) -> None:
    for minion in play.state.minions:
        minion.set_health(1)


@untargeted(ids.CONCEAL)
def conceal(play: Play) -> None:
    for minion in play.player.board:
        if not minion.has("STEALTH"):
            minion.tags.update(STEALTH=1, STEALTH_UNTIL_NEXT_TURN=1)


@untargeted(ids.FLARE)
def flare(play: Play) -> None:
    state = play.state
    for minion in state.minions:
        minion.tags.pop("STEALTH", None)
    for secret in play.enemy.secrets.copy():
        state.move(secret, "graveyard")
    state.draw(play.player, check_deaths=True)


@untargeted(ids.MASS_DISPEL)
def mass_dispel(play: Play) -> None:
    state = play.state
    for minion in play.enemy.board.copy():
        state.silence(minion)
    state.draw(play.player, check_deaths=True)


@untargeted(ids.TOTEMIC_MIGHT)
def totemic_might(play: Play) -> None:
    for minion in play.player.board:
        if minion.tribe == "TOTEM":
            minion.buff(0, 2)


@untargeted(ids.SOUL_OF_THE_FOREST)
def soul_of_the_forest(play: Play) -> None:
    for minion in play.player.board:
        minion.tags["SOUL_OF_FOREST"] = minion.tag("SOUL_OF_FOREST") + 1


@untargeted(ids.CIRCLE_OF_HEALING)
def circle_of_healing(play: Play) -> None:
    state = play.state
    for minion in state.minions:
        state.restore(play.source, minion, 4)


@untargeted(ids.BLOODLUST)
def bloodlust(play: Play) -> None:
    for minion in play.player.board:
        minion.buff(3, temporary=True)


@untargeted(ids.SAVAGE_ROAR)
def savage_roar(play: Play) -> None:
    for character in play.player.characters:
        character.buff(2, temporary=True)


@untargeted(ids.FROST_NOVA)
def frost_nova(play: Play) -> None:
    for minion in play.enemy.board:
        minion.tags["FROZEN"] = 1


@untargeted(ids.VANISH)
def vanish(play: Play) -> None:
    state = play.state
    for minion in sorted(state.minions, key=lambda c: c.play_order):
        state.bounce(minion, defer=True)


@untargeted(ids.DEADLY_SHOT)
def deadly_shot(play: Play) -> None:
    enemy = play.enemy
    if enemy.board:
        play.state.rng.choice(enemy.board).destroy()


@untargeted(ids.BRAWL)
def brawl(play: Play) -> None:
    state = play.state
    if state.minions:
        survivor = state.rng.choice(state.minions)
        for minion in state.minions:
            if minion is not survivor:
                minion.destroy()


@untargeted(ids.TWISTING_NETHER)
def twisting_nether(play: Play) -> None:
    for minion in play.state.minions:
        minion.destroy()


@untargeted(ids.SINISTER_STRIKE, ids.MIND_BLAST, ids.HEADCRACK)
def damage_enemy_hero(play: Play) -> None:
    player = play.player
    base = {ids.SINISTER_STRIKE: 3, ids.MIND_BLAST: 5, ids.HEADCRACK: 2}[play.source.id]
    play.state.damage(play.source, play.enemy.hero, player.spell_damage(base))
    if play.source.id == ids.HEADCRACK and play.combo:
        play.source.tags["HEADCRACK_RETURN"] = player.id + 1


@untargeted(ids.FLAMESTRIKE)
def flamestrike(play: Play) -> None:
    play.state.damage_group(
        play.source, [(minion, play.player.spell_damage(4)) for minion in play.enemy.board]
    )


@untargeted(*BOARD_DAMAGE)
def board_damage(play: Play) -> None:
    state = play.state
    player = play.player
    for minion in play.enemy.board.copy():
        state.damage(play.source, minion, player.spell_damage(BOARD_DAMAGE[play.source.id]))
        if play.source.id == ids.BLIZZARD and minion.health:
            minion.tags["FROZEN"] = 1
    if play.source.id == ids.FAN_OF_KNIVES:
        state.draw(player, check_deaths=True)


@untargeted(ids.CONSECRATION, ids.HOLY_NOVA)
def damage_enemies(play: Play) -> None:
    state = play.state
    player = play.player
    for character in play.enemy.characters:
        state.damage(play.source, character, player.spell_damage(2))
    if play.source.id == ids.HOLY_NOVA:
        for character in player.characters:
            state.restore(play.source, character, 2)


@untargeted(ids.YSERA_AWAKENS)
def ysera_awakens(play: Play) -> None:
    state = play.state
    for character in state.characters:
        if character.id != ids.YSERA:
            state.damage(play.source, character, play.player.spell_damage(5))


@untargeted(ids.HELLFIRE)
def hellfire(play: Play) -> None:
    state = play.state
    for character in state.characters:
        state.damage(play.source, character, play.player.spell_damage(3))


@untargeted(ids.WHIRLWIND)
def whirlwind(play: Play) -> None:
    state = play.state
    state.damage_group(
        play.source, [(minion, play.player.spell_damage(1)) for minion in state.minions]
    )


@untargeted(ids.LIGHTNING_STORM)
def lightning_storm(play: Play) -> None:
    state = play.state
    for minion in sorted(play.enemy.board, key=lambda c: c.play_order):
        state.damage(play.source, minion, play.player.spell_damage(2 + state.rng.index(2)))


@untargeted(ids.CLEAVE, ids.FORKED_LIGHTNING, ids.MULTI_SHOT)
def damage_two_minions(play: Play) -> None:
    state = play.state
    candidates = play.enemy.board.copy()
    for _ in range(min(2, len(candidates))):
        victim = candidates.pop(state.rng.index(len(candidates)))
        state.damage(
            play.source,
            victim,
            play.player.spell_damage(3 if play.source.id == ids.MULTI_SHOT else 2),
        )


@untargeted(ids.ARCANE_MISSILES, ids.AVENGING_WRATH)
def missiles(play: Play) -> None:
    state = play.state
    for _ in range(play.player.spell_damage(3 if play.source.id == ids.ARCANE_MISSILES else 8)):
        targets = [character for character in play.enemy.characters if character.health]
        if not targets:
            break
        state.damage(play.source, state.rng.choice(targets), 1)
