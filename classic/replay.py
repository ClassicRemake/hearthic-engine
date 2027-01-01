"""Lossless binary storage for standalone schema 1 matches.

HCR version 1 is a single checksummed zlib stream after the magic bytes. The
payload holds the deal and result, then columns of decision data. Card numbers
encode the printed ID itself so a catalogue reorder cannot change a deck.
Actions use entity IDs, never indices into a particular engine's legal moves.
"""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
import zlib
from io import BytesIO
from pathlib import Path
from typing import Any

from .actions import Action

MAGIC = b"HCR\x01"
MAX_REPLAY_BYTES = 8 * 1024 * 1024
_MAX_ACTIONS = 16_384
_MAX_CARDS = 1000
_MAX_TEXT = 4096
_MAX_TIME = 253_402_300_799_999  # Last UTC millisecond in year 9999.

# These orders belong to the file format. Never derive them from the engine.
# Eleven bits per printed ID, with 2047 reserved for a literal string.
_CARD_RANGES = {
    "VAN_EX1_": (0, 1000),
    "VAN_CS2_": (1000, 1300),
    "VAN_NEW1_": (1300, 1400),
    "VAN_DS1_": (1400, 1650),
    "VAN_CS1_": (1650, 1900),
    "VAN_tt_": (1900, 2000),
    "VAN_PRO_": (2000, 2047),
}
_LOADOUTS = (
    ("HERO_DRUID", "HP_DRUID_SHAPESHIFT"),
    ("HERO_HUNTER", "HP_HUNTER_STEADY_SHOT"),
    ("HERO_MAGE", "HP_MAGE_FIREBLAST"),
    ("HERO_PALADIN", "HP_PALADIN_REINFORCE"),
    ("HERO_PRIEST", "HP_PRIEST_LESSER_HEAL"),
    ("HERO_ROGUE", "HP_ROGUE_DAGGER_MASTERY"),
    ("HERO_SHAMAN", "HP_SHAMAN_TOTEMIC_CALL"),
    ("HERO_WARLOCK", "HP_WARLOCK_LIFE_TAP"),
    ("HERO_WARRIOR", "HP_WARRIOR_ARMOR_UP"),
)
_CHOICES = (
    "",
    "damage",
    "heal",
    "charge",
    "taunt",
    "attack",
    "health_taunt",
    "draw",
    "buff",
    "treants",
    "silence",
    "mana",
    "panther",
    "aoe",
)
_MOVES = (
    "mulligan",
    "end_turn",
    "play_card",
    "attack",
    "hero_power",
    "tracking_choice",
    "concede",
    "start_game",
)
_TARGETED = ("play_card", "attack", "hero_power")
_SOURCED = (*_TARGETED, "tracking_choice")


class _Writer(bytearray):
    def number(self, value: int) -> None:
        """Unsigned LEB128. Most entity IDs need only one byte."""
        if type(value) is not int or not 0 <= value < 1 << 64:
            raise ValueError("Invalid replay integer")
        while value >= 128:
            self.append(128 | (value & 127))
            value >>= 7
        self.append(value)

    def text(self, value: str) -> None:
        data = value.encode("utf-8")
        if len(data) > _MAX_TEXT:
            raise ValueError("Replay string too long")
        self.number(len(data))
        self.extend(data)

    def identifier(self, value: str) -> None:
        if not re.fullmatch("[0-9a-f]{32}", value):
            raise ValueError("Expected 32 lowercase hexadecimal digits")
        self.extend(bytes.fromhex(value))

    def deck(self, cards: list[str]) -> None:
        if len(cards) > _MAX_CARDS:
            raise ValueError("Too many cards in replay deck")
        self.number(len(cards))
        packed = 0
        literals = _Writer()
        for i, card in enumerate(cards):
            base, limit = _CARD_RANGES.get(card[:-3], (0, 0))
            code = base + int(card[-3:]) if re.fullmatch("[0-9]{3}", card[-3:]) else 2047
            if code >= limit:
                literals.text(card)
                code = 2047
            packed |= code << (11 * i)
        self.extend(packed.to_bytes((11 * len(cards) + 7) // 8, "little"))
        self.extend(literals)


class _Reader(BytesIO):
    def take(self, size: int) -> bytes:
        data = self.read(size)
        if len(data) != size:
            raise ValueError("Truncated replay")
        return data

    def number(self, maximum: int = (1 << 64) - 1) -> int:
        value = 0
        for shift in range(0, 64, 7):
            part = self.take(1)[0]
            value |= (part & 127) << shift
            if part < 128:
                if value > maximum or (shift and not part):
                    break
                return value
        raise ValueError("Invalid replay integer")

    def text(self) -> str:
        return self.take(self.number(_MAX_TEXT)).decode("utf-8")

    def deck(self) -> list[str]:
        cards = []
        count = self.number(_MAX_CARDS)
        packed = int.from_bytes(self.take((11 * count + 7) // 8), "little")
        for _ in range(count):
            code = packed & 2047
            packed >>= 11
            if code == 2047:
                cards.append(self.text())
            else:
                for prefix, (base, limit) in _CARD_RANGES.items():
                    if code < limit:
                        cards.append(f"{prefix}{code - base:03}")
                        break
        if packed:
            raise ValueError("Invalid replay deck padding")
        return cards

    def player(self) -> dict[str, Any]:
        name = self.text()
        code = self.number(len(_LOADOUTS))
        hero, power = _LOADOUTS[code - 1] if code else (self.text(), self.text())
        return {"name": name, "hero_id": hero, "hero_power_id": power, "deck": self.deck()}


def _write_actions(out: _Writer, saved: dict[str, Any]) -> None:
    # Similar values compress better together. A 4-bit action code stores
    # the move type and seat, and identifies its entries in later columns.
    times, sources, targets, plays = _Writer(), _Writer(), _Writer(), _Writer()
    previous = saved["created_unix_ms"]
    steps = saved["actions"]
    if not 1 <= len(steps) <= _MAX_ACTIONS:
        raise ValueError("Invalid replay action count")
    out.number(len(steps))
    for index, step in enumerate(steps):
        move = Action.parse(step["action"])
        code = _MOVES.index(move.type) | (move.player_id << 3)
        if index % 2:
            out[-1] |= code << 4
        else:
            out.append(code)

        # A fixed 16-bit delay covers most moves. The escape still permits
        # exact timestamps after long breaks, without rounding to seconds.
        at = step["at_unix_ms"]
        if type(at) is not int or not previous <= at <= _MAX_TIME:
            raise ValueError("Invalid replay timestamp")
        elapsed = at - previous
        times.extend(min(elapsed, 65535).to_bytes(2, "little"))
        if elapsed >= 65535:
            times.number(elapsed - 65535)
        previous = at

        if move.type == "mulligan":
            sources.number(len(move.choices))
            for entity in move.choices:
                sources.number(entity)
        if move.type in _SOURCED:
            sources.number(move.source)
        if move.type in _TARGETED:
            targets.number(move.target)
        if move.type == "play_card":
            choice = _CHOICES.index(move.choice) if move.choice in _CHOICES else 15
            plays.number(((move.position + 1) << 4) | choice)
            if choice == 15:
                plays.text(move.choice)

    for column in (times, sources, targets, plays):
        out.extend(column)


def _read_actions(data: _Reader, created: int) -> list[dict[str, Any]]:
    count = data.number(_MAX_ACTIONS)
    if not count:
        raise ValueError("Invalid replay action count")
    controls = data.take((count + 1) // 2)
    if count % 2 and controls[-1] >> 4:
        raise ValueError("Invalid replay padding")
    at = created
    steps: list[dict[str, Any]] = []
    for index in range(count):
        code = (controls[index // 2] >> (4 * (index % 2))) & 15
        move = Action(_MOVES[code & 7], code >> 3)
        elapsed = int.from_bytes(data.take(2), "little")
        if elapsed == 65535:
            elapsed += data.number()
        at += elapsed
        if at > _MAX_TIME:
            raise ValueError("Invalid replay timestamp")
        steps.append({"at_unix_ms": at, "action": move.to_dict()})

    moves = [step["action"] for step in steps]
    for action in moves:
        if action["type"] == "mulligan":
            action["choices"] = [data.number() for _ in range(data.number(4))]
        elif action["type"] in _SOURCED:
            action["source"] = data.number()
    for action in moves:
        if action["type"] in _TARGETED:
            action["target"] = data.number()
    for action in moves:
        if action["type"] == "play_card":
            value = data.number()
            action["position"] = (value >> 4) - 1
            choice = value & 15
            if choice == 15:
                action["choice"] = data.text()
            elif choice < len(_CHOICES):
                action["choice"] = _CHOICES[choice]
            else:
                raise ValueError("Invalid replay choice")
    return steps


def _write_metadata(out: _Writer, saved: dict[str, Any]) -> None:
    # Store common match settings as flags. Preserve all optional annotations
    # as JSON so callers can retain information unknown to the engine.
    if "metadata" not in saved:
        out.number(0)
        return
    if not isinstance(saved["metadata"], dict):
        raise TypeError("Expected replay metadata to be a JSON object")
    extra = saved["metadata"].copy()
    simultaneous = extra.get("simultaneous_mulligan") is True
    if simultaneous:
        del extra["simultaneous_mulligan"]
    game_type = extra.pop("game_type", None)
    encoded = json.dumps(extra, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    out.number((len(encoded) << 2) | (int(game_type is not None) << 1) | simultaneous)
    if game_type is not None:
        out.number(game_type)
    out.extend(encoded)


def _encode(saved: dict[str, Any]) -> bytes:
    if saved["schema"] != 1 or len(saved["players"]) != 2:
        raise ValueError("Expected a schema 1 replay with two players")
    out = _Writer()
    out.identifier(saved["game_id"])
    out.number(saved["created_unix_ms"])
    out.number(saved["rules_version"])
    out.number(saved["shuffle_version"])
    out.number(saved["starter"])
    if type(saved["seed"]) is not int:
        raise ValueError("Expected an unsigned 64-bit seed")
    out.extend(saved["seed"].to_bytes(8, "little"))
    for player in saved["players"]:
        out.text(player["name"])
        loadout = player["hero_id"], player["hero_power_id"]
        if loadout in _LOADOUTS:
            out.number(_LOADOUTS.index(loadout) + 1)
        else:
            out.number(0)
            out.text(loadout[0])
            out.text(loadout[1])
        out.deck(player["deck"])
    result = saved["result"]
    out.number(result["turns"])
    out.number(2 if result["winner_seat"] is None else result["winner_seat"])
    out.identifier(result["final_state_hash"])
    _write_metadata(out, saved)
    _write_actions(out, saved)
    return bytes(out)


def _finite(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Invalid replay metadata number")
    return number


def _decode(raw: bytes) -> dict[str, Any]:
    data = _Reader(raw)
    saved: dict[str, Any] = {
        "schema": 1,
        "game_id": data.take(16).hex(),
        "created_unix_ms": data.number(_MAX_TIME),
        "rules_version": data.number(),
        "shuffle_version": data.number(),
        "starter": data.number(1),
        "seed": int.from_bytes(data.take(8), "little"),
        "players": [data.player(), data.player()],
    }
    turns, winner = data.number(), data.number(2)
    saved["result"] = {
        "turns": turns,
        "winner_seat": None if winner == 2 else winner,
        "final_state_hash": data.take(16).hex(),
    }
    descriptor = data.number((MAX_REPLAY_BYTES << 2) | 3)
    if descriptor:
        game_type = data.number() if descriptor & 2 else None
        metadata = json.loads(
            data.take(descriptor >> 2).decode("utf-8"), parse_constant=_finite, parse_float=_finite
        )
        if not isinstance(metadata, dict):
            raise ValueError("Expected replay metadata to be a JSON object")
        if game_type is not None:
            metadata["game_type"] = game_type
        if descriptor & 1:
            metadata["simultaneous_mulligan"] = True
        saved["metadata"] = metadata
    saved["actions"] = _read_actions(data, saved["created_unix_ms"])
    if data.read(1):
        raise ValueError("Trailing replay data")
    return saved


def dumps(saved: dict[str, Any]) -> bytes:
    """Encode a complete record. Never silently omit unrecognised or inconsistent fields."""
    try:
        raw = _encode(saved)
        if len(raw) > MAX_REPLAY_BYTES:
            raise ValueError("Replay exceeds the size limit")
        if _decode(raw) != saved:
            raise ValueError("Inconsistent or unsupported replay fields")
    except (AttributeError, IndexError, KeyError, OverflowError, RecursionError, TypeError) as exc:
        raise ValueError("Invalid replay record") from exc
    encoded = MAGIC + zlib.compress(raw, 9)
    if len(encoded) > MAX_REPLAY_BYTES:
        raise ValueError("Replay exceeds the size limit")
    return encoded


def loads(data: bytes) -> dict[str, Any]:
    """Decode one bounded record. Use engine playback to verify its game result."""
    if not isinstance(data, bytes) or not data.startswith(MAGIC):
        raise ValueError("Unsupported replay format or version")
    if len(data) > MAX_REPLAY_BYTES:
        raise ValueError("Replay exceeds the size limit")
    try:
        stream = zlib.decompressobj()
        raw = stream.decompress(data[len(MAGIC) :], MAX_REPLAY_BYTES + 1)
        if len(raw) > MAX_REPLAY_BYTES:
            raise ValueError("Replay exceeds the size limit")
        if not stream.eof or stream.unused_data:
            raise ValueError("Truncated replay or trailing data")
        return _decode(raw)
    except (RecursionError, zlib.error) as exc:
        raise ValueError("Invalid replay data") from exc


def write_private(path: Path, data: bytes) -> None:
    """Publish a complete file exclusively. Never follow or overwrite an existing destination."""
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        staged = Path(temp) / "replay"
        with staged.open("xb") as file:
            if hasattr(os, "fchmod"):
                os.fchmod(file.fileno(), 0o600)
            file.write(data)
        os.link(staged, path)
