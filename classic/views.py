"""Detached data for a trusted match owner or a single player's perspective."""

from typing import Any

from .model import DEATHRATTLES, Card, Player
from .state import State

KEYWORDS = (
    "TAUNT",
    "DIVINE_SHIELD",
    "STEALTH",
    "CHARGE",
    "WINDFURY",
    "POISONOUS",
    "CANT_ATTACK",
    "ELUSIVE",
    "IMMUNE",
    "SECRET",
)
ZONES = {
    "hero": "PLAY",
    "hero_power": "PLAY",
    "weapon": "PLAY",
    "board": "PLAY",
    "secrets": "SECRET",
    "tracking": "REMOVED",
}


def _exhausted(state: State, p: Player, card: Card) -> bool:
    if card is p.hero_power:
        return p.hero_power_used
    if card is p.weapon or card is p.hero:
        if p is state.active:
            return p.hero.attacks >= p.hero.attack_limit or bool(p.hero.tag("FROZEN"))
        if card is p.weapon:
            return True
    if card.zone == "board":
        return p is not state.active or not card.can_attack(state.turn)
    return card.attacks > 0


def _card(
    state: State, player: Player, c: Card, position: int | None = None, *, single: bool = False
) -> dict[str, Any]:
    zone = c.zone or "removed"
    attack = c.visible_attack
    if c.type == "HERO":
        if c.zone != "hero":
            attack = c.definition.attack
        if player is not state.active and player.weapon and player.weapon.durability:
            attack = max(0, attack - player.weapon.attack)
    weapon = c.type == "WEAPON"
    health = c.durability + c.durability_lost if weapon else c.visible_health
    damage = c.durability_lost if weapon else c.damage
    result: dict[str, Any] = {
        "entity_id": c.entity_id,
        "instance_id": c.instance_id,
        "card_id": c.id,
        "name": c.definition.name,
        "card_type": c.type,
        "zone": "PLAY" if single else ZONES.get(zone, zone.upper()),
        "zone_position": position,
        "controller": player.id + 1,
        "attack": attack,
        "health": health,
        "damage": damage,
        "current_health": max(0, health - damage),
        "effective_cost": c.cost,
        "owner_id": c.owner_id,
        "controller_id": c.player.id,
        "entered_play_on_turn": c.entered_play,
        "play_order": c.play_order,
        "armor": player.armor if c.zone == "hero" else None,
        "exhausted": int(_exhausted(state, player, c)),
        "num_attacks_this_turn": c.attacks,
        "frozen": int(bool(c.tag("FROZEN"))),
        "divine_shield": c.tag("DIVINE_SHIELD"),
        "stealth": c.tag("STEALTH"),
        "taunt": int(c.has("TAUNT")),
        "silenced": int(c.silenced),
        "keywords": [k for k in KEYWORDS if c.has(k)],
    }
    if c.zone == "board":
        grants = [(m.source, m.temporary) for m in c.modifiers if m.keyword == "CHARGE"]
        if grants:
            result["charge_grants"] = grants
        deaths = [(m.keyword, m.order) for m in c.modifiers if m.keyword in DEATHRATTLES]
        if deaths:
            result["deathrattle_grants"] = deaths
        wisdom = [(m.caster, m.order) for m in c.modifiers if m.keyword == "WISDOM"]
        if wisdom != sorted(wisdom):
            result["wisdom_grants"] = wisdom
    if c.zone == "hand" and c.entered_hand >= 0:
        result["num_turns_in_hand"] = max(0, state.turn - c.entered_hand)
    return result


def _player(state: State, p: Player, viewer: int | None) -> dict[str, Any]:
    outcome = None
    if state.over:
        outcome = "TIED" if state.winner is None else ("WON" if state.winner == p.id else "LOST")
    result: dict[str, Any] = {
        "controller": p.id + 1,
        "name": None,
        "playstate": outcome,
        "resources": p.max_mana,
        "resources_used": max(0, p.max_mana + p.temp_mana - p.mana),
        "temp_resources": p.temp_mana,
        "armor": p.armor,
        "mana": p.mana,
        "max_mana": p.max_mana,
        "overload_locked": p.overload_locked,
        "overload_owed": p.overload_owed,
        "hero_power_used": p.hero_power_used,
        "deck_count": len(p.deck),
        "hand_count": len(p.hand),
        "secret_count": len(p.secrets),
    }
    for name in ("hero", "hero_power", "weapon"):
        card = getattr(p, name)
        result[name] = _card(state, p, card, 0, single=True) if card else None
    for name in ("board", "hand", "secrets", "graveyard", "removed", "deck"):
        if viewer is not None and (
            name in ("deck", "removed") or (viewer != p.id and name in ("hand", "secrets"))
        ):
            continue
        cards = getattr(p, name)
        positional = name in ("board", "hand", "deck")
        result[name] = [
            _card(state, p, card, i if positional else None)
            for i, card in enumerate(cards, 1)
            if viewer is None or viewer == p.id or not card.private_discard
        ]
    return result


def snapshot(state: State, viewer: int | None = None) -> dict[str, Any]:
    """The full projection deliberately includes hidden cards. Never send it to a player."""
    tracking_player = state.active.id if state.tracking else -1
    show_offer = viewer is None or viewer == tracking_player
    result: dict[str, Any] = {
        "turn": state.turn,
        "step": "MAIN_ACTION" if state.phase == "MAIN" else state.phase,
        "state": "COMPLETE" if state.over else "RUNNING",
        "active_controller": state.active.id + 1,
        "players": {str(p.id + 1): _player(state, p, viewer) for p in state.players},
        "mulligan_submitted": tuple(p.mulligan_submitted for p in state.players),
        "cards_played_this_turn": [p.cards_played for p in state.players],
        "tracking_player_id": tracking_player,
        "tracking_choices": [c.entity_id for c in state.tracking] if show_offer else [],
    }
    if state.tracking and show_offer:
        result["tracking_cards"] = [_card(state, state.active, c) for c in state.tracking]
    return result
