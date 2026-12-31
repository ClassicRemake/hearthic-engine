"""Attack proposals, ordered Secrets and the simultaneous strike."""

from . import ids
from .model import Card
from .state import State


def _alive(card: Card) -> bool:
    return card.zone in ("board", "hero") and card.living


def _alternatives(state: State, attacker: Card, original: Card) -> list[Card]:
    return [
        c
        for c in state.characters
        if c not in (attacker, original) and c.living and not c.has("IMMUNE")
    ]


def _secrets(state: State, attacker: Card, original: Card) -> Card:
    defender = original.player
    minion = attacker.type == "MINION"
    slots = defender.secrets.copy()
    target = original
    while defender.secrets:
        # A redirect changes the next proposal. Finish this queue first.
        proposed = target
        face = proposed is defender.hero
        can_redirect = face and bool(_alternatives(state, attacker, original))
        for secret in slots:
            if secret.zone != "secrets":
                continue
            present = not minion or _alive(attacker)
            if secret.id == ids.NOBLE_SACRIFICE and not defender.full:
                state.reveal(secret)
                replacement = state.summon(defender, ids.DEFENDER)
                if replacement:
                    target = replacement
            elif secret.id == ids.SNAKE_TRAP and not defender.full and not face:
                state.reveal(secret)
                for _ in range(3):
                    state.summon(defender, ids.SNAKE)
            elif secret.id == ids.FREEZING_TRAP and minion and present:
                state.reveal(secret)
                state.bounce(attacker, 2, defer=True)
            elif not face:
                continue
            elif secret.id == ids.VAPORIZE and minion and present:
                state.reveal(secret)
                attacker.destroy(direct=False)
            elif secret.id == ids.MISDIRECTION and present and can_redirect:
                # Earlier Secrets can remove a candidate, but cannot make
                # Misdirection eligible if it began without any alternatives.
                candidates = _alternatives(state, attacker, original)
                if candidates:
                    state.reveal(secret)
                    target = state.rng.choice(candidates)
            elif secret.id == ids.ICE_BARRIER:
                state.reveal(secret)
                defender.armor += 8
            elif secret.id == ids.EXPLOSIVE_TRAP:
                state.reveal(secret)
                amount = defender.spell_damage(2)
                state.damage_group(secret, [(c, amount) for c in defender.enemy.characters])
        if target is proposed or target.player is not defender:
            break
    return target


def attack(state: State, attacker: Card, declared: Card) -> None:
    player = attacker.player
    weapon = player.weapon if attacker is player.hero else None
    protected = weapon and weapon.id == ids.GLADIATORS_LONGBOW and not attacker.has("IMMUNE")
    if protected:
        attacker.tags["IMMUNE"] = 1

    target = _secrets(state, attacker, declared)
    # A doomed minion still has its grants until removal. A bounced one has
    # already left play. Truesilver may save the hero before combat begins.
    if not state.over and attacker.zone == "board":
        for grant in attacker.modifiers:
            if grant.keyword == "WISDOM":
                state.draw(state.players[grant.caster])
    if not state.over and weapon and weapon.id == ids.TRUESILVER_CHAMPION:
        state.restore(weapon, attacker, 2)

    if (
        not state.over
        and attacker.player is player
        and all(_alive(c) for c in (attacker, target, player.hero, player.enemy.hero))
    ):
        attacker.attacks += 1
        hits = [(attacker, target, attacker.attack)]
        if target.type == "MINION" or target is not declared:
            hits.append((target, attacker, target.attack))
        state.damage_batch(hits, primary=target)
        if weapon:
            if weapon.id == ids.GOREHOWL and target.type == "MINION":
                weapon.buff(-1)
            else:
                weapon.durability_lost += 1
            if not weapon.durability:
                state.move(weapon, "graveyard")
        attacker.tags.pop("STEALTH", None)

    if protected:
        attacker.tags.pop("IMMUNE", None)
    state.deaths()
