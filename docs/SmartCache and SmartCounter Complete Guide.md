# `SmartCache` & `SmartCounter` — Complete Reference & Usage Guide

This module provides two async-safe, LRU-backed utilities built on top of `aio` and `runner`:

* **`SmartCache[K, V]`**: An **LRU + TTL cache** implementing `MutableMapping[K, V]` for general objects and `aio.Lock` / `asyncio.Lock` instances, with per-type TTL rules, lazy loading, atomic updates (`aupdate`), lock-use protection, and `on_delete` lifecycle hooks.
* **`SmartCounter[K]`**: An **async counter** backed by `SmartCache` with `default_ttl=None` (focused on continuous counts with bounded memory via `maxsize`), supporting atomic increments, decrements with floor clamping, conditional threshold increments, and resets.

---

## Table of Contents

1. [Core Architecture & Integration (`aio` & `runner`)](#1-core-architecture--integration-aio--runner)
2. [`SmartCache` Initialization & Configuration](#2-smartcache-initialization--configuration)
3. [`SmartCache` Asynchronous API (`a*` Methods)](#3-smartcache-asynchronous-api-a-methods)
4. [`SmartCache` Synchronous `MutableMapping` API](#4-smartcache-synchronous-mutablemapping-api)
5. [Lock Management & Protection (`aio.Lock` / `asyncio.Lock`)](#5-lock-management--protection-aiolock--asynciolock)
6. [Custom TTL Rules (`type_rules` & `register_rule`)](#6-custom-ttl-rules-type_rules--register_rule)
7. [Lazy Loading with `loader` (`aget_or_set`) & Atomic Mutations (`aupdate`)](#7-lazy-loading-with-loader-aget_or_set--atomic-mutations-aupdate)
8. [Removal Lifecycle Hooks (`on_delete`)](#8-removal-lifecycle-hooks-on_delete)
9. [`SmartCounter` Reference & Usage](#9-smartcounter-reference--usage)
10. [Observability & Best Practices](#10-observability--best-practices)

---

## 1. Core Architecture & Integration (`aio` & `runner`)

* **Decoupled LRU & TTL:**
  * **LRU Ordering:** Maintained via `collections.OrderedDict`. Reading (`aget`, `__getitem__`), updating (`aupdate`), or retrieving a lock (`aget_lock`) promotes the key to the most-recently-used position. Non-intrusive checks (`apeek`, `ahas`) do **not** alter LRU order.
  * **Lazy Heap Expiration:** Expirations are tracked in a min-heap (`heapq`) of `(expires_at, seq, key)`. In `async` methods, time is read via `aio.current_time()`; in synchronous `MutableMapping` methods, `time.monotonic()` is used. Expired entries are purged lazily on cache operations.
* **Concurrency Control:** All `a*` methods serialize internal mutations using `self._lock` (an `aio.Lock` by default).
* **Task Dispatching via `runner`:** Async `on_delete` callbacks are dispatched via `runner.spawn_handler(callback, key, value, reason, mode="task")`, gaining `runner`'s guarded error logging and task handling.

---

## 2. `SmartCache` Initialization & Configuration

```python
from stylecord.compatibility.smart_cache import SmartCache

cache: SmartCache[str, object] = SmartCache(
    maxsize=1000,
    default_ttl=60.0,
    type_rules=None,
    on_delete=None,
    default_factory=None,
    lock=None,
)
```

### Constructor Parameters

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `maxsize` | `int \| None` | `1000` | Maximum number of items retained before LRU eviction runs. `None` disables size-based eviction. |
| `default_ttl` | `float \| None` | `None` | Fallback Time-To-Live (in seconds) when no explicit `ttl` or matching type rule applies. `None` means no time expiration. |
| `type_rules` | `dict[type, TTLRule[V] \| float \| None] \| None` | `None` | Mapping of types to fixed TTL floats, `None`, or callables `Callable[[V], float \| None]`. |
| `on_delete` | `Callable[[K, V, DeleteReason], Awaitable[None] \| None] \| None` | `None` | Sync or async callback invoked on entry removal (`"expired"`, `"evicted"`, `"deleted"`, `"cleared"`). |
| `default_factory` | `Callable[[], V] \| None` | `None` | Optional zero-arg factory used by `aget` and `__getitem__` when a key is missing. |
| `lock` | `object \| None` | `None` | Optional external lock (such as `aio.Lock()`) used to synchronize `a*` operations. |

> **Default Lock Rule:** `aio.Lock` and `asyncio.Lock` automatically receive a `None` TTL rule unless overridden, so locks do not expire by time while idle.

---

## 3. `SmartCache` Asynchronous API (`a*` Methods)

### `await cache.aset(key, value, ttl=None, *, overwrite_lock=False)`
Stores or updates `key` with `value`, resolves TTL, promotes `key` in LRU, and enforces `maxsize`. Raises `RuntimeError` if overwriting an existing lock with a non-lock without `overwrite_lock=True`.

### `await cache.aget(key, default=None)`
Retrieves the value for `key`. Updates LRU and increments `hits` on hit; increments `misses` on miss and uses `default_factory` if configured, otherwise returns `default`.

### `await cache.aget_or_set(key, loader, ttl=None)`
Returns the cached value if present; otherwise invokes `loader()` (sync or async), stores the result with resolved TTL, and returns it.

### `await cache.aupdate(key, updater, ttl=None, *, overwrite_lock=False)`
Atomically reads the current entry (`V | None`) under `self._lock`, calls `updater(current)` to compute the new value, stores it via `_store_entry`, and returns the new value.

### `await cache.aget_lock(key, ttl=None, *, create=True, fallback=None)`
Retrieves an existing `aio.Lock` / `asyncio.Lock` for `key`, or creates a new `aio.Lock()` when `create=True`. When `create=False`, returns `fallback` if provided or raises `KeyError`. Raises `TypeError` if `key` holds a non-lock.

### `await cache.apeek(key, default=None)`
Returns the cached value (or `default`) **without** altering LRU order or `hits`/`misses`.

### `await cache.ahas(key)`
Returns `True` if `key` exists and is not expired, or `False` otherwise, **without** altering LRU order or `hits`/`misses`.

### `await cache.adelete(key)`
Removes `key`, fires `on_delete` with `"deleted"`, and returns the removed value. Raises `KeyError` if missing.

### `await cache.aclear()`
Clears all entries and the expiry heap, firing `on_delete` with `"cleared"` for each removed entry.

---

## 4. `SmartCache` Synchronous `MutableMapping` API

`SmartCache` implements `MutableMapping[K, V]`:

* `cache[key] = value` — Synchronous insertion using `time.monotonic()`.
* `cache[key]` — Synchronous lookup (updates LRU and `hits`/`misses`; uses `default_factory` or raises `KeyError`).
* `del cache[key]` — Synchronous removal (fires `on_delete` with `"deleted"`; raises `KeyError` if missing).
* `key in cache` — Membership check after purging expired entries.
* `len(cache)` — Count of non-expired entries.
* `iter(cache)` — Snapshot iterator over non-expired keys in LRU order.

> **Note:** Prefer `a*` methods inside `async def` code so `self._lock` serializes concurrent operations.

---

## 5. Lock Management & Protection (`aio.Lock` / `asyncio.Lock`)

`SmartCache` protects locks that are currently in use:

* **Active Check (`_is_lock_in_use`):** Checks `lock.locked()` and any pending waiters (`_waiters` on the underlying lock when present).
* **Eviction Protection:** During `_enforce_maxsize`, an in-use lock is moved to the most-recently-used end and skipped rather than evicted.
* **Expiration Protection:** During `_purge_expired`, an in-use lock that reaches its deadline has its expiry postponed by `+1.0s` and re-queued until idle.
* **Overwrite Guard:** `aset` and `aupdate` reject overwriting an existing lock with a non-lock unless `overwrite_lock=True`.

---

## 6. Custom TTL Rules (`type_rules` & `register_rule`)

TTL resolution checks in order:
1. Explicit `ttl` argument passed to the method
2. Exact type match in `type_rules` (`type(value)`)
3. Superclass / `isinstance` match in `type_rules`
4. `default_ttl`

```python
import discord
from stylecord.compatibility.smart_cache import SmartCache

def member_ttl(member: discord.Member) -> float | None:
    return 900.0 if member.bot else 120.0

cache = SmartCache(
    maxsize=2000,
    default_ttl=60.0,
    type_rules={
        discord.Guild: 600.0,
        discord.Member: member_ttl,
    },
)

cache.register_rule(discord.Role, 300.0)
cache.unregister_rule(discord.Role)
```

---

## 7. Lazy Loading with `loader` (`aget_or_set`) & Atomic Mutations (`aupdate`)

### `aget_or_set`
```python
async def load_settings(guild_id: int) -> dict[str, object]:
    return {"prefix": "!", "guild_id": guild_id}

settings = await cache.aget_or_set(
    f"settings:{guild.id}",
    loader=lambda: load_settings(guild.id),
    ttl=300.0,
)
```

### `aupdate`
```python
async def append_unique_tag(key: str, tag: str) -> list[str]:
    def _updater(current: object) -> list[str]:
        items = list(current) if isinstance(current, list) else []
        if tag not in items:
            items.append(tag)
        return items

    return await cache.aupdate(key, _updater, ttl=300.0)  # type: ignore[return-value]
```

Keep `updater` fast and synchronous (no `await`), as it executes while `self._lock` is held.

---

## 8. Removal Lifecycle Hooks (`on_delete`)

`on_delete` receives `(key, value, reason)` where `reason` is one of:
* `"expired"` — Purged after passing its TTL deadline.
* `"evicted"` — Removed because `len(cache)` exceeded `maxsize`.
* `"deleted"` — Removed via `adelete` or `del cache[key]`.
* `"cleared"` — Removed via `aclear`.

```python
async def handle_delete(key: str, value: object, reason: str) -> None:
    print(f"Removed {key!r} due to {reason}")

cache = SmartCache(maxsize=500, default_ttl=30.0, on_delete=handle_delete)
```

Async callbacks are scheduled via `runner.spawn_handler(..., mode="task")`; synchronous callbacks run directly and log exceptions if raised.

---

## 9. `SmartCounter` Reference & Usage

`SmartCounter[K]` is designed for **continuous counts without automatic TTL expiration** (`default_ttl=None`), relying on `maxsize` and LRU eviction to bound memory.

```python
from stylecord.compatibility.smart_cache import SmartCounter

counter: SmartCounter[str] = SmartCounter(maxsize=5000)

# Increment (default amount=1, initial=0)
messages = await counter.ainc(f"msg:{guild.id}:{user.id}")

# Decrement with a lower bound (floor)
slots = await counter.adec(f"slots:{event_id}", amount=1, initial=10, floor=0)

# Increment only if `current + amount <= limit`
allowed, current = await counter.ainc_if_below(f"burst:{user.id}", limit=5, amount=1)

# Read current value (returns `default` if absent)
total = await counter.aget(f"msg:{guild.id}:{user.id}", default=0)

# Set an explicit value
await counter.aset(f"msg:{guild.id}:{user.id}", 100)

# Reset a single key (returns previous value or None if absent)
prev = await counter.areset(f"msg:{guild.id}:{user.id}")

# Clear all counters
await counter.aclear()
```

### `SmartCounter` Methods

| Method | Behavior |
| :--- | :--- |
| `aget(key, default=0)` | Returns stored `int` count or `default` when missing. |
| `aset(key, value)` | Sets `key` to `value` and returns `value`. |
| `ainc(key, amount=1, *, initial=0)` | Atomically increments `key` (`initial` if missing) via `SmartCache.aupdate`. |
| `adec(key, amount=1, *, initial=0, floor=None)` | Atomically decrements `key` (`initial` if missing), clamping at `floor` if provided. |
| `ainc_if_below(key, limit, amount=1, *, initial=0)` | Increments only if `current + amount <= limit`; returns `(allowed, resulting_or_current_value)`. |
| `areset(key)` | Deletes `key` if present and returns its prior value, or `None` if absent. |
| `aclear()` | Clears all counter entries. |
| `register_rule(rule_or_ttl)` | Registers a custom rule for `int` values on the underlying `SmartCache`. |

---

## 10. Observability & Best Practices

* **Metrics:** Inspect `cache.hits` and `cache.misses` to monitor cache effectiveness.
* **Namespace Keys:** Separate lock keys, data keys, and counter keys (e.g., `"lock:..."`, `"data:..."`, `"cnt:..."`) to avoid unintended collisions.
* **Avoid Re-entrant Cache Mutations in Hooks:** Do not call `aset`, `aclear`, or `adelete` on the same cache inside a synchronous `on_delete` callback while `self._lock` is held.