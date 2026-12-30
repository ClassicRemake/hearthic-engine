"""Shared rules for zone changes, summons, damage, healing and draws."""

from __future__ import annotations

from typing import Any

from . import ids
from .catalogue import CARDS, lookup
from .deaths import resolve_deaths
from .model import HAND_LIMIT, Card, Player, Zone
from .randomness import RandomStream


class State:
    def __init__(self, seed: int, first: int):
        self.rng = RandomStream(seed)
        self.players = (Player(0), Player(1))
        self.players[0].enemy, self.players[1].enemy = self.players[::-1]
        self.active = self.players[first]
        self.turn = 1
        self.phase = "MULLIGAN"
        self.winner: int | None = None
        self.cards: dict[int, Card] = {}
        self.next_order = 0
        self.attacker: Card | None = None
        self.tracking: list[Card] = []
        self.tracking_source: Card | None = None
        self.events: list[dict[str, Any]] = []

    @property
    def over(self) -> bool:
        return self.phase == "COMPLETED"

    def finish(self, winner: int | None) -> None:
        self.phase = "COMPLETED"
        self.winner = winner

    @property
    def minions(self) -> list[Card]:
        return self.players[0].board + self.players[1].board

    @property
    def characters(self) -> list[Card]:
        return self.players[0].characters + self.players[1].characters

    def order(self) -> int:
        value = self.next_order
        self.next_order += 1
        return value

    def create(self, card_id: str, player: Player, *, opening: bool = False) -> Card:
        number = len(self.cards) + 1
        instance = ("e" if opening else "n") + str(number)
        definition = CARDS.get(card_id) or lookup(card_id)
        card = Card(number, instance, definition, player, player.id)
        self.cards[number] = card
        return card

    def _health_bonuses(self) -> dict[Card, int]:
        return {m: m.health_aura for m in self.minions if m.damage}

    @staticmethod
    def _remove_lost_health(before: dict[Card, int]) -> None:
        for minion, old in before.items():
            if old and minion.zone == "board":
                minion.lose_health_bonus(old - minion.health_aura)

    def move(
        self,
        card: Card,
        zone: Zone,
        position: int = -1,
        *,
        to: Player | None = None,
        reset: bool = True,
    ) -> None:
        """Move one physical entity. A change of control preserves enchantments."""
        old = card.player
        player = to or old
        changing_sides = card.zone == zone == "board" and old is not player
        before = self._health_bonuses() if card.zone == "board" else {}
        singles = ("hero", "hero_power", "weapon")
        if card.zone and card.zone in singles:
            setattr(old, card.zone, None)
        elif card.zone == "tracking":
            self.tracking.remove(card)
        elif card.zone:
            getattr(old, card.zone).remove(card)

        card.player = player
        card.zone = zone
        if zone in ("board", "weapon", "hero", "secrets") and card.play_order < 0:
            card.play_order = self.order()
        if reset and zone in ("graveyard", "removed"):
            card.entered_play = card.play_order = -1
            card.attacks = 0
            card.tags.pop("DIVINE_SHIELD", None)
            card.tags.pop("STEALTH", None)
        if zone in singles:
            setattr(player, zone, card)
        elif zone == "tracking":
            self.tracking.append(card)
        else:
            destination = getattr(player, zone)
            destination.insert(len(destination) if position < 0 else position, card)
        if (
            zone == "board"
            and card.id in (ids.FORCE_OF_NATURE_TREANT, ids.FORCE_OF_NATURE_TREANT_ALT)
            and not card.silenced
        ):
            card.tags["FORCE_OF_NATURE"] = 1
        self._remove_lost_health(before)
        if changing_sides:
            # Only the active player can ready a stolen minion immediately.
            # A returned minion must wait for its controller's refresh, even
            # when Shadow Madness still grants Charge during the transfer.
            card.entered_play = self.turn
            card.summoning_sick = player is not self.active or not card.has("CHARGE")
            if not card.summoning_sick:
                card.attacks = 0
        else:
            card.summoning_sick = zone == "board" and not card.has("CHARGE")

    def equip(self, player: Player, weapon: Card | str) -> Card:
        if player.weapon:
            self.move(player.weapon, "graveyard")
        if isinstance(weapon, str):
            weapon = self.create(weapon, player)
        self.move(weapon, "weapon")
        return weapon

    def take_control(self, card: Card, player: Player) -> bool:
        if card.zone != "board":
            return False
        if player.full:
            card.damage = card.max_health
            return False
        self.move(card, "board", to=player)
        return True

    def bounce(self, card: Card, adjustment: int = 0, *, defer: bool = False) -> None:
        if len(card.player.hand) >= HAND_LIMIT:
            card.damage = card.max_health
            if not defer:
                self.deaths()
            return
        self.move(card, "hand")
        card.modifiers.clear()
        card.reset_status()
        card.damage = card.attacks = card.durability_lost = 0
        card.cost_adjust = adjustment
        card.entered_play = card.play_order = -1
        card.entered_hand = self.turn

    def silence(self, card: Card) -> None:
        previous = card.tag("RETURN_CONTROLLER_END_TURN") - 1
        before = self._health_bonuses()
        before.pop(card, None)
        old_max = card.max_health
        card.modifiers.clear()
        card.tags = {"SILENCED": 1}
        self._remove_lost_health(before)
        card.damage = max(0, card.damage - max(0, old_max - card.max_health))
        returning = previous >= 0 and card.player.id != previous and card.zone == "board"
        if returning and not self.take_control(card, self.players[previous]):
            self.deaths()

    def transform(self, card: Card, replacement: str) -> None:
        before = self._health_bonuses()
        card.definition = CARDS[replacement]
        card.modifiers.clear()
        card.tags.clear()
        card.damage = card.attacks = 0
        card.summoning_sick = False
        card.entered_play = self.turn
        self._remove_lost_health(before)

    def reveal(self, secret: Card) -> None:
        self.move(secret, "graveyard")
        for p in self.players:
            if p.weapon and p.weapon.id == ids.EAGLEHORN_BOW:
                p.weapon.buff(durability=1)

    def discard(self, card: Card) -> None:
        self.move(card, "graveyard")
        self.events.append(
            {"type": "CARD_DISCARDED", "player_id": card.player.id, "target_id": card.instance_id}
        )

    def give(self, player: Player, card_id: str) -> Card:
        card = self.create(card_id, player)
        card.entered_hand = self.turn
        self.move(card, "hand" if len(player.hand) < HAND_LIMIT else "graveyard")
        return card

    def choose_tracking(self, chosen: Card) -> None:
        source = self.tracking_source
        if source is None:
            raise ValueError("Tracking has no pending offer")
        chosen.entered_hand = self.turn
        self.move(chosen, "hand" if len(chosen.player.hand) < HAND_LIMIT else "graveyard")
        for card in self.tracking.copy():
            card.private_discard = True
            self.move(card, "graveyard", reset=False)
        self.move(source, "graveyard")
        self.tracking_source = None

    def draw(self, player: Player, *, check_deaths: bool = False) -> Card | None:
        """Draw within a resolving effect, or check immediately after standalone fatigue."""
        if player.deck:
            card = player.deck[0]
            if len(player.hand) >= HAND_LIMIT:
                self.move(card, "removed")
            else:
                self.move(card, "hand")
                card.entered_hand = self.turn
            return card

        health, armor = player.hero.health, player.armor
        player.fatigue += 1
        self.damage(None, player.hero, player.fatigue)
        self.events.append(
            {
                "type": "FATIGUE",
                "player_id": player.id,
                "amount": player.fatigue,
                "health_loss": health - player.hero.health,
                "armor_loss": armor - player.armor,
            }
        )
        if check_deaths:
            self.deaths()
        return None

    def draw_many(self, player: Player, count: int) -> None:
        for _ in range(count):
            if self.over:
                break
            self.draw(player)

    def grant_charge(self, card: Card) -> None:
        if card.attack <= 3:
            for other in card.player.board:
                if other is not card and other.active(ids.WARSONG_COMMANDER):
                    card.buff(keyword="CHARGE", source=other.instance_id + ":warsong")

    def summon(
        self,
        player: Player,
        card: str | Card,
        position: int = -1,
        *,
        pending: tuple[Card, ...] = (),
        buzzard_queue: set[Card] | None = None,
    ) -> Card:
        """Place an existing card or a fresh token. Played minions have a separate battlecry phase."""
        if player.full:
            raise ValueError("Board is full")
        if isinstance(card, str):
            card = self.create(card, player)
        card.entered_play = self.turn
        self.move(card, "board", position, to=player)
        self.grant_charge(card)
        self.after_summon(card, player, pending, buzzard_queue=buzzard_queue)
        return card

    def summon_right(self, source: Card, card_id: str) -> None:
        if source.zone == "board" and not source.player.full:
            self.summon(source.player, card_id, source.position + 1)

    def summon_copy(self, player: Player, original: Card, position: int = -1) -> Card:
        copy = self.create(original.id, player)
        copy.tags = original.tags.copy()
        copy.damage = original.damage
        copy.cost_adjust = original.cost_adjust
        copy.modifiers = original.modifiers.copy()
        return self.summon(player, copy, position)

    def after_summon(
        self,
        card: Card,
        player: Player,
        pending: tuple[Card, ...] = (),
        *,
        buzzard_queue: set[Card] | None = None,
    ) -> None:
        sword = player.weapon
        if sword and sword.id == ids.SWORD_OF_JUSTICE:
            card.buff(1, 1)
            sword.durability_lost += 1
            if not sword.durability:
                self.move(sword, "graveyard")
        if card.tribe == "MURLOC":
            for trigger in self.minions:
                if trigger is not card and trigger.active(ids.MURLOC_TIDECALLER):
                    trigger.buff(1)
        for trigger in player.board.copy():
            if trigger is card or not trigger.active(ids.KNIFE_JUGGLER):
                continue
            targets = [c for c in player.enemy.characters if c.health and c not in pending]
            if targets:
                self.damage(trigger, self.rng.choice(targets), 1)
        if buzzard_queue is None:
            self.trigger_buzzards(card)
        else:
            buzzard_queue.add(card)

    def trigger_buzzards(self, card: Card, *, include_dying: bool = False) -> None:
        if card.tribe != "BEAST":
            return
        for trigger in card.player.board:
            if (
                trigger is not card
                and trigger.active(ids.STARVING_BUZZARD)
                and (include_dying or trigger.health)
            ):
                self.draw(card.player)

    def damage_group(self, source: Card, hits: list[tuple[Card, int]]) -> None:
        """A simultaneous wave awards Armorsmith armor only after the last hit.

        In particular, armor from the primary victim of Swipe cannot absorb
        the damage dealt to the hero by that same spell.
        """
        smiths = {p: p.count(ids.ARMORSMITH) for p in self.players}
        earned = {p: 0 for p in self.players}
        for target, amount in hits:
            if self.damage(source, target, amount, defer_armor=True) and target.type == "MINION":
                earned[target.player] += smiths[target.player]
        for player, amount in earned.items():
            player.armor += amount

    def damage(
        self, source: Card | None, target: Card, amount: int, *, defer_armor: bool = False
    ) -> int:
        """Resolve a hit and its immediate triggers. The caller owns the death phase."""
        if amount <= 0 or target.tag("IMMUNE"):
            return 0
        if target.tags.pop("DIVINE_SHIELD", 0):
            return 0
        p = target.player
        if target.type == "MINION" and p.commanding_shout:
            amount = min(amount, target.health - 1)
            if amount <= 0:
                return 0
        opposing_hero = target is p.hero and p is not self.active
        if opposing_hero and amount >= target.health + p.armor:
            block = p.secret(ids.ICE_BLOCK)
            if block:
                block.tags["PENDING_ICE_BLOCK"] = 1
                target.buff(keyword="IMMUNE", temporary=True)
                return 0
        if source and source.zone == "board":
            source.tags.pop("STEALTH", None)
        was_alive = target.health > 0
        hit = amount
        if target is p.hero:
            absorbed = min(p.armor, amount)
            p.armor -= absorbed
            amount -= absorbed
        target.damage += amount
        if opposing_hero:
            eye = p.secret(ids.EYE_FOR_AN_EYE)
            if eye:
                self.reveal(eye)
                self.damage(eye, p.enemy.hero, p.spell_damage(hit))
        if target is not p.hero:
            self._minion_hit(target, amount)
        if source and source.has("POISONOUS") and target.type == "MINION" and amount > 0:
            target.damage = target.max_health
        if source and source.zone == "board" and source.active(ids.WATER_ELEMENTAL):
            target.tags["FROZEN"] = 1
        if target is not p.hero and not defer_armor:
            p.armor += p.count(ids.ARMORSMITH)
        if was_alive and target.active(ids.ACOLYTE_OF_PAIN):
            self.draw(p)
        return hit

    def _minion_hit(self, target: Card, amount: int) -> None:
        for trigger in self.minions:
            if not trigger.active(ids.FROTHING_BERSERKER):
                continue
            # In combat a mortally wounded Berserker can still see the paired hit.
            attacker = self.attacker
            if trigger.health or (
                attacker
                and attacker.id != trigger.id
                and (trigger is not target or attacker.type == "HERO")
            ):
                trigger.buff(1, source=trigger.instance_id + ":frothing_damage")
        self._enrage_on_hit(target, amount)
        if target.health and target.active(ids.GURUBASHI_BERSERKER):
            target.buff(3)

    @staticmethod
    def _enrage_on_hit(target: Card, amount: int) -> None:
        # A lethal hit grants Enrage before the queue reaches the death phase.
        target.enrage()

    def restore(self, source: Card, target: Card, amount: int) -> int:
        if source.type in ("SPELL", "HERO_POWER"):
            amount = source.player.velen(amount)
        if source.player.count(ids.AUCHENAI_SOULPRIEST):
            return self.damage(source, target, amount)
        if self.over and target.zone == "hero" and not target.health:
            return 0
        healed = min(amount, target.damage)
        target.damage -= healed
        if not target.damage:
            target.remove_enrage()
        if healed:
            if target.type == "MINION":
                for trigger in self.minions:
                    if trigger.active(ids.NORTHSHIRE_CLERIC):
                        self.draw(trigger.player)
            for trigger in self.minions:
                if trigger.active(ids.LIGHTWARDEN):
                    trigger.buff(2)
        return healed

    def deaths(self) -> None:
        resolve_deaths(self)
