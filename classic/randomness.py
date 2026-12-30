"""Gameplay randomness compatible with the original Linux engine.

The opening deal uses Python's string-seeded shuffle. Subsequent choices use
MT19937-64, a different generator from Python's 32-bit Mersenne Twister.
Keeping the bounded draw and shuffle here makes a seed portable.
"""

from collections.abc import Sequence
from typing import TypeVar

T = TypeVar("T")
MASK = (1 << 64) - 1
LOW = (1 << 31) - 1


class RandomStream:
    def __init__(self, seed: int):
        self._words = [seed & MASK]
        for i in range(1, 312):
            previous = self._words[-1]
            self._words.append((6364136223846793005 * (previous ^ (previous >> 62)) + i) & MASK)
        self._index = 0

    def _next(self) -> int:
        words = self._words
        i = self._index
        self._index = (i + 1) % 312
        joined = (words[i] & ~LOW) | (words[self._index] & LOW)
        value = words[(i + 156) % 312] ^ (joined >> 1)
        if joined & 1:
            value ^= 0xB5026F5AA96619E9
        words[i] = value
        value ^= (value >> 29) & 0x5555555555555555
        value ^= (value << 17) & 0x71D67FFFEDA60000
        value ^= (value << 37) & 0xFFF7EEE000000000
        return value ^ (value >> 43)

    def index(self, size: int) -> int:
        """Multiply and reject the short interval to sample uniformly."""
        if size <= 0:
            raise ValueError("Empty random selection")
        threshold = (1 << 64) % size
        while True:
            product = self._next() * size
            if (product & MASK) >= threshold:
                return product >> 64

    def choice(self, values: Sequence[T]) -> T:
        return values[self.index(len(values))]

    def shuffle(self, values: list[T]) -> None:
        """libstdc++ consumes one random number per pair of swaps for small decks."""
        size = len(values)
        if size < 2:
            return
        i = 1
        if size % 2 == 0:
            j = self.index(2)
            values[i], values[j] = values[j], values[i]
            i += 1
        while i < size:
            first, second = divmod(self.index((i + 1) * (i + 2)), i + 2)
            values[i], values[first] = values[first], values[i]
            values[i + 1], values[second] = values[second], values[i + 1]
            i += 2
