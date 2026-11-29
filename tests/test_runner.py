import asyncio
import logging
import os
import time

import pytest

import _workers
from stylecord._shareability import aio, runner
from stylecord.errors.exceptions import StylecordException

@pytest.fixture(autouse=True)
def _close_pools():
    yield
    runner.configure(process_workers=None)
    runner.shutdown()

async def ticker(stop, gaps, interval = 0.02):
    last = time.perf_counter()
    while not stop.is_set():
        await aio.sleep(interval)
        now = time.perf_counter()
        gaps.append(now - last)
        last = now

def test_task_mode_returns_result():
    async def work(a, b = 0):
        return a + b

    async def main():
        return await runner.run(work, 1, b=2)

    assert asyncio.run(main()) == 3

def test_thread_mode_returns_result():
    def work(a, b = 0):
        return a + b

    async def main():
        return await runner.run(work, 1, b=2, mode="thread")

    assert asyncio.run(main()) == 3

def test_process_mode_returns_result_from_another_process():
    async def main():
        return await runner.run(_workers.get_pid, mode="process")

    assert asyncio.run(main()) != os.getpid()

@pytest.mark.parametrize("mode, func_kind", [("task", "sync"), ("thread", "async"), ("process", "async")])
def test_wrong_function_type_raises_stylecord_exception(mode, func_kind):
    async def async_func():
        return 1

    def sync_func():
        return 1

    func = sync_func if func_kind == "sync" else async_func

    async def main():
        await runner.run(func, mode=mode)

    with pytest.raises(StylecordException):
        asyncio.run(main())

def test_invalid_mode_raises_stylecord_exception():
    async def work():
        return 1

    async def main():
        await runner.run(work, mode="gpu")

    with pytest.raises(StylecordException):
        asyncio.run(main())

def test_slow_thread_handler_does_not_delay_heartbeat():
    def slow():
        time.sleep(1)
        return "done"

    async def main():
        gaps = []
        stop = aio.Event()

        async with aio.open_scope():
            aio.spawn(ticker(stop, gaps))
            result = await runner.run(slow, mode="thread")
            stop.set()
            await aio.sleep(0.05)

        return result, gaps

    result, gaps = asyncio.run(main())

    assert result == "done"
    assert len(gaps) > 20
    assert max(gaps) < 0.15

def test_slow_blocking_task_handler_does_delay_heartbeat():
    async def blocking():
        time.sleep(0.5)

    async def main():
        gaps = []
        stop = aio.Event()

        async with aio.open_scope():
            aio.spawn(ticker(stop, gaps))
            await aio.sleep(0.1)
            await runner.run(blocking, mode="task")
            await aio.sleep(0.05)
            stop.set()
            await aio.sleep(0.05)

        return gaps

    assert max(asyncio.run(main())) >= 0.4

def test_process_handler_does_not_delay_heartbeat():
    async def main():
        gaps = []
        stop = aio.Event()

        async with aio.open_scope():
            aio.spawn(ticker(stop, gaps))
            await aio.sleep(0.1)
            pid = await runner.run(_workers.busy_pid, 3000000, mode="process")
            stop.set()
            await aio.sleep(0.05)

        return pid, gaps

    pid, gaps = asyncio.run(main())

    assert pid != os.getpid()
    assert max(gaps) < 0.15

def test_process_mode_uses_several_processes():
    runner.configure(process_workers=2)

    async def main():
        return await aio.gather(*[runner.run(_workers.busy_pid, 500000, mode="process") for _ in range(6)])

    pids = set(asyncio.run(main()))

    assert os.getpid() not in pids
    assert len(pids) >= 2

def test_exception_in_handler_does_not_break_the_loop(caplog):
    async def failing():
        raise ValueError("handler exploded")

    async def main():
        gaps = []
        stop = aio.Event()

        async with aio.open_scope():
            aio.spawn(ticker(stop, gaps))
            runner.spawn_handler(failing)
            await aio.sleep(0.2)
            stop.set()
            await aio.sleep(0.05)

        return gaps

    with caplog.at_level(logging.ERROR):
        gaps = asyncio.run(main())

    assert len(gaps) >= 5
    assert any("Error in 'failing'" in record.getMessage() for record in caplog.records)

@pytest.mark.parametrize("mode", ["thread", "process"])
def test_exception_in_sync_handler_is_logged(caplog, mode):
    async def main():
        async with aio.open_scope():
            runner.spawn_handler(_workers.boom, mode=mode)
            await aio.sleep(1 if mode == "process" else 0.2)

    with caplog.at_level(logging.ERROR):
        asyncio.run(main())

    assert any("Error in 'boom'" in record.getMessage() for record in caplog.records)

def test_wrong_type_in_spawn_handler_is_logged_not_raised(caplog):
    def sync_func():
        return 1

    async def main():
        async with aio.open_scope():
            runner.spawn_handler(sync_func, mode="task")
            await aio.sleep(0.1)

    with caplog.at_level(logging.ERROR):
        asyncio.run(main())

    assert any("requires an async function" in record.getMessage() for record in caplog.records)

def test_shutdown_is_idempotent():
    runner.shutdown()
    runner.shutdown()

def test_task_mode_accepts_callable_object_with_async_call():
    class Handler:
        async def __call__(self, value):
            return value + 1

    async def main():
        return await runner.run(Handler(), 1)

    assert asyncio.run(main()) == 2
