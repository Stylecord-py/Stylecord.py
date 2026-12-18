import random
from collections.abc import Mapping
from dataclasses import dataclass, field

from .route import Route
from ..compatibility import aio

@dataclass(slots=True)
class Bucket:
    route: Route
    key: str = field(init=False)
    limit: int = 1
    remaining: int = 1
    reset_after: float = 0.0
    reset_at: float = 0.0
    margin: float = field(init=False)
    bucket_hash: str | None = None
    _lock: aio.Lock = field(default_factory=aio.Lock, repr=False)
    
    def __post_init__(self):
        self.margin = random.uniform(0.1, 1.0)
        self.key = self.route.bucket_key

    async def __aenter__(self):
        await self.acquire()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False
    
    async def acquire(self):
        async with self._lock:
            now = aio.current_time()
    
            if self.remaining <= 0 and now < self.reset_at:
                wait_time = (self.reset_at - now) + self.margin
                await aio.sleep(wait_time)
                now = aio.current_time()
    
            elif now >= self.reset_at and self.remaining <= 0:
                self.remaining = self.limit
    
            elif self.remaining > 0:
                self.remaining -= 1

    def update_from_headers(self, headers: Mapping[str, str]):
        now = aio.current_time()

        bucket_header = headers.get("X-RateLimit-Bucket")
        if bucket_header:
            self.bucket_hash = bucket_header

        limit_header = headers.get("X-RateLimit-Limit")
        remaining_header = headers.get("X-RateLimit-Remaining")
        reset_after_header = headers.get("X-RateLimit-Reset-After")

        if limit_header is not None:
            self.limit = int(limit_header)

        if remaining_header is not None:
            self.remaining = int(remaining_header)

        if reset_after_header is not None:
            self.reset_after = float(reset_after_header)
            self.reset_at = now + self.reset_after

    def apply_retry_after(self, retry_after: float):
        now = aio.current_time()
        self.remaining = 0
        self.reset_after = retry_after
        self.reset_at = now + retry_after + self.margin
            