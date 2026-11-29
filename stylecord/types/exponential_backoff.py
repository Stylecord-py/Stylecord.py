import random

class ExponentialBackoff:
    def __init__(
        self,
        base_delay: float = 1.0,
        max_delay: float = 60.0,
        factor: float = 2.0,
        jitter: bool = True,
        max_attempts: int | None = None
    ):
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.factor = factor
        self.jitter = jitter
        self.max_attempts = max_attempts
        self.attempts = 0

    def next_delay(self) -> float:
        if self.max_attempts is not None and self.attempts >= self.max_attempts:
            raise RuntimeError("Maximum number of reconnection attempts reached.") from None

        calculated_delay = self.base_delay * (self.factor ** self.attempts)
        delay = min(self.max_delay, calculated_delay)

        if self.jitter:
            delay = random.uniform(0, delay)

        self.attempts += 1
        return delay

    def reset(self):
        self.attempts = 0