import asyncio
import time

import pytest

from stylecord._shareability import aio

@pytest.fixture(params=["asyncio", "anyio-on-asyncio", "trio"])
def run(request, monkeypatch):
    if request.param == "trio":
        trio = pytest.importorskip("trio")
        return lambda main: trio.run(main)

    if request.param == "anyio-on-asyncio":
        pytest.importorskip("anyio")
        monkeypatch.setattr(aio, "_use_anyio", lambda: True)

    return lambda main: asyncio.run(main())

def test_backend_outside_loop_is_asyncio():
    assert aio.backend() == "asyncio"

def test_backend_inside_asyncio_loop():
    async def main():
        return aio.backend()

    assert asyncio.run(main()) == "asyncio"

def test_sleep(run):
    async def main():
        start = time.perf_counter()
        await aio.sleep(0.05)
        return time.perf_counter() - start

    assert run(main) >= 0.045

def test_event_set_wait_clear(run):
    async def main():
        event = aio.Event()
        assert not event.is_set()

        async def setter():
            await aio.sleep(0.02)
            event.set()

        async with aio.open_scope():
            aio.spawn(setter())
            await aio.wait_for(event.wait(), timeout=1)

        assert event.is_set()
        event.clear()
        assert not event.is_set()

        with pytest.raises(aio.TimeoutError):
            await aio.wait_for(event.wait(), timeout=0.05)

    run(main)

def test_lock_serializes(run):
    async def main():
        lock = aio.Lock()
        inside = 0
        peak = 0

        async def worker():
            nonlocal inside, peak
            async with lock:
                inside += 1
                peak = max(peak, inside)
                await aio.sleep(0.01)
                inside -= 1

        await aio.gather(*[worker() for _ in range(5)])
        return peak

    assert run(main) == 1

def test_semaphore_limits_concurrency(run):
    async def main():
        semaphore = aio.Semaphore(2)
        inside = 0
        peak = 0

        async def worker():
            nonlocal inside, peak
            async with semaphore:
                inside += 1
                peak = max(peak, inside)
                await aio.sleep(0.01)
                inside -= 1

        await aio.gather(*[worker() for _ in range(6)])
        return peak

    assert run(main) == 2

def test_timeout_expires(run):
    async def main():
        with pytest.raises(aio.TimeoutError):
            async with aio.timeout(0.05):
                await aio.sleep(5)

    run(main)

def test_timeout_does_not_fire_when_fast(run):
    async def main():
        async with aio.timeout(1):
            await aio.sleep(0.01)
        return "ok"

    assert run(main) == "ok"

def test_future_result_and_timeout(run):
    async def main():
        future = aio.Future()
        assert not future.done()

        async def setter():
            await aio.sleep(0.02)
            future.set_result(42)

        async with aio.open_scope():
            aio.spawn(setter())
            result = await aio.wait_for(future, timeout=1)

        assert result == 42
        assert future.done()

        with pytest.raises(aio.TimeoutError):
            await aio.wait_for(aio.Future(), timeout=0.05)

    run(main)

def test_gather_keeps_order(run):
    async def work(value, delay):
        await aio.sleep(delay)
        return value

    async def main():
        return await aio.gather(work("a", 0.03), work("b", 0.01), work("c", 0.02))

    assert list(run(main)) == ["a", "b", "c"]

def test_gather_return_exceptions(run):
    async def ok():
        return 1

    async def bad():
        raise ValueError("bad")

    async def main():
        return await aio.gather(ok(), bad(), return_exceptions=True)

    first, second = run(main)

    assert first == 1
    assert isinstance(second, ValueError)

def test_gather_raises_on_error(run):
    async def ok():
        await aio.sleep(0.01)

    async def bad():
        raise ValueError("bad")

    async def main():
        await aio.gather(ok(), bad())

    with pytest.raises(Exception) as info:
        run(main)

    assert "bad" in repr(info.value) or any("bad" in repr(e) for e in getattr(info.value, "exceptions", []))

def test_spawn_runs_and_returns_cancellable_handle(run):
    async def main():
        done = aio.Event()
        reached = []

        async def quick():
            reached.append("quick")
            done.set()

        async def forever():
            try:
                await aio.sleep(30)
            finally:
                reached.append("forever-stopped")

        async with aio.open_scope():
            aio.spawn(quick())
            handle = aio.spawn(forever())
            await aio.wait_for(done.wait(), timeout=1)
            await aio.sleep(0.02)
            handle.cancel()
            await aio.sleep(0.02)

        return reached

    assert run(main) == ["quick", "forever-stopped"]

def test_scope_exit_cancels_running_tasks(run):
    async def main():
        stopped = []

        async def forever():
            try:
                await aio.sleep(30)
            finally:
                stopped.append(True)

        start = time.perf_counter()
        async with aio.open_scope():
            aio.spawn(forever())
            aio.spawn(forever())
            await aio.sleep(0.02)

        return stopped, time.perf_counter() - start

    stopped, elapsed = run(main)

    assert stopped == [True, True]
    assert elapsed < 2

def test_spawn_outside_scope_asyncio_creates_loose_task():
    async def noop():
        return "done"

    async def main():
        task = aio.spawn(noop())
        return await task

    assert asyncio.run(main()) == "done"

def test_spawn_outside_scope_anyio_raises(monkeypatch):
    pytest.importorskip("anyio")
    monkeypatch.setattr(aio, "_use_anyio", lambda: True)

    async def noop():
        return None

    async def main():
        aio.spawn(noop())

    with pytest.raises(RuntimeError, match="open_scope"):
        asyncio.run(main())

def test_forced_anyio_branch_is_really_used(monkeypatch):
    pytest.importorskip("anyio")
    monkeypatch.setattr(aio, "_use_anyio", lambda: True)

    async def main():
        async with aio.open_scope() as scope:
            return type(aio.Event()).__name__, type(scope).__name__

    assert asyncio.run(main()) == ("_AnyioEvent", "_AnyioScope")

def test_to_thread_and_wait_future(run):
    import concurrent.futures

    def blocking(value):
        time.sleep(0.02)
        return value * 2

    async def main():
        by_thread = await aio.to_thread(blocking, 21)

        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            by_future = await aio.wait_future(pool.submit(blocking, 4))

        return by_thread, by_future

    assert run(main) == (42, 8)

def test_cancelled_exc_class(run):
    async def main():
        return aio.cancelled_exc_class()

    exc = run(main)

    assert issubclass(exc, BaseException)

def test_run_asyncio():
    async def main(value):
        await aio.sleep(0.01)
        return value

    assert aio.run(main, 7) == 7

def test_run_trio():
    pytest.importorskip("trio")

    async def main(value):
        await aio.sleep(0.01)
        return aio.backend(), value

    assert aio.run(main, 7, backend="trio") == ("trio", 7)

def test_anyio_missing_with_non_asyncio_backend(monkeypatch):
    monkeypatch.setattr(aio, "anyio", None)
    monkeypatch.setattr(aio, "backend", lambda: "trio")

    with pytest.raises(RuntimeError, match="anyio"):
        aio.Event()

def test_works_without_sniffio_and_anyio(monkeypatch):
    monkeypatch.setattr(aio, "sniffio", None)
    monkeypatch.setattr(aio, "anyio", None)

    async def main():
        event = aio.Event()
        event.set()
        await aio.sleep(0)
        return aio.backend(), event.is_set()

    assert asyncio.run(main()) == ("asyncio", True)
