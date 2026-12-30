"""A standalone Classic rules engine."""

from . import ids
from .actions import Action, IllegalAction
from .catalogue import BANNED, CARDS, Definition, lookup
from .game import Deck, Game

__all__ = [
    "BANNED",
    "CARDS",
    "Action",
    "Deck",
    "Definition",
    "Game",
    "IllegalAction",
    "ids",
    "lookup",
]
