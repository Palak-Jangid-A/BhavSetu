"""Business clock. Runs in real time but can jump forward, so a demo can show
reminders, dispatch days and deliveries without waiting days."""

from __future__ import annotations

import threading
import time
from datetime import date, datetime, timedelta


class Clock:
    def __init__(self, start: datetime | None = None) -> None:
        self._start = start or datetime.now().replace(microsecond=0)
        self._real0 = time.monotonic()
        self._offset = timedelta()
        self._lock = threading.Lock()

    def now(self) -> datetime:
        with self._lock:
            return self._start + timedelta(seconds=time.monotonic() - self._real0) + self._offset

    def today(self) -> date:
        return self.now().date()

    def advance(self, delta: timedelta) -> None:
        with self._lock:
            self._offset += delta

    def reset(self, start: datetime | None = None) -> None:
        with self._lock:
            self._start = start or datetime.now().replace(microsecond=0)
            self._real0 = time.monotonic()
            self._offset = timedelta()


class FakeClock(Clock):
    """Frozen clock for tests: time moves only when advance() is called."""

    def __init__(self, start: datetime) -> None:
        super().__init__(start)
        self._fixed = start

    def now(self) -> datetime:
        return self._fixed

    def advance(self, delta: timedelta) -> None:
        self._fixed += delta

    def reset(self, start: datetime | None = None) -> None:
        if start:
            self._fixed = start


def demo_start(demo_today: str) -> datetime:
    """10:00 on the demo date (or today), so a demo always opens in working hours."""
    day = date.fromisoformat(demo_today) if demo_today else date.today()
    return datetime(day.year, day.month, day.day, 10, 0, 0)
