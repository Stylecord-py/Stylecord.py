from __future__ import annotations

import asyncio
import math
import time
import pytest

from stylecord.compatibility import aio
from stylecord.compatibility.smart_collections import (
    DeleteReason,
    SmartCache,
    SmartCounter,
)


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    idx = min(len(sorted_values) - 1, max(0, math.ceil((pct / 100.0) * len(sorted_values)) - 1))
    return sorted_values[idx]


def _print_latency_report(label: str, latencies_sec: list[float], total_elapsed_sec: float) -> None:
    if not latencies_sec:
        return
    ordered = sorted(latencies_sec)
    ops = len(ordered)
    avg_ms = (sum(ordered) / ops) * 1000.0
    p50_ms = _percentile(ordered, 50.0) * 1000.0
    p95_ms = _percentile(ordered, 95.0) * 1000.0
    p99_ms = _percentile(ordered, 99.0) * 1000.0
    max_ms = ordered[-1] * 1000.0
    throughput = ops / total_elapsed_sec if total_elapsed_sec > 0 else 0.0

    print(
        f"\n[{label}]\n"
        f"  Results   : ops={ops:,} | total_time={total_elapsed_sec:.4f}s | throughput={throughput:,.0f} ops/s\n"
        f"  Delays    : avg={avg_ms:.4f}ms | p50={p50_ms:.4f}ms | p95={p95_ms:.4f}ms | p99={p99_ms:.4f}ms\n"
        f"  Maximums  : max_delay={max_ms:.4f}ms | peak_rate={throughput:,.0f} ops/s"
    )


# ---------------------------------------------------------------------------
# Lock Eviction & Contention Protection Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_evicts_unused_lock_when_maxsize_exceeded() -> None:
    evicted: list[tuple[object, object, DeleteReason]] = []

    async def on_delete(key: object, value: object, reason: DeleteReason) -> None:
        evicted.append((key, value, reason))

    cache: SmartCache[str, object] = SmartCache(maxsize=2, on_delete=on_delete)

    unused_lock = await cache.aget_lock("lock:unused")
    assert not unused_lock.locked()  # type: ignore[union-attr]

    await cache.aset("item:1", "value-1")
    await cache.aset("item:2", "value-2")
    await aio.sleep(0)

    print(
        f"\n[Evict Unused Lock] has_unused={await cache.ahas('lock:unused')} | "
        f"evicted_events={evicted} | len={len(cache)}"
    )

    assert not await cache.ahas("lock:unused")
    assert await cache.ahas("item:1")
    assert await cache.ahas("item:2")
    assert any(k == "lock:unused" and r == "evicted" for k, _, r in evicted)


@pytest.mark.asyncio
async def test_keeps_locked_lock_during_maxsize_eviction() -> None:
    cache: SmartCache[str, object] = SmartCache(maxsize=2)

    active_lock = await cache.aget_lock("lock:active")
    await cache.aset("item:1", "value-1")

    async with active_lock:  # type: ignore[attr-defined]
        assert active_lock.locked()  # type: ignore[union-attr]
        await cache.aset("item:2", "value-2")
        spared_while_locked = await cache.ahas("lock:active")
        assert spared_while_locked
        assert await cache.apeek("lock:active") is active_lock

    await cache.aset("item:3", "value-3")
    await cache.aset("item:4", "value-4")
    evicted_after_unlock = not await cache.ahas("lock:active")

    print(
        f"\n[Locked Lock Protection] spared_while_locked={spared_while_locked} | "
        f"evicted_after_unlock={evicted_after_unlock} | final_len={len(cache)}"
    )
    assert evicted_after_unlock


@pytest.mark.asyncio
async def test_keeps_lock_with_waiters_during_maxsize_eviction() -> None:
    cache: SmartCache[str, object] = SmartCache(maxsize=2)
    lock = await cache.aget_lock("lock:contended")

    holder_entered = aio.Event()
    release_holder = aio.Event()
    waiter_acquired = aio.Event()

    async def holder() -> None:
        async with lock:  # type: ignore[attr-defined]
            holder_entered.set()
            await release_holder.wait()

    async def waiter() -> None:
        async with lock:  # type: ignore[attr-defined]
            waiter_acquired.set()

    holder_task = asyncio.create_task(holder())
    await holder_entered.wait()

    waiter_task = asyncio.create_task(waiter())
    inner = getattr(lock, "_lock", lock)
    waiters_detected = False
    for _ in range(10):
        await aio.sleep(0)
        if getattr(inner, "_waiters", None):
            waiters_detected = True
            break

    await cache.aset("item:1", "value-1")
    await cache.aset("item:2", "value-2")

    kept_under_contention = await cache.ahas("lock:contended")
    assert kept_under_contention

    release_holder.set()
    await aio.gather(holder_task, waiter_task)

    print(
        f"\n[Contended Lock Protection] waiters_detected={waiters_detected} | "
        f"kept_under_contention={kept_under_contention} | waiter_acquired={waiter_acquired.is_set()}"
    )
    assert waiter_acquired.is_set()


# ---------------------------------------------------------------------------
# Speed Benchmarks (Throughput, Delays & Maximums)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_speed_benchmark_cache_read_write_evict() -> None:
    total_ops = 50_000
    cache: SmartCache[int, int] = SmartCache(maxsize=5_000, default_ttl=60.0)
    write_delays: list[float] = []

    t_start = time.perf_counter()
    for i in range(total_ops):
        op_t0 = time.perf_counter()
        await cache.aset(i, i * 2)
        write_delays.append(time.perf_counter() - op_t0)
    write_elapsed = time.perf_counter() - t_start

    _print_latency_report("SmartCache Write+Evict", write_delays, write_elapsed)

    read_delays: list[float] = []
    t_read_start = time.perf_counter()
    for i in range(total_ops - 5_000, total_ops):
        op_t0 = time.perf_counter()
        val = await cache.aget(i)
        read_delays.append(time.perf_counter() - op_t0)
        assert val == i * 2
    read_elapsed = time.perf_counter() - t_read_start

    _print_latency_report("SmartCache Hot Reads", read_delays, read_elapsed)
    print(f"  Cache Stats -> len={len(cache)} | hits={cache.hits} | misses={cache.misses}")

    assert len(cache) == 5_000
    assert cache.hits == 5_000
    assert (total_ops / write_elapsed) > 15_000


@pytest.mark.asyncio
async def test_speed_benchmark_counter_increments() -> None:
    total_ops = 40_000
    counter: SmartCounter[str] = SmartCounter(maxsize=1_000)
    delays: list[float] = []
    max_seen_value = 0

    t_start = time.perf_counter()
    for i in range(total_ops):
        key = f"key:{i % 250}"
        op_t0 = time.perf_counter()
        current = await counter.ainc(key)
        delays.append(time.perf_counter() - op_t0)
        if current > max_seen_value:
            max_seen_value = current
    elapsed = time.perf_counter() - t_start

    _print_latency_report("SmartCounter Atomic Inc", delays, elapsed)
    print(
        f"  Counter Max -> max_value_reached={max_seen_value} | "
        f"key:0={await counter.aget('key:0')} | cache_len={len(counter._cache)}"
    )

    assert await counter.aget("key:0") == total_ops // 250
    assert (total_ops / elapsed) > 10_000


# ---------------------------------------------------------------------------
# Maximum Stress & High-Concurrency Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_max_stress_concurrent_cache_storm() -> None:
    """200 concurrent workers hammering aset, aget, aupdate, aget_lock, and adelete."""
    workers = 200
    ops_per_worker = 250
    deleted_count = 0
    delete_misses = 0
    all_delays: list[float] = []

    def on_delete(_k: object, _v: object, _r: DeleteReason) -> None:
        nonlocal deleted_count
        deleted_count += 1

    cache: SmartCache[str, object] = SmartCache(
        maxsize=128,
        default_ttl=0.05,
        on_delete=on_delete,
    )

    async def worker(wid: int) -> None:
        nonlocal delete_misses
        local_delays: list[float] = []
        for step in range(ops_per_worker):
            key_idx = (wid * 7 + step) % 300
            key = f"k:{key_idx}"
            op = step % 5

            op_t0 = time.perf_counter()
            if op == 0:
                await cache.aset(key, f"v:{wid}:{step}", ttl=0.02 if step % 2 == 0 else None)
            elif op == 1:
                await cache.aget(key)
            elif op == 2:
                lock = await cache.aget_lock(f"lock:{key_idx % 32}", ttl=0.05)
                async with lock:  # type: ignore[attr-defined]
                    if step % 10 == 0:
                        await aio.sleep(0)
            elif op == 3:
                await cache.aupdate(
                    f"upd:{key_idx % 64}",
                    lambda cur: (cur + 1) if isinstance(cur, int) else 1,
                )
            else:
                try:
                    await cache.adelete(key)
                except KeyError:
                    delete_misses += 1
            local_delays.append(time.perf_counter() - op_t0)

        all_delays.extend(local_delays)

    t0 = time.perf_counter()
    await aio.gather(*(worker(w) for w in range(workers)))
    elapsed = time.perf_counter() - t0

    _print_latency_report(
        f"Max Stress Cache ({workers} workers x {ops_per_worker} ops)",
        all_delays,
        elapsed,
    )
    print(
        f"  Stress Results -> on_delete_fired={deleted_count:,} | delete_misses={delete_misses:,} | "
        f"hits={cache.hits:,} | misses={cache.misses:,} | pre_clear_len={len(cache)}"
    )

    await aio.sleep(0.08)
    await cache.aclear()
    assert len(cache) == 0


@pytest.mark.asyncio
async def test_max_stress_counter_atomicity_under_contention() -> None:
    """500 concurrent tasks incrementing, decrementing, and hitting caps on shared keys."""
    counter: SmartCounter[str] = SmartCounter(maxsize=50)
    tasks_count = 500
    increments_per_task = 40
    inc_delays: list[float] = []

    async def hammer_hot_key() -> None:
        for _ in range(increments_per_task):
            t_op = time.perf_counter()
            await counter.ainc("hot:global")
            inc_delays.append(time.perf_counter() - t_op)

    t0 = time.perf_counter()
    await aio.gather(*(hammer_hot_key() for _ in range(tasks_count)))
    hot_elapsed = time.perf_counter() - t0

    hot_val = await counter.aget("hot:global")
    _print_latency_report("Max Stress Counter (500 tasks hot:global)", inc_delays, hot_elapsed)
    print(f"  Hot Key Result -> value={hot_val:,} (expected {tasks_count * increments_per_task:,})")
    assert hot_val == tasks_count * increments_per_task

    limit = 1_500
    rejected_count = 0

    async def race_limited_key() -> int:
        nonlocal rejected_count
        local_allowed = 0
        for _ in range(10):
            ok, _ = await counter.ainc_if_below("hot:capped", limit=limit)
            if ok:
                local_allowed += 1
            else:
                rejected_count += 1
        return local_allowed

    t_cap0 = time.perf_counter()
    results = await aio.gather(*(race_limited_key() for _ in range(tasks_count)))
    cap_elapsed = time.perf_counter() - t_cap0
    allowed_total = sum(results)
    capped_val = await counter.aget("hot:capped")

    print(
        f"  Capped Key Result -> allowed={allowed_total:,} | rejected={rejected_count:,} | "
        f"max_value={capped_val:,} (limit={limit:,}) | elapsed={cap_elapsed:.4f}s"
    )
    assert allowed_total == limit
    assert capped_val == limit

    await counter.aset("hot:floor", 250)

    async def hammer_decrement() -> None:
        for _ in range(5):
            await counter.adec("hot:floor", amount=1, floor=0)

    t_dec0 = time.perf_counter()
    await aio.gather(*(hammer_decrement() for _ in range(tasks_count)))
    dec_elapsed = time.perf_counter() - t_dec0
    floor_val = await counter.aget("hot:floor")

    print(
        f"  Floor Key Result -> final_value={floor_val} (floor=0, total_dec_attempts={tasks_count * 5:,}) | "
        f"elapsed={dec_elapsed:.4f}s"
    )
    assert floor_val == 0
