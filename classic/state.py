"""Shared rules for zone changes, summons, damage, healing and draws."""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import replace
from typing import Any, Protocol

from . import ids
from .catalogue import CARDS, lookup
from .deaths import resolve_deaths
from .listeners import Listener, age
from .model import HAND_LIMIT, MAX_STAT, Card, Modifier, Player, Zone
from .randomness import RandomStream
from .triggers import PlayTriggers


class Observer(Protocol):
    """Optional synchronous observer on a private replay, never part of game state."""

    def sync(self) -> None: ...

    def block(
        self, kind: str, source: Card | None, target: Card | None = None
    ) -> AbstractContextManager[None]: ...

    def amount(self, target: Card, value: int, *, healing: bool = False) -> None: ...


class State:
    observer: Observer | None = None

    def block(
        self, kind: str, source: Card | None = None, target: Card | None = None
    ) -> AbstractContextManager[None]:
        if self.observer is None:
            return nullcontext()
        return self.observer.block(kind, source, target)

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
        elif card.zone == "graveyard" and card.death_record:
            self.players[card.owner_id].graveyard.remove(card)
        elif card.zone:
            getattr(old, card.zone).remove(card)

        if card.zone == "graveyard" and zone != "graveyard" and card.type == "MINION":
            card.reset_to_printed()
        if card.zone == "board" and zone != "board":
            card.destroyed = False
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
            # Only an active player gaining a Charge minion gets a fresh attack
            # budget here. An off-turn return preserves attacks already spent.
            card.entered_play = self.turn
            if player is self.active and card.has("CHARGE"):
                card.attacks = 0
        if self.observer is not None:
            self.observer.sync()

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
            card.destroy(direct=False)
            return False
        self.move(card, "board", to=player)
        return True

    def bounce(self, card: Card, adjustment: int = 0, *, defer: bool = False) -> None:
        if card.type == "MINION" and card.zone != "board":
            return
        if len(card.player.hand) >= HAND_LIMIT:
            card.destroy(direct=False)
            if not defer:
                self.deaths()
            return
        self.move(card, "hand")
        card.reset_to_printed(adjustment)
        card.attacks = 0
        card.entered_play = card.play_order = -1
        card.entered_hand = self.turn

    @staticmethod
    def turn_buff_targets(source: Card) -> list[Card]:
        return [c for c in source.player.board if c is not source and c.living]

    def grant(self, card: Card, keyword: str, caster: Player | None = None) -> None:
        """Date grants just before the next permanent, keeping consecutive casts ordered."""
        seat = caster.id if caster else -1
        order = self.next_order
        if keyword == "SHADOW_MADNESS":
            card.modifiers = [m for m in card.modifiers if m.keyword != keyword]
            self.order()
        elif keyword == "DESTROY_START" and not any(
            m.keyword == keyword and m.caster == seat for m in card.modifiers
        ):
            self.order()
        card.modifiers.append(Modifier(keyword=keyword, caster=seat, order=order))

    def silence(self, card: Card) -> None:
        previous = next((m.caster for m in card.modifiers if m.keyword == "SHADOW_MADNESS"), -1)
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
        before.pop(card, None)
        card.definition = CARDS[replacement]
        card.form_revision += 1
        card.reset_to_printed()
        card.attacks = 0
        card.entered_play = self.turn
        self._remove_lost_health(before)

    def copy_form(self, card: Card, original: Card) -> None:
        if card is original:
            return
        before = self._health_bonuses() if card.zone == "board" else {}
        before.pop(card, None)
        card.definition = original.definition
        card.form_revision += 1
        card.tags = original.tags.copy()
        card.damage = original.damage
        card.destroyed = original.destroyed
        # A copy keeps grant dates, but never inherits queued invocations.
        card.modifiers = [replace(m) for m in original.modifiers]
        self._remove_lost_health(before)

    def reveal(self, secret: Card) -> None:
        with self.block("trigger", secret):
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
        with self.block("fatigue", player.hero):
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

    def summon(self, player: Player, card: str | Card, position: int = -1) -> Card | None:
        """Resolve both summon windows here. The enclosing effect checks for deaths."""
        if player.full:
            return None
        if isinstance(card, str):
            card = self.create(card, player)
        triggers = PlayTriggers(self, card, player, played=False)
        card.entered_play = self.turn
        self.move(card, "board", position, to=player)
        triggers.on_summon()
        triggers.after_summon()
        return card

    def summon_right(self, source: Card, card_id: str) -> None:
        if source.zone == "board":
            self.summon(source.player, card_id, source.position + 1)

    def summon_copy(self, player: Player, original: Card, position: int = -1) -> Card | None:
        if player.full:
            return None
        copy = self.create(original.id, player)
        copy.play_order = self.order()
        self.copy_form(copy, original)
        copy.cost_adjust = original.cost_adjust
        return self.summon(player, copy, position)

    def damage(self, source: Card | None, target: Card, amount: int) -> int:
        return self.damage_batch([(source, target, amount)])

    def damage_group(
        self, source: Card, hits: list[tuple[Card, int]], *, primary: Card | None = None
    ) -> int:
        return self.damage_batch(
            ((source, target, amount) for target, amount in hits), primary=primary
        )

    def damage_batch(
        self, hits: Iterable[tuple[Card | None, Card, int]], *, primary: Card | None = None
    ) -> int:
        """Apply every hit before any reaction, including both sides of combat.

        The primary victim (defender or Swipe target) reacts first, followed by
        other victims in play order. Each hit has its own ordered listeners.
        """
        changes = []
        total = 0
        for source, target, amount in hits:
            hit = self._apply_damage(source, target, amount)
            if self.observer is not None:
                self.observer.amount(target, hit)
            if hit:
                changes.append((source, target, hit))
                total += hit
        changes.sort(key=lambda hit: (hit[1] is not primary, age(hit[1])))
        reactions = [
            (listener, target, hit)
            for source, target, hit in changes
            for listener in self._damage_listeners(source, target)
        ]
        for listener, target, hit in reactions:
            if listener.active():
                with self.block("trigger", listener.card, target):
                    self._damage_reaction(listener.card, target, hit)
        return min(total, MAX_STAT)

    def _apply_damage(self, source: Card | None, target: Card, amount: int) -> int:
        if amount <= 0 or target.zone == "graveyard" or target.tag("IMMUNE"):
            return 0
        if target.tags.pop("DIVINE_SHIELD", 0):
            return 0
        p = target.player
        if target.type == "MINION" and p.commanding_shout:
            amount = min(amount, target.health - 1)
            if amount <= 0:
                return 0
        if target is p.hero and p is not self.active and amount >= target.health + p.armor:
            block = p.secret(ids.ICE_BLOCK)
            if block:
                target.buff(keyword="IMMUNE", temporary=True)
                self.reveal(block)
                return 0
        if source and source.zone == "board":
            source.tags.pop("STEALTH", None)
        hit = amount
        if target is p.hero:
            absorbed = min(p.armor, amount)
            p.armor -= absorbed
            amount -= absorbed
        target.damage = min(target.damage + amount, MAX_STAT)
        if target.type == "MINION":
            self._enrage_on_hit(target, amount)
        return hit

    @staticmethod
    def _enrage_on_hit(target: Card, amount: int) -> None:
        # A lethal hit grants Enrage before the queue reaches the death phase.
        target.enrage()

    def _damage_listeners(self, source: Card | None, target: Card) -> list[Listener]:
        affected = []
        if target.type == "MINION":
            for card in self.minions:
                if card.active(ids.FROTHING_BERSERKER) or (
                    card.player is target.player and card.active(ids.ARMORSMITH)
                ):
                    affected.append(card)
            if target.active(ids.GURUBASHI_BERSERKER) or target.active(ids.ACOLYTE_OF_PAIN):
                affected.append(target)
        elif target is target.player.hero and target.player is not self.active:
            eye = target.player.secret(ids.EYE_FOR_AN_EYE)
            if eye:
                affected.append(eye)
        if (
            source
            and source.zone == "board"
            and (
                source.active(ids.WATER_ELEMENTAL)
                or (target.type == "MINION" and source.has("POISONOUS"))
            )
        ):
            affected.append(source)
        return [Listener(card) for card in sorted(affected, key=age)]

    def _damage_reaction(self, card: Card, target: Card, amount: int) -> None:
        if card.id == ids.FROTHING_BERSERKER:
            card.buff(1, source=card.instance_id + ":frothing_damage")
        elif card.id == ids.GURUBASHI_BERSERKER:
            card.buff(3)
        elif card.id == ids.ARMORSMITH:
            card.player.armor += 1
        elif card.id == ids.ACOLYTE_OF_PAIN:
            self.draw(card.player)
        elif card.id == ids.WATER_ELEMENTAL:
            target.tags["FROZEN"] = 1
        elif card.id == ids.EYE_FOR_AN_EYE:
            self.reveal(card)
            self.damage(card, card.player.enemy.hero, card.player.spell_damage(amount))
        elif card.has("POISONOUS"):
            target.destroy(direct=False)

    def restore(self, source: Card, target: Card, amount: int) -> int:
        return self.restore_group(source, [target], amount)

    def restore_group(self, source: Card, targets: list[Card], amount: int) -> int:
        """Convert and scale the effect once. Draw only for actual Health restored."""
        p = source.player
        converted = p.count(ids.AUCHENAI_SOULPRIEST)
        if converted and source.type == "SPELL":
            amount = p.spell_damage(amount)
        elif source.type in ("SPELL", "HERO_POWER"):
            amount = p.velen(amount)
        if converted:
            return self.damage_group(source, [(c, amount) for c in targets])

        total = 0
        healed = []
        for target in targets:
            if target.zone == "graveyard" or (
                self.over and target.zone == "hero" and not target.health
            ):
                continue
            restored = min(amount, target.damage)
            if restored > 0:
                target.damage -= restored
                if not target.damage:
                    target.remove_enrage()
                healed.append(target)
                total += restored
                if self.observer is not None:
                    self.observer.amount(target, restored, healing=True)
        if healed:
            listeners = [
                Listener(c)
                for c in sorted(self.minions, key=age)
                if c.active(ids.NORTHSHIRE_CLERIC) or c.active(ids.LIGHTWARDEN)
            ]
            for target in sorted(healed, key=age):
                for listener in listeners:
                    if not listener.active():
                        continue
                    with self.block("trigger", listener.card, target):
                        if listener.card.id == ids.LIGHTWARDEN:
                            listener.card.buff(2)
                        elif target.type == "MINION":
                            self.draw(listener.player)
        return min(total, MAX_STAT)

    def deaths(self) -> None:
        resolve_deaths(self)
