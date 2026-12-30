"""Optional per-action match log. Rules never depend on these summaries."""

from typing import Any

Record = dict[str, Any]

ACTION_NAMES = {
    "play_card": "CARD_PLAYED",
    "attack": "ATTACK_DECLARED",
    "hero_power": "HERO_POWER_USED",
    "end_turn": "TURN_END",
    "start_game": "GAME_STARTED",
}


def _entities(snapshot: Record) -> dict[str, tuple[str, Record]]:
    """Keep the original traversal order when reporting simultaneous changes."""
    result = {}
    for player in snapshot["players"].values():
        for zone in ("hand", "deck", "board", "secrets", "graveyard", "removed"):
            for card in player[zone]:
                result[card["instance_id"]] = (zone, card)
        for zone in ("hero", "hero_power", "weapon"):
            card = player[zone]
            if card:
                result[card["instance_id"]] = (zone, card)
    return result


def _death(card: Record, health: int) -> Record:
    snapshot = {
        "card_id": card["card_id"],
        "attack": card["attack"],
        "current_health": health,
        "max_health": card["health"],
        "keywords": card["keywords"],
        "abilities": list(card["keywords"]),
        "silenced": bool(card["silenced"]),
    }
    return {"type": "MINION_DIED", "source_id": card["instance_id"], "meta": {"snapshot": snapshot}}


def describe(action: Record, before: Record, after: Record, core: list[Record]) -> list[Record]:
    old, new = _entities(before), _entities(after)
    instances = {card["entity_id"]: key for key, (_, card) in old.items()}
    for card in before.get("tracking_cards", ()):
        instances[card["entity_id"]] = card["instance_id"]
    result: list[Record] = [
        {
            "type": ACTION_NAMES.get(action["type"], action["type"].upper()),
            "player_id": action["player_id"],
            "source_id": instances.get(action.get("source")),
            "target_id": instances.get(action.get("target")),
            "meta": {"native_action": action},
        }
    ]
    for event in core:
        if event["type"] == "CARD_DISCARDED":
            instance = event["target_id"]
            drawn = instance in old and old[instance][0] == "deck"
            event = dict(event, drawn_this_action=drawn)
        result.append(event)

    # Only an actual overdraw moves a card from the deck to the removed zone.
    # Generated cards and the face-down Tracking offer never count as burns.
    for key, player in after["players"].items():
        for card in player["removed"]:
            previous = old.get(card["instance_id"])
            if previous and previous[0] == "deck":
                result.append(
                    {
                        "type": "CARD_BURNED",
                        "player_id": int(key) - 1,
                        "meta": {"card_id": card["card_id"]},
                    }
                )

    for instance, (old_zone, previous_card) in old.items():
        if instance not in new:
            continue
        new_zone, current = new[instance]
        delta = current["current_health"] - previous_card["current_health"]
        if delta and previous_card["card_type"] != "WEAPON":
            kind = "HEAL" if delta > 0 else "DAMAGE"
            result.append({"type": kind, "target_id": instance, "amount": abs(delta)})
        if previous_card["divine_shield"] and not current["divine_shield"]:
            result.append({"type": "DIVINE_SHIELD_LOST", "target_id": instance})
        if old_zone == "board" and new_zone == "graveyard":
            result.append(_death(previous_card, current["current_health"]))
    return result
