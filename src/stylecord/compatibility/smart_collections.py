from __future__ import annotations

import asyncio, heapq, inspect, logging, time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterator, MutableMapping
from typing import Generic, TypeVar

from . import aio, runner

K = TypeVar("K")
V = TypeVar("V")

DeleteReason = str  # "expired" | "evicted" | "deleted" | "cleared"
TTLRule = Callable[[V], float | None]
OnDeleteCallback = Callable[[K, V, DeleteReason], Awaitable[None] | None]


class SmartCache(MutableMapping[K, V], Generic[K, V]):
    """LRU + TTL cache for general objects and aio.Lock / asyncio.Lock instances."""

    __slots__ = (
        "_data",
        "_expiry_heap",
        "_lock",
        "_rules",
        "_seq",
        "default_factory",
        "default_ttl",
        "hits",
        "maxsize",
        "misses",
        "on_delete",
    )

    def __init__(
        self,
        maxsize: int | None = 1000,
        default_ttl: float | None = None,
        type_rules: dict[type, TTLRule[V] | float | None] | None = None,
        on_delete: OnDeleteCallback[K, V] | None = None,
        default_factory: Callable[[], V] | None = None,
        lock: object | None = None,
    ) -> None:
        self.maxsize = maxsize
        self.default_ttl = default_ttl
        self._rules: dict[type, TTLRule[V]] = {}
        self.on_delete = on_delete
        self.default_factory = default_factory
        self._lock = lock if lock is not None else aio.Lock()
        self._data: OrderedDict[K, tuple[float | None, V]] = OrderedDict()
        self._expiry_heap: list[tuple[float, int, K]] = []
        self._seq = 0
        self.hits = 0
        self.misses = 0

        if type_rules:
            for value_type, rule_or_ttl in type_rules.items():
                self.register_rule(value_type, rule_or_ttl)

        for lock_type in (aio.Lock, asyncio.Lock):
            if lock_type not in self._rules:
                self.register_rule(lock_type, None)

    @staticmethod
    def _is_lock_instance(value: object) -> bool:
        return isinstance(value, (aio.Lock, asyncio.Lock))

    @classmethod
    def _is_lock_in_use(cls, value: object) -> bool:
        if not cls._is_lock_instance(value):
            return False
        if value.locked():  # type: ignore[union-attr]
            return True
        inner = getattr(value, "_lock", value)
        waiters = getattr(inner, "_waiters", None)
        return bool(waiters)

    @staticmethod
    def _is_async_callable(func: object) -> bool:
        return inspect.iscoroutinefunction(func) or inspect.iscoroutinefunction(
            getattr(func, "__call__", None)
        )

    def register_rule(
        self,
        value_type: type,
        rule_or_ttl: TTLRule[V] | float | None,
    ) -> None:
        """Register either a conditional callable(value) -> ttl or a fixed TTL/None."""
        if callable(rule_or_ttl):
            self._rules[value_type] = rule_or_ttl
        else:
            fixed_ttl = rule_or_ttl
            self._rules[value_type] = lambda _value, ttl=fixed_ttl: ttl

    def unregister_rule(self, value_type: type) -> None:
        self._rules.pop(value_type, None)

    def resolve_ttl(self, value: V, override_ttl: float | None = None) -> float | None:
        if override_ttl is not None:
            return override_ttl

        exact_rule = self._rules.get(type(value))
        if exact_rule is not None:
            return exact_rule(value)

        for registered_type, registered_rule in self._rules.items():
            if isinstance(value, registered_type):
                return registered_rule(value)

        return self.default_ttl

    @staticmethod
    def _deadline(ttl: float | None, now: float) -> float | None:
        return None if ttl is None else now + ttl

    def _fire_delete(self, key: K, value: V, reason: DeleteReason) -> None:
        callback = self.on_delete
        if callback is None:
            return

        if self._is_async_callable(callback):
            try:
                runner.spawn_handler(callback, key, value, reason, mode="task")
            except RuntimeError:
                pass
            return

        try:
            callback(key, value, reason)
        except Exception:
            logging.exception(f"Error in on_delete callback for key {key!r}:")

    def _schedule_expiry(self, key: K, expires_at: float | None) -> None:
        if expires_at is not None:
            self._seq += 1
            heapq.heappush(self._expiry_heap, (expires_at, self._seq, key))

    def _remove(self, key: K, reason: DeleteReason) -> V:
        _, value = self._data.pop(key)
        self._fire_delete(key, value, reason)
        return value

    def _purge_expired(self, now: float) -> None:
        """Purge expired entries in heap order while keeping locks that are in use."""
        heap = self._expiry_heap
        data = self._data

        while heap:
            expires_at, _, key = heap[0]
            if expires_at > now:
                break

            heapq.heappop(heap)
            entry = data.get(key)
            if entry is None:
                continue

            current_expires_at, value = entry
            if current_expires_at is None or current_expires_at != expires_at:
                continue

            if self._is_lock_in_use(value):
                retry_at = now + 1.0
                data[key] = (retry_at, value)
                self._schedule_expiry(key, retry_at)
                continue

            self._remove(key, "expired")

    def _enforce_maxsize(self) -> None:
        """Evict LRU entries until size fits maxsize, skipping locks currently in use."""
        maxsize = self.maxsize
        if maxsize is None:
            return

        data = self._data
        checked = 0
        total = len(data)

        while len(data) > maxsize and checked < total:
            oldest_key, (_, value) = next(iter(data.items()))
            checked += 1

            if self._is_lock_in_use(value):
                data.move_to_end(oldest_key, last=True)
                continue

            data.pop(oldest_key)
            self._fire_delete(oldest_key, value, "evicted")

    def _store_entry(
        self,
        key: K,
        value: V,
        ttl: float | None,
        now: float,
        *,
        overwrite_lock: bool = False,
    ) -> None:
        self._purge_expired(now)
        data = self._data

        existing = data.get(key)
        if (
            existing is not None
            and self._is_lock_instance(existing[1])
            and not self._is_lock_instance(value)
            and not overwrite_lock
        ):
            raise RuntimeError(
                f"Cannot overwrite existing lock at key {key!r} with {type(value).__name__}."
            )

        if key in data:
            del data[key]

        resolved_ttl = self.resolve_ttl(value, ttl)
        deadline = self._deadline(resolved_ttl, now)
        data[key] = (deadline, value)
        self._schedule_expiry(key, deadline)
        self._enforce_maxsize()

    async def aset(
        self,
        key: K,
        value: V,
        ttl: float | None = None,
        *,
        overwrite_lock: bool = False,
    ) -> None:
        async with self._lock:  # type: ignore[attr-defined]
            self._store_entry(
                key,
                value,
                ttl,
                aio.current_time(),
                overwrite_lock=overwrite_lock,
            )

    async def apeek(self, key: K, default: V | None = None) -> V | None:
        """Return cached value without updating LRU order or hit/miss counters."""
        async with self._lock:  # type: ignore[attr-defined]
            now = aio.current_time()
            self._purge_expired(now)
            entry = self._data.get(key)
            return default if entry is None else entry[1]

    async def ahas(self, key: K) -> bool:
        """Check key presence without updating LRU order or hit/miss counters."""
        async with self._lock:  # type: ignore[attr-defined]
            now = aio.current_time()
            self._purge_expired(now)
            return key in self._data

    async def aget(self, key: K, default: V | None = None) -> V | None:
        async with self._lock:  # type: ignore[attr-defined]
            now = aio.current_time()
            self._purge_expired(now)
            entry = self._data.get(key)
            if entry is not None:
                self._data.move_to_end(key, last=True)
                self.hits += 1
                return entry[1]

            self.misses += 1
            if self.default_factory is not None:
                created = self.default_factory()
                self._store_entry(key, created, None, now)
                return created
            return default

    async def aget_lock(
        self,
        key: K,
        ttl: float | None = None,
        *,
        create: bool = True,
        fallback: object | None = None,
    ) -> object:
        """Retrieve a lock for key, or optionally create one or fall back explicitly."""
        async with self._lock:  # type: ignore[attr-defined]
            now = aio.current_time()
            self._purge_expired(now)
            entry = self._data.get(key)
            if entry is not None:
                if not self._is_lock_instance(entry[1]):
                    raise TypeError(
                        f"Key {key!r} holds {type(entry[1]).__name__}, not a lock."
                    )
                self._data.move_to_end(key, last=True)
                return entry[1]

            if not create:
                if fallback is not None:
                    return fallback
                raise KeyError(f"Lock {key!r} not found and create=False.")

            new_lock = aio.Lock()
            self._store_entry(key, new_lock, ttl, now)  # type: ignore[arg-type]
            return new_lock

    async def aget_or_set(
        self,
        key: K,
        loader: Callable[[], Awaitable[V] | V],
        ttl: float | None = None,
    ) -> V:
        """Return cached value on hit; otherwise compute/load, store, and return it."""
        async with self._lock:  # type: ignore[attr-defined]
            now = aio.current_time()
            self._purge_expired(now)
            entry = self._data.get(key)
            if entry is not None:
                self._data.move_to_end(key, last=True)
                self.hits += 1
                return entry[1]

            self.misses += 1
            loaded = loader()
            value = await loaded if inspect.isawaitable(loaded) else loaded
            self._store_entry(key, value, ttl, aio.current_time())  # type: ignore[arg-type]
            return value  # type: ignore[return-value]

    async def aupdate(
        self,
        key: K,
        updater: Callable[[V | None], V],
        ttl: float | None = None,
        *,
        overwrite_lock: bool = False,
    ) -> V:
        """Atomically compute and store a new value from the current entry under lock."""
        async with self._lock:  # type: ignore[attr-defined]
            now = aio.current_time()
            self._purge_expired(now)
            entry = self._data.get(key)
            current = None if entry is None else entry[1]
            new_value = updater(current)
            self._store_entry(
                key,
                new_value,
                ttl,
                now,
                overwrite_lock=overwrite_lock,
            )
            return new_value

    async def adelete(self, key: K) -> V:
        async with self._lock:  # type: ignore[attr-defined]
            now = aio.current_time()
            self._purge_expired(now)
            if key not in self._data:
                raise KeyError(key)
            return self._remove(key, "deleted")

    async def aclear(self) -> None:
        async with self._lock:  # type: ignore[attr-defined]
            keys = list(self._data.keys())
            self._expiry_heap.clear()
            for key in keys:
                self._remove(key, "cleared")

    def __setitem__(self, key: K, value: V) -> None:
        self._store_entry(key, value, None, time.monotonic())

    def __getitem__(self, key: K) -> V:
        now = time.monotonic()
        self._purge_expired(now)
        entry = self._data.get(key)
        if entry is not None:
            self._data.move_to_end(key, last=True)
            self.hits += 1
            return entry[1]

        self.misses += 1
        if self.default_factory is not None:
            created = self.default_factory()
            self._store_entry(key, created, None, now)
            return created
        raise KeyError(key)

    def __delitem__(self, key: K) -> None:
        now = time.monotonic()
        self._purge_expired(now)
        if key not in self._data:
            raise KeyError(key)
        self._remove(key, "deleted")

    def __iter__(self) -> Iterator[K]:
        now = time.monotonic()
        self._purge_expired(now)
        return iter(list(self._data.keys()))

    def __len__(self) -> int:
        now = time.monotonic()
        self._purge_expired(now)
        return len(self._data)


class SmartCounter(Generic[K]):
    """Async counter backed by SmartCache without automatic TTL expiration."""

    def __init__(
        self,
        maxsize: int | None = 5000,
        on_delete: OnDeleteCallback[K, int] | None = None,
        lock: object | None = None,
    ) -> None:
        self._cache: SmartCache[K, int] = SmartCache(
            maxsize=maxsize,
            default_ttl=None,
            on_delete=on_delete,
            lock=lock,
        )

    async def aget(self, key: K, default: int = 0) -> int:
        value = await self._cache.aget(key, default=None)
        return default if value is None else value

    async def aset(self, key: K, value: int) -> int:
        await self._cache.aset(key, value, ttl=None)
        return value

    async def ainc(
        self,
        key: K,
        amount: int = 1,
        *,
        initial: int = 0,
    ) -> int:
        """Atomically increment a counter; initializes from `initial` if missing."""
        def _apply(current: int | None) -> int:
            base = initial if current is None else current
            return base + amount

        return await self._cache.aupdate(key, _apply, ttl=None)

    async def adec(
        self,
        key: K,
        amount: int = 1,
        *,
        initial: int = 0,
        floor: int | None = None,
    ) -> int:
        """Atomically decrement a counter, optionally clamping at `floor`."""
        def _apply(current: int | None) -> int:
            base = initial if current is None else current
            updated = base - amount
            if floor is not None and updated < floor:
                return floor
            return updated

        return await self._cache.aupdate(key, _apply, ttl=None)

    async def ainc_if_below(
        self,
        key: K,
        limit: int,
        amount: int = 1,
        *,
        initial: int = 0,
    ) -> tuple[bool, int]:
        """Increment only if `current + amount <= limit`. Returns (allowed, value)."""
        state: list[object] = [False, 0]

        def _apply(current: int | None) -> int:
            base = initial if current is None else current
            candidate = base + amount
            if candidate > limit:
                state[0] = False
                state[1] = base
                return base
            state[0] = True
            state[1] = candidate
            return candidate

        await self._cache.aupdate(key, _apply, ttl=None)
        return bool(state[0]), int(state[1])  # type: ignore[arg-type]

    async def areset(self, key: K) -> int | None:
        if not await self._cache.ahas(key):
            return None
        return await self._cache.adelete(key)

    async def aclear(self) -> None:
        await self._cache.aclear()

    def register_rule(
        self,
        rule_or_ttl: Callable[[int], float | None] | float | None,
    ) -> None:
        self._cache.register_rule(int, rule_or_ttl)
