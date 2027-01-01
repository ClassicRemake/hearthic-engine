"""Prepare the local Hearthic catalogue from a pinned HearthstoneJSON build."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

SOURCE = "https://api.hearthstonejson.com/v1/233275/enUS/cards.json"
SHA256 = "e4dbac498cf0762edf1429c1e31c9f62d8895f6c3bf0b08d0951b67444fedf45"

# Older deck lists use these IDs for the base powers of HERO_01 through HERO_09.
LEGACY_POWERS = (
    "CS2_102",
    "CS2_049",
    "CS2_083b",
    "CS2_101",
    "DS1h_292",
    "CS2_017",
    "CS2_056",
    "CS2_034",
    "CS1h_001",
)
COINS = [
    "AV_COIN1",
    "AV_COIN2",
    "BAR_COIN1",
    "BAR_COIN2",
    "BAR_COIN3",
    "BT_COIN",
    "DMF_COIN1",
    "DMF_COIN2",
    "DRG_COIN",
    "REV_COIN1",
    "REV_COIN2",
    "RLK_COIN2",
    "SW_COIN1",
    "SW_COIN2",
    "TSC_COIN1",
    "TSC_COIN2",
]
# Some printed tokens only exist under their original IDs in this build.
TOKENS = [
    "CS2_013t",
    "CS2_082_H1",
    "EX1_014t",
    "EX1_025t",
    "EX1_116t",
    "EX1_131t",
    "EX1_158t",
    "EX1_160t",
    "EX1_317t",
    "EX1_323w",
    "EX1_383t",
    "EX1_398t",
    "EX1_409t",
    "EX1_534t",
    "EX1_538t",
    "EX1_573t",
    "EX1_614t",
    "NEW1_040t",
]
SUPPORT = [
    "GAME_005",
    "hexfrog",
    "ds1_whelptoken",
    "Mekka1",
    "Mekka2",
    "Mekka3",
    "Mekka4",
    "Mekka4t",
    "PRO_001a",
    "PRO_001at",
    "PRO_001b",
    "EX1_323h",
    "EX1_tk33",
    "EX1_625t",
    "EX1_625t2",
    "CS2_082",
    "CS2_082_H1",
    "EX1_323w",
    "EX1_383t",
    "EX1_398t",
    "EX1_409t",
]

# Historical rules differ from a few of the exported fields.
CORRECTIONS: dict[str, dict[str, Any]] = {
    "PRO_001at": {"cost": 1},
    "VAN_DREAM_01": {"cost": 3},
    "VAN_EX1_finkle": {"cost": 2},
    "VAN_EX1_131": {"attack": 2},
    "VAN_EX1_170": {"keywords": ["POISONOUS"]},
    "VAN_EX1_522": {"keywords": ["STEALTH", "POISONOUS"]},
    "VAN_EX1_tk9": {"keywords": ["CHARGE"]},
    "VAN_EX1_563": {"spell_damage": 5},
}

Row = dict[str, Any]


def catalogue_path() -> Path:
    directory = os.environ.get("HEARTHIC_DATA_DIR")
    root = Path(directory).expanduser() if directory else Path.home() / ".cache" / "hearthic-engine"
    return root / "catalogue-233275-v1.json"


def _definition(key: str, row: Row) -> Row:
    card = {"name": row["name"], "type": row["type"]}
    if row["cardClass"] not in ("NEUTRAL", "DREAM") and key != "hexfrog":
        card["card_class"] = row["cardClass"]
    if (
        row.get("race") in ("BEAST", "DEMON", "DRAGON", "MURLOC", "PIRATE", "TOTEM")
        and key != "VAN_EX1_614t"
    ):
        card["tribe"] = row["race"]
    for field, name in (
        ("cost", "cost"),
        ("attack", "attack"),
        ("health", "health"),
        ("spellDamage", "spell_damage"),
        ("overload", "overload"),
        ("mechanics", "keywords"),
    ):
        if row.get(field):
            card[name] = row[field]
    if row["type"] == "WEAPON" and not key.endswith("CS2_082_H1"):
        card["durability"] = row["health"]
    if row.get("collectible") and row["type"] != "HERO":
        card["collectible"] = True
        if row.get("rarity") == "LEGENDARY":
            card["limit"] = 1
    card.update(CORRECTIONS.get(key, {}))
    return card


def _add_heroes(cards: dict[str, Row], raw: dict[str, Row]) -> None:
    powers: dict[str, Row] = {}
    for number, legacy in enumerate(LEGACY_POWERS, 1):
        hero_id = f"HERO_{number:02d}"
        hero = raw[hero_id]
        hero_class = hero["cardClass"]
        cards[f"HERO_{hero_class}"] = _definition(hero_id, hero)
        power_id = f"VAN_{hero_id}bp"
        power = _definition(power_id, raw[power_id])
        powers[hero_class] = power
        slug = power["name"].upper().replace(" ", "_").rstrip("!")
        cards[power_id] = cards[legacy] = cards[f"HP_{hero_class}_{slug}"] = power

    # Preserve portrait IDs with the original class's base power. The historical
    # catalogue only accepted a small subset of the Life Tap variants.
    for key, row in raw.items():
        if not key.startswith(("HERO_0", "CS1h_", "CS2_", "DS1h_")):
            continue
        if row["type"] == "HERO":
            cards[key] = {
                "name": row["name"],
                "type": "HERO",
                "card_class": row["cardClass"],
                "health": 30,
            }
        elif row["type"] == "HERO_POWER":
            hero_class = row["cardClass"]
            if hero_class == "WARLOCK" and key not in {
                "CS2_056_H1",
                "CS2_056_H2",
                "HERO_07bp",
                "HERO_07dbp",
                "HERO_07ebp",
            }:
                continue
            if row["name"] == powers[hero_class]["name"] or key == "HERO_04fbp3":
                cards[key] = powers[hero_class]


def build_catalogue(source: bytes) -> dict[str, Any]:
    """Convert only the pinned English build. Never silently change simulation inputs."""
    if hashlib.sha256(source).hexdigest() != SHA256:
        raise ValueError(f"Unexpected data. Expected the unmodified file from {SOURCE}")
    raw = {row["id"]: row for row in json.loads(source)}
    cards = {key: _definition(key, raw[key]) for key in SUPPORT}
    # Omit debug cards, puzzles, upgraded powers and the unused Skeleton prototype.
    for key, row in raw.items():
        if not key.startswith("VAN_") or row["type"] == "ENCHANTMENT":
            continue
        if (
            key.startswith(("VAN_GAME_", "VAN_DFX_", "VAN_HERO_"))
            or key == "VAN_skele11"
            or key.lower().endswith("_puzzle")
        ):
            continue
        cards[key] = _definition(key, row)
    for token in TOKENS:
        cards["VAN_" + token] = _definition("VAN_" + token, raw[token])
    for n in range(1, 5):
        cards[f"VAN_EX1_112t{n}"] = cards[f"Mekka{n}"]
    for key, original in {
        "VAN_EX1_130t": "VAN_EX1_130a",
        "JARAXXUS_INFERNAL": "VAN_EX1_tk34",
        "HERO_JARAXXUS": "EX1_323h",
        "HERO_JARAXXUS_HP": "EX1_tk33",
        "HP_SHADOWFORM_2": "EX1_625t",
        "HP_SHADOWFORM_3": "EX1_625t2",
    }.items():
        cards[key] = cards[original]
    _add_heroes(cards, raw)

    aliases = dict.fromkeys(COINS, "GAME_005")
    for key in raw:
        target = "VAN_" + key.removeprefix("CORE_")
        if key not in cards and target in cards:
            aliases[key] = target
    return {"cards": dict(sorted(cards.items())), "aliases": dict(sorted(aliases.items()))}


def main() -> None:
    from urllib.request import urlopen

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source", type=Path, help=f"Use a local copy of {SOURCE} instead of downloading"
    )
    args = parser.parse_args()
    path = catalogue_path()
    try:
        if args.source:
            source = args.source.read_bytes()
        else:
            print(f"Reading {SOURCE}")
            with urlopen(SOURCE, timeout=60) as response:
                source = response.read(10_000_000)
        data = build_catalogue(source)
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as temp:
            output = Path(temp) / path.name
            output.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            output.replace(path)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Could not prepare Hearthic data: {error}\n")
    print(
        f"Prepared {len(data['cards'])} definitions and {len(data['aliases'])} aliases in {path.parent}"
    )


if __name__ == "__main__":
    main()
