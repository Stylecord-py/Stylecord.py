import inspect
import logging
import os

from . import aio

MODES = ("task", "thread", "process")

_process_pool = None
_process_workers = None

def _error(msg):
    from ..errors.exceptions import StylecordException
    return StylecordException(msg)

def _is_async(func):
    return inspect.iscoroutinefunction(func) or inspect.iscoroutinefunction(getattr(func, "__call__", None))

def _check(func, mode):
    if mode not in MODES:
        raise _error(f"Invalid mode '{mode}'. Use 'task', 'thread' or 'process'.")

    is_async = _is_async(func)

    if mode == "task" and not is_async:
        raise _error("mode='task' requires an async function (async def).")

    if mode != "task" and is_async:
        raise _error(f"mode='{mode}' requires a regular function (def), not async def.")

def configure(*, process_workers = None):
    global _process_workers
    _process_workers = process_workers

def _get_process_pool():
    global _process_pool

    if _process_pool is None:
        # só o mode="process" precisa disso (~45ms de import)
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor

        workers = _process_workers or max((os.cpu_count() or 2) - 1, 1)
        _process_pool = ProcessPoolExecutor(
            max_workers=workers,
            mp_context=multiprocessing.get_context("spawn")
        )

    return _process_pool

async def run(func, *args, mode = "task", **kwargs):
    _check(func, mode)

    if mode == "task":
        return await func(*args, **kwargs)

    if mode == "thread":
        return await aio.to_thread(func, *args, **kwargs)

    return await aio.wait_future(_get_process_pool().submit(func, *args, **kwargs))

async def _guarded(func, args, kwargs, mode):
    name = getattr(func, "__name__", repr(func))

    try:
        return await run(func, *args, mode=mode, **kwargs)
    except aio.cancelled_exc_class():
        logging.debug(f"Task '{name}' canceled.")
        raise
    except Exception as exc:
        logging.exception(f"Error in '{name}':\n{exc}")

def spawn_handler(func, *args, mode = "task", **kwargs):
    return aio.spawn(_guarded(func, args, kwargs, mode))

def shutdown():
    global _process_pool

    if _process_pool is not None:
        _process_pool.shutdown(wait=False, cancel_futures=True)
        _process_pool = None
