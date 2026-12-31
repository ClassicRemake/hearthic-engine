"""Load printed card data from disk. Importing the engine never downloads data."""

import json
import os
from dataclasses import dataclass
from importlib.resources import files
from types import MappingProxyType
from typing import Any


@dataclass(frozen=True, slots=True)
class Definition:
    card_id: str
    name: str
    type: str
    card_class: str = "NEUTRAL"
    tribe: str = "NONE"
    cost: int = 0
    attack: int = 0
    health: int = 0
    durability: int = 0
    spell_damage: int = 0
    overload: int = 0
    keywords: frozenset[str] = frozenset()
    collectible: bool = False
    limit: int = 2


def _read() -> tuple[dict[str, Any], dict[str, str]]:
    # An explicit data directory takes precedence over a local card catalogue.
    package = files(__package__)
    cards = package.joinpath("cards.json")
    if not os.environ.get("HEARTHIC_DATA_DIR") and cards.is_file():
        return (
            json.loads(cards.read_text(encoding="utf-8")),
            json.loads(package.joinpath("aliases.json").read_text(encoding="utf-8")),
        )

    from hearthic_data import catalogue_path

    path = catalogue_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data["cards"], data["aliases"]
    except (FileNotFoundError, json.JSONDecodeError, KeyError, TypeError):
        raise RuntimeError(
            f"Missing or invalid catalogue at {path}. Run 'python -m hearthic_data' first."
        ) from None


def _load() -> tuple[dict[str, Definition], dict[str, str]]:
    definitions, aliases = _read()
    cards = {}
    for key, fields in definitions.items():
        fields["keywords"] = frozenset(fields.get("keywords", ()))
        if fields["type"] == "WEAPON":
            fields.setdefault("durability", fields.get("health", 0))
        cards[key] = Definition(key, **fields)
    return cards, aliases


_cards, _ALIASES = _load()
# The first two Power Chords have no VAN_ row in the Classic data.
_ALIASES.update({"VAN_PRO_001a": "PRO_001a", "VAN_PRO_001b": "PRO_001b"})
CARDS = MappingProxyType(_cards)
del _cards
POWERS = {
    d.card_class: d.card_id
    for d in CARDS.values()
    if d.card_id.startswith("HP_" + d.card_class + "_")
}
BANNED: frozenset[str] = frozenset()


def lookup(card_id: str) -> Definition:
    """Resolve a printed ID, including old deck-list IDs, to Classic stats."""
    if not isinstance(card_id, str):
        raise TypeError("Expected a card ID string")
    key = "VAN_" + card_id.removeprefix("CORE_")
    if key not in CARDS:
        key = _ALIASES.get(card_id, card_id)
    try:
        return CARDS[key]
    except KeyError:
        raise ValueError(f"Unknown card {card_id!r}") from None


def power_id(power: Definition) -> str:
    """Portrait-specific powers retain their names and IDs in the state."""
    canonical = POWERS.get(power.card_class)
    if canonical and CARDS[canonical].name == power.name:
        return canonical
    if power.name == "INFERNO!":
        return "HERO_JARAXXUS_HP"
    for key in ("HP_SHADOWFORM_2", "HP_SHADOWFORM_3"):
        if power.name == CARDS[key].name:
            return key
    return power.card_id
