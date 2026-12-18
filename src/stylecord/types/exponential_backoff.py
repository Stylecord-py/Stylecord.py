import random
from typing import Literal

from ..compatibility import aio

JitterMode = Literal["none", "half", "full"]

class ExponentialBackoff:
    def __init__(
        self,
        base: int | float = 0.5,
        max_delay: int | float = 30.0,
        factor: int | float = 2.0,
        jitter: JitterMode = "full",
        max_attempts: int | None = None,
    ):
        if base <= 0:
            raise ValueError("'base' must be greater than 0.") from None
        if max_delay < base:
            raise ValueError("'max_delay' must be greater than or equal to 'base'.") from None
        if factor < 1.0:
            raise ValueError("'factor' must be greater than or equal to 1.0.") from None
        if max_attempts is not None and max_attempts < 1:
            raise ValueError("'max_attempts' must be None or greater than or equal to 1.") from None

        self.base = float(base)
        self.max_delay = float(max_delay)
        self.factor = float(factor)
        self.jitter = jitter
        self.max_attempts = max_attempts
        self.attempts = 0

    def __repr__(self):
        return (
            f"<{type(self).__name__} "
            f"base={self.base} "
            f"max_delay={self.max_delay} "
            f"factor={self.factor} "
            f"jitter={self.jitter} "
            f"max_attempts={self.max_attempts} "
            f"attempts={self.attempts}>"
        )

    def reset(self):
        self.attempts = 0

    def next_delay(self) -> float:
        if self.max_attempts is not None and self.attempts >= self.max_attempts:
            raise RuntimeError(
                f"The limit of attempts ({self.attempts}/{self.max_attempts}) is reached on backoff."
            ) from None

        raw_delay = min(self.base * (self.factor ** self.attempts), self.max_delay)
        self.attempts += 1

        if self.jitter == "full":
            return random.uniform(0.0, raw_delay)
        if self.jitter == "half":
            half = raw_delay / 2
            return half + random.uniform(0.0, half)
        return raw_delay

    async def sleep(self) -> float:
        delay = self.next_delay()
        await aio.sleep(delay)
        return delay
            