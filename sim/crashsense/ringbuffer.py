"""Fixed-size pre-crash ring buffer (default 10 s at 200 Hz = 2000 samples)."""
from __future__ import annotations


class RingBuffer:
    def __init__(self, seconds: float = 10.0, fs: float = 200.0):
        self.size = int(seconds * fs)
        self._buf = [None] * self.size
        self._head = 0
        self._count = 0

    def push(self, item) -> None:
        self._buf[self._head] = item
        self._head = (self._head + 1) % self.size
        self._count = min(self._count + 1, self.size)

    def snapshot(self) -> list:
        """Oldest first."""
        start = (self._head - self._count) % self.size
        return [self._buf[(start + i) % self.size] for i in range(self._count)]

    def __len__(self) -> int:
        return self._count
