"""The proposed attack, ordered Secrets, triggers and simultaneous strike."""

from . import ids
from .model import Card
from .state import State


def _alive(card: Card) -> bool:
    return card.zone in ("board", "hero") and card.health > 0


def _secrets(state: State, attacker: Card, original: Card) -> Card:
    defender = original.player
    target = original
    for secret in defender.secrets.copy():
        # Eligibility uses the declared target even after a redirect.
        if secret.zone != "secrets":
            continue
        alive = _alive(attacker)
        if secret.id == ids.NOBLE_SACRIFICE and not defender.full and alive:
            state.reveal(secret)
            target = state.summon(defender, ids.DEFENDER)
        elif secret.id == ids.SNAKE_TRAP and not defender.full and original is not defender.hero:
            state.reveal(secret)
            for _ in range(3):
                if not defender.full:
                    state.summon(defender, ids.SNAKE)
        elif secret.id == ids.FREEZING_TRAP and attacker.type == "MINION" and alive:
            state.reveal(secret)
            state.bounce(attacker, 2, defer=True)
        elif original is not defender.hero:
            continue
        elif secret.id == ids.VAPORIZE and attacker.type == "MINION" and alive:
            state.reveal(secret)
            attacker.damage = attacker.max_health
        elif secret.id == ids.MISDIRECTION and alive:
            candidates = [
                c
                for c in state.characters
                if c not in (attacker, original) and (c.type == "HERO" or c.health)
            ]
            if candidates:
                state.reveal(secret)
                target = state.rng.choice(candidates)
        elif secret.id == ids.ICE_BARRIER and alive:
            state.reveal(secret)
            defender.armor += 8
        elif secret.id == ids.EXPLOSIVE_TRAP:
            state.reveal(secret)
            amount = defender.spell_damage(2)
            for character in defender.enemy.characters:
                state.damage(secret, character, amount)
    return target


def attack(state: State, attacker: Card, declared: Card) -> None:
    player = attacker.player
    target = _secrets(state, attacker, declared)
    if attacker.type == "MINION" and (not _alive(attacker) or attacker.player is not player):
        state.deaths()
        return

    # Truesilver can heal through lethal Explosive Trap damage. Fatigue from
    # Blessing of Wisdom can also end the game before either strike.
    for p in state.players:
        for _ in range(attacker.tag(f"WISDOM_CONTROLLER_{p.id}")):
            state.draw(p)
    weapon = player.weapon if attacker is player.hero else None
    if weapon and weapon.id == ids.TRUESILVER_CHAMPION:
        state.restore(weapon, attacker, 2)
    if not all(_alive(c) for c in (attacker, target, player.hero, player.enemy.hero)):
        state.deaths()
        return

    strike, retaliation = attacker.attack, target.attack
    attacker.attacks += 1
    longbow = weapon and weapon.id == ids.GLADIATORS_LONGBOW
    if longbow:
        attacker.tags["IMMUNE"] = 1
    state.attacker = attacker
    state.damage(attacker, target, strike)
    if target.type == "MINION" or target is not declared:
        state.damage(target, attacker, retaliation)
    if longbow:
        attacker.tags.pop("IMMUNE")
    if weapon:
        if weapon.id == ids.GOREHOWL and target.type == "MINION":
            weapon.buff(-1)
        else:
            weapon.durability_lost += 1
        if not weapon.durability:
            state.move(weapon, "graveyard")
    attacker.tags.pop("STEALTH", None)
    state.deaths()
    state.attacker = None
