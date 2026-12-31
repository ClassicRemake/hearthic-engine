"""Physical cards, enchantments and player zones.

A card has one identity for its lifetime. Printed data is shared. Enchantments
belong to an instance and continuous effects are read from the current boards.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from . import ids
from .catalogue import Definition

Zone = Literal[
    "board",
    "deck",
    "hand",
    "graveyard",
    "secrets",
    "removed",
    "hero",
    "hero_power",
    "weapon",
    "tracking",
]

BOARD_LIMIT = 7
HAND_LIMIT = 10
SECRET_LIMIT = 5
MAX_STAT = (1 << 31) - 1
DEATHRATTLES = ("ANCESTRAL_SPIRIT", "SOUL_OF_FOREST")


def _stat(value: int) -> int:
    """Classic projects overflowing stats as zero after applying all bonuses."""
    return value if 0 < value <= MAX_STAT else 0


ENRAGE = {
    ids.AMANI_BERSERKER: 3,
    ids.TAUREN_WARRIOR: 3,
    ids.GROMMASH_HELLSCREAM: 6,
    ids.RAGING_WORGEN: 1,
    ids.ANGRY_CHICKEN: 5,
}


@dataclass(frozen=True, slots=True)
class Modifier:
    attack: int = 0
    health: int = 0
    durability: int = 0
    set_attack: int | None = None
    set_health: int | None = None
    keyword: str = ""
    source: str = ""
    temporary: bool = False
    enrage: bool = False
    order: int = -1
    caster: int = -1


@dataclass(eq=False, slots=True)
class Player:
    id: int
    enemy: Player = field(init=False, repr=False)
    hero: Card = field(init=False)
    hero_power: Card = field(init=False)
    weapon: Card | None = None
    hand: list[Card] = field(default_factory=list)
    deck: list[Card] = field(default_factory=list)
    board: list[Card] = field(default_factory=list)
    secrets: list[Card] = field(default_factory=list)
    graveyard: list[Card] = field(default_factory=list)
    removed: list[Card] = field(default_factory=list)

    mana: int = 0
    max_mana: int = 0
    temp_mana: int = 0
    armor: int = 0
    overload_locked: int = 0
    overload_owed: int = 0
    fatigue: int = 0
    mulligan_submitted: bool = False
    hero_power_used: bool = False
    cards_played: int = 0
    minions_played: int = 0
    next_spell_discount: int = 0
    free_secret: bool = False
    free_spells: bool = False
    free_spells_next_turn: bool = False
    commanding_shout: bool = False

    @property
    def full(self) -> bool:
        return len(self.board) >= BOARD_LIMIT

    @property
    def characters(self) -> list[Card]:
        return [self.hero, *self.board]

    def count(self, card_id: str) -> int:
        return sum(c.active(card_id) for c in self.board)

    def secret(self, card_id: str) -> Card | None:
        return next((c for c in self.secrets if c.id == card_id), None)

    def velen(self, amount: int) -> int:
        return _stat(amount << self.count(ids.PROPHET_VELEN))

    def spell_damage(self, amount: int) -> int:
        bonus = sum(
            c.tag("SPELL_DAMAGE") + (0 if c.silenced else c.definition.spell_damage)
            for c in self.board
        )
        return self.velen(amount + max(0, bonus))

    def gain_temporary_mana(self, amount: int) -> None:
        self.temp_mana += min(amount, max(0, 10 - self.max_mana - self.temp_mana))
        self.mana = min(self.max_mana + self.temp_mana, self.mana + amount)


@dataclass(eq=False, slots=True)
class Card:
    entity_id: int
    instance_id: str
    definition: Definition
    player: Player = field(repr=False)
    owner_id: int
    zone: Zone | None = None
    entered_hand: int = -1
    entered_play: int = -1
    play_order: int = -1
    form_revision: int = 0
    destroyed: bool = False
    death_record: bool = False
    attacks: int = 0
    damage: int = 0
    durability_lost: int = 0
    cost_adjust: int = 0
    tags: dict[str, int] = field(default_factory=dict)
    modifiers: list[Modifier] = field(default_factory=list)
    private_discard: bool = False

    def __post_init__(self) -> None:
        self.reset_status()

    def reset_status(self) -> None:
        self.tags = {k: 1 for k in ("DIVINE_SHIELD", "STEALTH") if k in self.definition.keywords}

    def reset_to_printed(self, adjustment: int = 0) -> None:
        self.reset_status()
        self.modifiers.clear()
        self.destroyed = self.death_record = False
        self.damage = self.durability_lost = 0
        self.cost_adjust = adjustment

    @property
    def id(self) -> str:
        return self.definition.card_id

    @property
    def type(self) -> str:
        return self.definition.type

    @property
    def tribe(self) -> str:
        return self.definition.tribe

    @property
    def silenced(self) -> bool:
        return bool(self.tags.get("SILENCED"))

    def active(self, card_id: str) -> bool:
        return self.id == card_id and not self.silenced

    def tag(self, key: str) -> int:
        if key == "IMMUNE":
            return self.tags.get(key, 0) + sum(m.keyword == key for m in self.modifiers)
        return self.tags.get(key, 0)

    def has(self, keyword: str) -> bool:
        if keyword in ("DIVINE_SHIELD", "STEALTH", "IMMUNE"):
            return self.tag(keyword) > 0
        if not self.silenced and keyword in self.definition.keywords:
            return True
        if keyword == "CHARGE" and self.zone == "board":
            if self.active(ids.SOUTHSEA_DECKHAND) and self.player.weapon:
                return True
            if self.tribe == "BEAST" and self.player.count(ids.TUNDRA_RHINO):
                return True
        return any(m.keyword == keyword for m in self.modifiers)

    @property
    def position(self) -> int:
        return self.player.board.index(self) if self.zone == "board" else -1

    def adjacent(self) -> list[Card]:
        if self.zone != "board":
            return []
        board = self.player.board
        i = self.position
        return board[max(0, i - 1) : i] + board[i + 1 : i + 2]

    def buff(
        self,
        attack: int = 0,
        health: int = 0,
        *,
        keyword: str = "",
        source: str = "",
        durability: int = 0,
        temporary: bool = False,
        set_attack: int | None = None,
    ) -> None:
        self.modifiers.append(
            Modifier(
                attack,
                health,
                durability=durability,
                keyword=keyword,
                source=source,
                temporary=temporary,
                set_attack=set_attack,
            )
        )

    def remove_enrage(self) -> None:
        self.modifiers = [m for m in self.modifiers if not m.enrage]

    def enrage(self) -> None:
        if self.silenced or self.id not in ENRAGE or any(m.enrage for m in self.modifiers):
            return
        keyword = "WINDFURY" if self.id == ids.RAGING_WORGEN else ""
        self.modifiers.append(Modifier(ENRAGE[self.id], keyword=keyword, enrage=True))

    def set_health(self, health: int, attack: int | None = None) -> None:
        self.remove_enrage()
        self.modifiers.append(Modifier(set_health=health, set_attack=attack))
        self.damage = 0

    def destroy(self, *, direct: bool = True) -> None:
        """Mark for removal. A heal or a Health bonus cannot cancel destruction."""
        if self.zone == "board":
            self.destroyed = True
            if direct:
                self.tags["PRESERVE_ENRAGE_ON_DEATH"] = 1
        elif self.zone == "hero":
            self.damage = self.max_health

    @property
    def living(self) -> bool:
        return not self.destroyed and self.health > 0

    def lose_health_bonus(self, amount: int) -> None:
        # Removing bonus Health caps current Health. It cannot rescue a lethal hit.
        if amount > 0 and 0 < self.damage < self.max_health + amount:
            self.damage = max(0, self.damage - amount)
            if not self.damage:
                self.remove_enrage()

    @property
    def health_aura(self) -> int:
        if self.zone != "board":
            return 0
        bonus = 0
        for other in self.player.board:
            if other is not self:
                bonus += other.active(ids.STORMWIND_CHAMPION)
                if self.tribe == "PIRATE":
                    bonus += other.active(ids.SOUTHSEA_CAPTAIN)
        if self.tribe == "MURLOC":
            bonus += self.player.count(ids.MURLOC_WARLEADER) + self.player.enemy.count(
                ids.MURLOC_WARLEADER
            )
            bonus -= self.active(ids.MURLOC_WARLEADER)
        return bonus

    @property
    def attack_aura(self) -> int:
        if self.zone == "weapon":
            return 2 * sum(c.active(ids.SPITEFUL_SMITH) and c.damage > 0 for c in self.player.board)
        if self.zone != "board":
            return 0
        bonus = 0
        for other in self.player.board:
            if other is self or other.silenced:
                continue
            bonus += other.id in (ids.LEOKK, ids.RAID_LEADER, ids.STORMWIND_CHAMPION)
            bonus += self.tribe == "PIRATE" and other.id == ids.SOUTHSEA_CAPTAIN
            bonus += self.tribe == "BEAST" and other.id == ids.TIMBER_WOLF
        if self.tribe == "MURLOC":
            for other in self.player.board + self.player.enemy.board:
                if other is self:
                    continue
                bonus += other.active(ids.GRIMSCALE_ORACLE) + 2 * other.active(ids.MURLOC_WARLEADER)
                bonus += self.active(ids.OLD_MURK_EYE) and other.tribe == "MURLOC"
        for other in self.adjacent():
            bonus += other.active(ids.DIRE_WOLF_ALPHA) + 2 * other.active(ids.FLAMETONGUE_TOTEM)
        return bonus

    @property
    def attack(self) -> int:
        return self.definition.attack if self.death_record else self.visible_attack

    @property
    def visible_attack(self) -> int:
        if self.active(ids.LIGHTSPAWN):
            return max(0, self.visible_health - self.damage)
        base = self.definition.attack
        # Enrage and auras are applied after effects that set Attack.
        for m in self.modifiers:
            if m.enrage:
                continue
            if m.set_attack is not None:
                base = m.set_attack
            base += m.attack
        base += sum(m.attack for m in self.modifiers if m.enrage)
        if self.type == "HERO" and self.player.weapon and self.player.weapon.durability:
            base += self.player.weapon.attack
        return _stat(base + self.attack_aura)

    @property
    def max_health(self) -> int:
        return self.definition.health if self.death_record else self.visible_health

    @property
    def visible_health(self) -> int:
        base = self.definition.health
        for m in self.modifiers:
            if m.set_health is not None:
                base = m.set_health
            base += m.health
        return _stat(base + self.health_aura)

    @property
    def health(self) -> int:
        return 0 if self.death_record else max(0, self.max_health - self.damage)

    @property
    def durability(self) -> int:
        bonus = sum(m.durability for m in self.modifiers)
        return max(0, _stat(self.definition.durability + bonus) - self.durability_lost)

    @property
    def attack_limit(self) -> int:
        weapon = self.player.weapon
        if self.zone == "hero" and weapon and weapon.durability and weapon.has("WINDFURY"):
            return 2
        return 2 if self.has("WINDFURY") else 1

    def can_attack(self, turn: int) -> bool:
        if self.zone == "board" and self.entered_play >= turn and not self.has("CHARGE"):
            return False
        return (
            self.attacks < self.attack_limit
            and not self.tag("FROZEN")
            and not self.has("CANT_ATTACK")
            and self.attack > 0
        )

    @property
    def cost(self) -> int:
        p = self.player
        cost = self.definition.cost + self.cost_adjust
        if self.id == ids.DREAD_CORSAIR and p.weapon:
            cost -= p.weapon.attack
        elif self.id == ids.MOLTEN_GIANT:
            cost -= max(0, p.hero.definition.health - p.hero.health)
        elif self.id == ids.MOUNTAIN_GIANT:
            cost -= max(0, len(p.hand) - int(self.zone == "hand"))
        elif self.id == ids.SEA_GIANT:
            cost -= len(p.board) + len(p.enemy.board)
        if self.type == "MINION":
            if not p.minions_played:
                cost -= p.count(ids.PINT_SIZED_SUMMONER)
            if cost > 1:
                cost = max(1, cost - 2 * p.count(ids.SUMMONING_PORTAL))
            cost += 3 * p.count(ids.VENTURE_CO_MERCENARY)
            cost += p.count(ids.MANA_WRAITH) + p.enemy.count(ids.MANA_WRAITH)
        elif self.type == "SPELL":
            if p.free_spells or (p.free_secret and "SECRET" in self.definition.keywords):
                return 0
            cost -= p.count(ids.SORCERERS_APPRENTICE) + p.next_spell_discount
        return max(0, cost)
