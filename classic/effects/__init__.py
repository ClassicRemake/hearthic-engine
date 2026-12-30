"""Resolve a play once its target, if any, has been finalized."""

from ..model import Card
from ..state import State
from . import battlecries, spells, targeted
from .registry import TARGETED, UNTARGETED, Play

__all__ = ["battlecries", "resolve", "spells", "targeted"]


def resolve(state: State, source: Card, target: Card | None, choice: str) -> None:
    play = Play(state, source, choice)
    if target is not None:
        if source.id in TARGETED:
            TARGETED[source.id](play, target)
    elif source.id in UNTARGETED:
        UNTARGETED[source.id](play)
