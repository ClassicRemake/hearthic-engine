"""Public match interface."""

from __future__ import annotations

import random
import secrets
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from . import actions, events, turns, views
from .actions import Action
from .catalogue import BANNED, CARDS, POWERS, lookup
from .combat import attack
from .play import play, use_power
from .state import CURRENT_RULES_VERSION, State


@dataclass(frozen=True, slots=True)
class Deck:
    """A validated thirty-card constructed deck."""

    hero_class: str
    cards: tuple[str, ...]

    def __init__(self, hero_class: str, cards: Iterable[str]):
        if not isinstance(hero_class, str):
            raise TypeError("Expected a hero class name")
        hero_class = hero_class.upper()
        if hero_class not in POWERS:
            raise ValueError(f"Unknown hero class {hero_class!r}")
        ids = tuple(lookup(key).card_id for key in cards)
        if len(ids) != 30:
            raise ValueError("A constructed deck requires 30 cards")
        for key, count in Counter(ids).items():
            card = CARDS[key]
            if not card.collectible or key in BANNED:
                raise ValueError(f"{card.name} is unavailable in constructed play")
            if card.card_class not in ("NEUTRAL", hero_class):
                raise ValueError(f"{card.name} cannot be used by {hero_class}")
            if count > card.limit:
                raise ValueError(f"Too many copies of {card.name}")
        object.__setattr__(self, "hero_class", hero_class)
        object.__setattr__(self, "cards", ids)


class Game:
    """A synchronous two-player match. Send legal actions to step(), one at a time."""

    rules_version = CURRENT_RULES_VERSION
    supported_rules_versions = (8, CURRENT_RULES_VERSION)
    shuffle_version = 2

    def __init__(
        self,
        first: Deck,
        second: Deck,
        *,
        seed: int | None = None,
        first_player_id: int = 0,
        rules_version: int = CURRENT_RULES_VERSION,
    ):
        self._deal(
            (first.cards, second.cards),
            (f"HERO_{first.hero_class}", f"HERO_{second.hero_class}"),
            (POWERS[first.hero_class], POWERS[second.hero_class]),
            first_player_id,
            seed,
            rules_version,
        )

    @classmethod
    def new_game(
        cls,
        *,
        deck_ids: tuple[Iterable[str], Iterable[str]],
        hero_ids: tuple[str, str],
        hero_power_ids: tuple[str, str],
        first_player_id: int = 0,
        seed: int | None = None,
        rules_version: int = CURRENT_RULES_VERSION,
    ) -> Game:
        """Deal explicit lists and loadouts, bypassing constructed deck restrictions."""
        game = cls.__new__(cls)
        game._deal(deck_ids, hero_ids, hero_power_ids, first_player_id, seed, rules_version)
        return game

    def _deal(
        self,
        decks: tuple[Iterable[str], Iterable[str]],
        heroes: tuple[str, str],
        powers: tuple[str, str],
        first_player_id: int,
        seed: int | None,
        rules_version: int,
    ) -> None:
        if type(rules_version) is not int or rules_version not in self.supported_rules_versions:
            raise ValueError("Unsupported game rules version")
        if type(first_player_id) is not int or first_player_id not in (0, 1):
            raise ValueError("The first player must be 0 or 1")
        if seed is None:
            seed = secrets.randbits(64)
        if type(seed) is not int or not 0 <= seed < 2**64:
            raise ValueError("Expected an unsigned 64-bit seed")
        if len(decks) != 2 or len(heroes) != 2 or len(powers) != 2:
            raise ValueError("Provide two decks, heroes and powers")
        self.seed = seed
        self.rules_version = rules_version
        self._state = state = State(seed, first_player_id, rules_version)
        opening = random.Random(f"opening-shuffle:{seed}")
        for p, deck, hero, power in zip(state.players, decks, heroes, powers):
            if hero not in CARDS or CARDS[hero].type != "HERO":
                raise ValueError(f"Invalid hero {hero!r}")
            if power not in CARDS or CARDS[power].type != "HERO_POWER":
                raise ValueError(f"Invalid hero power {power!r}")
            state.move(state.create(hero, p, opening=True), "hero")
            state.move(state.create(power, p, opening=True), "hero_power")
            shuffled = [lookup(card_id).card_id for card_id in deck]
            opening.shuffle(shuffled)
            size = 3 if p is state.active else 4
            for index, key in enumerate(shuffled):
                state.move(state.create(key, p, opening=True), "hand" if index < size else "deck")

    @property
    def active_player_id(self) -> int:
        return self._state.active.id

    @property
    def decision_player_id(self) -> int:
        return actions.decision_player(self._state).id

    @property
    def turn_number(self) -> int:
        return self._state.turn

    @property
    def phase(self) -> str:
        return self._state.phase

    @property
    def game_over(self) -> bool:
        return self._state.over

    @property
    def winner_id(self) -> int | None:
        return self._state.winner

    def legal_actions(self) -> list[dict[str, Any]]:
        """Every concrete decision for the current actor, excluding concession."""
        return [action.to_dict() for action in actions.legal_actions(self._state)]

    def snapshot(self) -> dict[str, Any]:
        """Trusted full state projection, including hands, Secrets and deck order."""
        return views.snapshot(self._state)

    def view(self, player_id: int) -> dict[str, Any]:
        """A player-scoped projection with private zones and legal moves filtered."""
        if type(player_id) is not int or player_id not in (0, 1):
            raise ValueError("Player must be 0 or 1")
        result = views.snapshot(self._state, player_id)
        result["legal_actions"] = (
            self.legal_actions() if player_id == self.decision_player_id else []
        )
        return result

    def step(
        self, action: Action | Mapping[str, Any], *, detailed: bool = False
    ) -> list[dict[str, Any]]:
        """Validate and resolve one action.

        By default return the core fatigue and discard events. With detailed=True
        also describe the action and net changes in health, shields and zones.
        Both formats are for the trusted match owner.
        """
        s = self._state
        move = actions.validate(s, action)
        before = self.snapshot() if detailed else None
        s.events = []
        self._apply(move)
        core = sorted(s.events, key=lambda e: e["type"] != "FATIGUE")
        if before is None:
            return core
        submitted = action.to_dict() if isinstance(action, Action) else dict(action)
        return events.describe(submitted, before, self.snapshot(), core)

    def _apply(self, move: Action) -> None:
        s = self._state
        p = s.players[move.player_id]
        if move.type == "concede":
            s.finish(p.enemy.id)
        elif move.type == "mulligan":
            turns.mulligan(s, p, [s.cards[i] for i in move.choices])
        elif move.type == "start_game":
            turns.start_game(s)
        elif move.type == "end_turn":
            turns.end_turn(s)
        elif move.type == "attack":
            attack(s, s.cards[move.source], s.cards[move.target])
        elif move.type == "play_card":
            play(s, s.cards[move.source], s.cards.get(move.target), move.position, move.choice)
        elif move.type == "hero_power":
            use_power(s, s.cards.get(move.target))
        elif move.type == "tracking_choice":
            s.choose_tracking(s.cards[move.source])
