"""Private, timestamped recording and deterministic playback of Classic games."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from collections.abc import Iterable, Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

from . import actions
from .actions import Action
from .catalogue import lookup
from .game import Deck, Game
from .replay import _MAX_CARDS, _MAX_TEXT, dumps, write_private

RULES_VERSION = 9
SHUFFLE_VERSION = 2


def state_hash(game: Game) -> str:
    """Fingerprint the full final projection, including hidden zones."""
    data = {"projector_version": 1, **game.snapshot()}
    raw = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.blake2s(raw, digest_size=16).hexdigest()


def _now(ms: int | None) -> int:
    if ms is None:
        return time.time_ns() // 1_000_000
    if type(ms) is not int or not 0 <= ms < 253402300800000:
        raise ValueError("Expected a UTC Unix timestamp in milliseconds")
    return ms


class RecordedGame(Game):
    """Game with a private move journal. Only successful moves are recorded."""

    def __init__(
        self,
        first: Deck,
        second: Deck,
        *,
        seed: int | None = None,
        first_player_id: int = 0,
        names: tuple[str, str] = ("Player 1", "Player 2"),
        created_ms: int | None = None,
    ):
        super().__init__(first, second, seed=seed, first_player_id=first_player_id)
        self._begin((first.cards, second.cards), names, created_ms)

    @classmethod
    def new_game(
        cls,
        *,
        deck_ids: tuple[Iterable[str], Iterable[str]],
        hero_ids: tuple[str, str],
        hero_power_ids: tuple[str, str],
        first_player_id: int = 0,
        seed: int | None = None,
        names: tuple[str, str] = ("Player 1", "Player 2"),
        created_ms: int | None = None,
    ) -> RecordedGame:
        """Record custom loadouts, including shortened decks used for rules checks."""
        game = cls.__new__(cls)
        decks = tuple(tuple(lookup(key).card_id for key in deck) for deck in deck_ids)
        if len(decks) != 2:
            raise ValueError("Provide two decks")
        game._deal(decks, hero_ids, hero_power_ids, first_player_id, seed)
        game._begin(decks, names, created_ms)
        return game

    def _begin(
        self, decks: tuple[tuple[str, ...], ...], names: tuple[str, str], created: int | None
    ) -> None:
        if len(names) != 2 or not all(isinstance(n, str) and n for n in names):
            raise ValueError("Expected two player names")
        if any(len(d) > _MAX_CARDS for d in decks):
            raise ValueError(f"Recording supports up to {_MAX_CARDS} cards per deck")
        for name in names:
            if (
                re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", name)
                or len(name.encode()) > _MAX_TEXT
            ):
                raise ValueError("Invalid replay player name")
        self._moves: list[dict[str, Any]] = []
        self._header: dict[str, Any] = {
            "schema": 1,
            "game_id": secrets.token_hex(16),
            "created_unix_ms": _now(created),
            "rules_version": RULES_VERSION,
            "shuffle_version": SHUFFLE_VERSION,
            "starter": self.active_player_id,
            "seed": self.seed,
            "players": [
                {
                    "name": names[p.id],
                    "hero_id": p.hero.id,
                    "hero_power_id": p.hero_power.id,
                    "deck": list(decks[p.id]),
                }
                for p in self._state.players
            ],
        }

    def step(
        self,
        action: Action | Mapping[str, Any],
        *,
        detailed: bool = False,
        at_ms: int | None = None,
    ) -> list[dict[str, Any]]:
        at = _now(at_ms)
        previous = self._moves[-1]["at_unix_ms"] if self._moves else self._header["created_unix_ms"]
        if at < previous:
            raise ValueError("Action timestamp precedes the previous decision")
        move = actions.validate(self._state, action)
        if move.type in ("start_game", "concede", "mulligan"):
            move = Action(move.type, move.player_id, choices=move.choices)
        events = super().step(move, detailed=detailed)
        self._moves.append({"at_unix_ms": at, "action": move.to_dict()})
        return events

    def record(self, *, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        """Return a detached, complete schema-1 record for verification or export."""
        if not self.game_over:
            raise ValueError("This game is still in progress")
        return {
            **deepcopy(self._header),
            **({"metadata": deepcopy(metadata)} if metadata is not None else {}),
            "actions": deepcopy(self._moves),
            "result": {
                "winner_seat": self.winner_id,
                "turns": self.turn_number,
                "final_state_hash": state_hash(self),
            },
        }

    def to_bytes(self, *, metadata: dict[str, Any] | None = None) -> bytes:
        return dumps(self.record(metadata=metadata))

    def save(self, path: str | Path, *, metadata: dict[str, Any] | None = None) -> None:
        """Save the complete game to a new private .hcr file."""
        write_private(Path(path), self.to_bytes(metadata=metadata))


def initial_game(saved: dict[str, Any], game_type: type[Game]) -> Game:
    """Restore the pre-mulligan position without consuming any extra randomness."""
    if saved["schema"] != 1 or saved["rules_version"] != getattr(
        game_type, "rules_version", RULES_VERSION
    ):
        raise ValueError("This replay needs a different rules version")
    if saved["shuffle_version"] != SHUFFLE_VERSION:
        raise ValueError("This replay needs a different shuffle version")
    first, second = saved["players"]
    return game_type.new_game(
        deck_ids=(first["deck"], second["deck"]),
        hero_ids=(first["hero_id"], second["hero_id"]),
        hero_power_ids=(first["hero_power_id"], second["hero_power_id"]),
        seed=saved["seed"],
        first_player_id=saved["starter"],
    )


def verify_result(saved: dict[str, Any], game: Game) -> None:
    result = saved["result"]
    if (
        not game.game_over
        or result["turns"] != game.turn_number
        or result["winner_seat"] != game.winner_id
        or result["final_state_hash"] != state_hash(game)
    ):
        raise ValueError("The reconstructed game differs from the saved result")
