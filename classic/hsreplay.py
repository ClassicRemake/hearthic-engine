"""Re-run a private Hearthic recording and emit the HSReplay 1.8 protocol."""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from . import ids
from .actions import CHOOSE_ONE, Action, validate
from .game import Game
from .hsentities import card_id, project
from .model import Card
from .recording import initial_game, verify_result
from .replay import MAX_REPLAY_BYTES, loads, write_private
from .state import State

# HearthSim HSReplay 1.8 DTD and Hearthstone wire enums.
# https://github.com/HearthSim/hsreplay-xml/blob/master/hsreplay.dtd
_BLOCK = {"attack": 1, "power": 3, "trigger": 5, "deaths": 6, "play": 7, "fatigue": 8}
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _time(ms: int) -> str:
    if type(ms) is not int or not 0 <= ms < 253402300800000:
        raise ValueError("Invalid replay timestamp")
    return (
        (_EPOCH + timedelta(milliseconds=ms))
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _add(parent: ET.Element, tag_name: str, **attrs: Any) -> ET.Element:
    return ET.SubElement(parent, tag_name, {k: str(v) for k, v in attrs.items() if v is not None})


def _tags(element: ET.Element, tags: dict[int, int]) -> None:
    for key, value in sorted(tags.items()):
        if value:
            _add(element, "Tag", tag=key, value=value)


def _entity(number: int) -> int:
    return number + 3 if number else 0


def _info(block: ET.Element, kind: int, value: int, entity: int) -> None:
    _add(_add(block, "MetaData", meta=kind, data=value), "Info", index=0, entity=entity)


def _annotation(parent: ET.Element, label: str, data: dict[str, Any]) -> None:
    """Preserve match metadata outside the standard protocol vocabulary."""
    payload = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    parent.append(ET.ProcessingInstruction(label, payload.replace(">", r"\u003e")))


def _attributes(element: ET.Element, metadata: Any, *fields: str) -> None:
    """Only copy numeric protocol fields explicitly provided by the caller."""
    if not isinstance(metadata, dict):
        raise TypeError("Invalid HSReplay metadata")
    for field in fields:
        if field in metadata:
            value = metadata[field]
            if type(value) is not int or value < (-1 if field == "rank" else 0):
                raise ValueError(f"Invalid HSReplay {field}")
            element.set(field, str(value))


class _Writer:
    def __init__(self, state: State, saved: dict[str, Any]):
        self.state = state
        self.ts = _time(saved["created_unix_ms"])
        self.root = ET.Element("HSReplay", version="1.8")
        metadata = saved.get("metadata", {})
        _attributes(self.root, metadata, "build")
        profiles = metadata.get("players", [{}, {}])
        if not isinstance(profiles, list) or len(profiles) != 2:
            raise ValueError("Expected two player profiles")
        gid = saved["game_id"]
        # The protocol expects a Net.log number. Keep the original UUID in the header.
        numeric_id = int(gid, 16) if re.fullmatch("[0-9a-f]{32}", gid) else None
        game_type = metadata.get("game_type", 2)
        if type(game_type) is not int or game_type < 0:
            raise ValueError("Invalid game type")
        self.game = _add(self.root, "Game", id=numeric_id, type=game_type, format=3, ts=self.ts)
        _attributes(self.game, metadata, "scenarioID")
        self.current = self.game
        self.resolving: int | None = None
        self.option_id = 0
        self.choice_id = 2
        self.pending: dict[int, Action] = {}
        self.branches: dict[tuple[int, str], int] = {}
        self.frame = project(state)
        header = {k: v for k, v in saved.items() if k not in ("players", "actions")}
        header["players"] = [
            {k: v for k, v in p.items() if k not in ("deck", "name")} for p in saved["players"]
        ]
        _annotation(self.game, "hearthic", header)
        initial = _add(self.game, "GameEntity", id=1)
        _tags(initial, self.frame[1][1])
        _add(initial, "Tag", tag=2042, value=int(saved["seed"]))  # GAME_SEED, including zero
        for seat, profile in enumerate(saved["players"]):
            if _INVALID_XML.search(profile["name"]):
                raise ValueError("Invalid XML character in player name")
            player = _add(self.game, "Player", id=seat + 2, playerID=seat + 1, name=profile["name"])
            _attributes(
                player, profiles[seat], "accountHi", "accountLo", "rank", "legendRank", "cardback"
            )
            _tags(player, self.frame[seat + 2][1])
            if not profile["deck"]:
                continue
            deck = _add(player, "Deck", type=2 if game_type == 1 and seat == 1 else 1)
            for key in profile["deck"]:
                _add(deck, "Card", id=card_id(key))
        for entity, (key, tags) in self.frame.items():
            if entity > 3:
                _tags(_add(self.game, "FullEntity", id=entity, cardID=key), tags)
        for p in state.players:
            if p.hand:
                self._offer(p.id + 1, p.id, 1, 1, p.hand)
        state.observer = self

    def sync(self) -> None:
        """Flush transitions inside an action as well as the final position."""
        new = project(self.state)
        if self.resolving is not None and not self.state.over:
            # Keep combat/end of turn active across intermediate damage and triggers.
            if self.resolving == 12 and self.state.turn != self.frame[1][1][20]:
                self.resolving = 9  # MAIN_START
            new[1][1][19] = self.resolving
        for entity, item in new.items():
            old = self.frame.get(entity)
            if old == item:
                continue
            key, tags = item
            if old is None:
                _tags(_add(self.current, "FullEntity", id=entity, cardID=key), tags)
                continue
            if key != old[0]:
                _tags(_add(self.current, "ChangeEntity", entity=entity, cardID=key), tags)
                continue
            before = old[1]
            zone = tags.get(49)
            if entity > 3 and zone != before.get(49):
                if zone == 2:
                    _add(self.current, "HideEntity", entity=entity, zone=zone)
                elif before.get(49) in (2, 7) or (before.get(49) == 3 and zone in (1, 4, 5)):
                    _tags(_add(self.current, "ShowEntity", entity=entity, cardID=key), tags)
            for tag in sorted(before.keys() | tags.keys()):
                value = tags.get(tag, 0)
                if value != before.get(tag, 0):
                    _add(self.current, "TagChange", entity=entity, tag=tag, value=value)
        self.frame = new

    @contextmanager
    def block(self, kind: str, source: Card | None, target: Card | None = None) -> Iterator[None]:
        self.sync()
        outer = self.current
        node = _add(
            outer,
            "Block",
            type=_BLOCK[kind],
            entity=_entity(source.entity_id) if source else 1,
            target=_entity(target.entity_id) if target else 0,
            ts=self.ts,
        )
        self.current = node
        try:
            yield
            self.sync()
        finally:
            self.current = outer
        # The engine visits potential listeners even when their condition fails.
        if not len(node):
            outer.remove(node)

    def amount(self, target: Card, value: int, *, healing: bool = False) -> None:
        if value:
            _info(self.current, 2 if healing else 1, value, _entity(target.entity_id))
        self.sync()

    def _offer(self, number: int, seat: int, kind: int, source: int, cards: list[Card]) -> None:
        choices = _add(
            self.game,
            "Choices",
            id=number,
            entity=seat + 2,
            type=kind,
            source=source,
            min=0 if kind == 1 else 1,
            max=len(cards) if kind == 1 else 1,
            ts=self.ts,
        )
        for index, card in enumerate(cards):
            _add(choices, "Choice", index=index, entity=_entity(card.entity_id))

    def _chosen(self, move: Action) -> None:
        opening = move.type == "mulligan"
        number = move.player_id + 1 if opening else self.choice_id
        sent = _add(self.game, "SendChoices", id=number, type=1 if opening else 2, ts=self.ts)
        chosen = _add(self.game, "ChosenEntities", entity=move.player_id + 2, id=number, ts=self.ts)
        for index, key in enumerate(move.choices if opening else (move.source,)):
            for packet in (sent, chosen):
                _add(packet, "Choice", index=index, entity=_entity(key))

    def _branch(self, source: int, choice: str) -> int:
        """Choose One spells are separate entities in the protocol, outside the deck."""
        pair = (source, choice)
        if pair not in self.branches:
            card = self.state.cards[source]
            suffixes = (
                "ba"
                if card.id in (ids.ANCIENT_OF_WAR, ids.POWER_OF_THE_WILD, ids.STARFALL)
                else "ab"
            )
            printed = card.id + suffixes[CHOOSE_ONE[card.id].index(choice)]
            number = 1_000_000 + len(self.branches)
            self.branches[pair] = number
            _tags(
                _add(self.game, "FullEntity", id=number, cardID=printed, ts=self.ts),
                {49: 6, 50: card.player.id + 1, 53: number, 202: 5, 313: _entity(source)},
            )
        return self.branches[pair]

    def _options(self, offered: list[dict[str, Any]]) -> dict[tuple[int, str], tuple[int, int]]:
        # One option per source. Placement is an argument of SendOption.
        grouped: dict[int, dict[str, list[int]]] = {}
        for action in offered:
            source, choice = action["source"], action["choice"]
            targets = grouped.setdefault(source, {}).setdefault(choice, [])
            if action["target"] and action["target"] not in targets:
                targets.append(action["target"])
            if choice:
                self._branch(source, choice)
        self.option_id += 1
        packet = _add(self.game, "Options", id=self.option_id, ts=self.ts)
        indices = {}
        for index, (source, choices) in enumerate(grouped.items()):
            option = _add(
                packet, "Option", index=index, entity=_entity(source), type=3 if source else 2
            )
            for sub, (choice, targets) in enumerate(choices.items()):
                branch = option
                if choice:
                    branch = _add(
                        option, "SubOption", index=sub, entity=self._branch(source, choice)
                    )
                indices[source, choice] = (index, sub if choice else -1)
                for i, target in enumerate(targets):
                    _add(branch, "Target", index=i, entity=_entity(target))
        return indices

    def _apply(self, game: Game, move: Action, sub: int) -> None:
        kind = move.type
        seat = move.player_id
        source = _entity(move.source) or seat + 2
        if kind == "tracking_choice" and self.state.tracking_source:
            source = _entity(self.state.tracking_source.entity_id)
        block = {"play_card": "play", "hero_power": "power", "attack": "attack"}.get(
            kind, "trigger"
        )
        node = _add(
            self.game,
            "Block",
            entity=source,
            type=_BLOCK[block],
            target=_entity(move.target),
            index=move.position + 1 if move.position >= 0 else -1,
            subOption=sub,
            ts=self.ts,
        )
        self.current = node
        if move.target:
            _info(node, 0, 0, _entity(move.target))
        if kind == "concede":
            # Concession precedes the final WON/LOST pair.
            _add(node, "TagChange", entity=seat + 2, tag=17, value=8)
        if kind in ("end_turn", "attack"):
            self.resolving = 12 if kind == "end_turn" else 11
            _add(node, "TagChange", entity=1, tag=19, value=self.resolving)
            self.frame[1][1][19] = self.resolving
        game.step(move)
        self.resolving = None
        self.sync()
        self.current = self.game

    def decision(
        self, game: Game, step: dict[str, Any], *, simultaneous: bool, revision: int
    ) -> None:
        move = validate(self.state, step["action"])
        kind = move.type
        indices = {}
        if game.phase == "MAIN" and not self.state.tracking:
            indices = self._options(game.legal_actions())
        self.ts = _time(step["at_unix_ms"])
        extra = {k: v for k, v in step.items() if k != "action"}
        extra.update(kind=kind, seat=move.player_id, turn=game.turn_number, revision=revision)
        if move.choice:
            extra["choice"] = move.choice
        _annotation(self.game, "hearthic-action", extra)
        sub = -1
        if kind in ("mulligan", "tracking_choice"):
            self._chosen(move)
            if kind == "mulligan" and simultaneous:
                if move.player_id in self.pending:
                    raise ValueError("Duplicate opening decision")
                self.pending[move.player_id] = move
                if len(self.pending) == 2:
                    # Arrival timestamps remain in journal order, resolution follows the starter.
                    first = game.active_player_id
                    for seat in (first, 1 - first):
                        self._apply(game, self.pending[seat], -1)
                    self.pending.clear()
                return
        elif kind not in ("start_game", "concede"):
            option, sub = indices[move.source, move.choice]
            _add(
                self.game,
                "SendOption",
                option=option,
                subOption=sub,
                position=move.position + 1,
                target=_entity(move.target),
                ts=self.ts,
            )
        self._apply(game, move, sub)
        if self.state.tracking and not game.game_over:
            self.choice_id += 1
            assert self.state.tracking_source is not None
            self._offer(
                self.choice_id,
                game.active_player_id,
                2,
                _entity(self.state.tracking_source.entity_id),
                self.state.tracking,
            )


def to_xml(saved: dict[str, Any], *, game_type: type[Game] = Game) -> bytes:
    """Build a complete private HSReplay document, verifying the recorded result."""
    game = initial_game(saved, game_type)
    simultaneous = saved.get("metadata", {}).get("simultaneous_mulligan", False)
    if type(simultaneous) is not bool:
        raise ValueError("Invalid mulligan mode")
    writer = _Writer(game._state, saved)
    try:
        for index, step in enumerate(saved["actions"], 1):
            writer.decision(game, step, simultaneous=simultaneous, revision=index)
    finally:
        game._state.observer = None
    verify_result(saved, game)
    ET.indent(writer.root)
    document: bytes = ET.tostring(writer.root, encoding="utf-8", xml_declaration=True)
    return document + b"\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Compact .hcr match")
    parser.add_argument("output", type=Path, help="New .hsreplay.xml file")
    args = parser.parse_args()
    try:
        with args.input.open("rb") as file:
            data = file.read(MAX_REPLAY_BYTES + 1)
        if len(data) > MAX_REPLAY_BYTES:
            raise ValueError("Replay exceeds the size limit")
        write_private(args.output, to_xml(loads(data)))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError) as error:
        parser.error(str(error))
    print(args.output)


if __name__ == "__main__":
    main()
