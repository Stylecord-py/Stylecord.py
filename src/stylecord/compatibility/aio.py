import builtins, collections, contextvars, functools, logging, types
import time as _time

from .lazy import lazy, optional

asyncio = lazy("asyncio")
anyio = optional("anyio")
sniffio = optional("sniffio")

TimeoutError = builtins.TimeoutError

_scope = contextvars.ContextVar("stylecord_scope", default=None)
_loose_tasks = set()

#===| BACKEND |===#
def backend():
    if sniffio is None:
        return "asyncio"

    try:
        return sniffio.current_async_library()
    except sniffio.AsyncLibraryNotFoundError:
        return "asyncio"

def _use_anyio():
    name = backend()
    if name == "asyncio":
        return False

    if anyio is None:
        raise RuntimeError(f"The '{name}' backend requires the anyio package.")

    return True

def cancelled_exc_class():
    if _use_anyio():
        return anyio.get_cancelled_exc_class()

    return asyncio.CancelledError

#===| SYNC PRIMITIVES |===#
async def sleep(seconds):
    if _use_anyio():
        await anyio.sleep(seconds)
    else:
        await asyncio.sleep(seconds)

def current_time():
    if _use_anyio():
        return anyio.current_time()

    try:
        return asyncio.get_running_loop().time()
    except RuntimeError:
        return _time.monotonic()

class _AnyioEvent:
    def __init__(self):
        self._event = anyio.Event()

    def set(self):
        self._event.set()

    def is_set(self):
        return self._event.is_set()

    def clear(self):
        if self._event.is_set():
            self._event = anyio.Event()

    async def wait(self):
        await self._event.wait()

def Event():
    if _use_anyio():
        return _AnyioEvent()

    return asyncio.Event()

class Lock:
    __slots__ = ("_lock",)

    def __init__(self):
        self._lock = anyio.Lock() if _use_anyio() else asyncio.Lock()

    async def acquire(self):
        await self._lock.acquire()
        return True

    def release(self):
        self._lock.release()

    def locked(self):
        return self._lock.locked()

    async def __aenter__(self):
        await self.acquire()

    async def __aexit__(self, exc_type, exc, tb):
        self.release()

    def __repr__(self):
        return f"<Lock {'locked' if self.locked() else 'unlocked'}>"

def Semaphore(value):
    if _use_anyio():
        return anyio.Semaphore(value)

    return asyncio.Semaphore(value)

class Future:
    def __init__(self):
        self._event = Event()
        self._result = None

    def done(self):
        return self._event.is_set()

    def set_result(self, result):
        self._result = result
        self._event.set()

    async def wait(self):
        await self._event.wait()
        return self._result

    def __await__(self):
        return self.wait().__await__()

#===| QUEUE |===#
class QueueEmpty(Exception):
    """get_nowait() numa fila vazia."""

class QueueFull(Exception):
    """put_nowait() numa fila cheia."""

class QueueShutDown(Exception):
    """put/get numa fila encerrada com shutdown()."""

def _wake_next(waiters):
    while waiters:
        waiter = waiters.popleft()
        if not waiter.is_set():
            waiter.set()
            return

class Queue:
    """Fila async que funciona igual em asyncio e anyio (o anyio não tem Queue).

    Mesma API da asyncio.Queue: put/get, put_nowait/get_nowait, qsize/empty/full,
    task_done/join e shutdown. Feita em cima do Event() daqui, então segue o
    backend em uso. Para limitar o tempo de espera use wait_for(fila.get(), 5).
    """
    __class_getitem__ = classmethod(types.GenericAlias)

    def __init__(self, maxsize = 0):
        self._maxsize = maxsize
        self._getters = collections.deque()
        self._putters = collections.deque()
        self._unfinished = 0
        self._finished = Event()
        self._finished.set()
        self._shutdown = False
        self._init()

    # ganchos que as filas LIFO/prioridade sobrescrevem
    def _init(self):
        self._items = collections.deque()

    def _put(self, item):
        self._items.append(item)

    def _get(self):
        return self._items.popleft()

    def __repr__(self):
        return f"<{type(self).__name__} size={self.qsize()} maxsize={self._maxsize}>"

    @property
    def maxsize(self):
        return self._maxsize

    def qsize(self):
        return len(self._items)

    def empty(self):
        return not self._items

    def full(self):
        return self._maxsize > 0 and len(self._items) >= self._maxsize

    async def _wait_turn(self, waiters):
        waiter = Event()
        waiters.append(waiter)

        try:
            await waiter.wait()
        except BaseException:
            # cancelado: sai da lista e, se já tinha sido acordado, passa a vez adiante
            try:
                waiters.remove(waiter)
            except ValueError:
                pass

            if waiter.is_set():
                _wake_next(waiters)

            raise

    async def put(self, item):
        while self.full():
            if self._shutdown:
                raise QueueShutDown

            await self._wait_turn(self._putters)

        return self.put_nowait(item)

    def put_nowait(self, item):
        if self._shutdown:
            raise QueueShutDown

        if self.full():
            raise QueueFull

        self._put(item)
        self._unfinished += 1
        self._finished.clear()
        _wake_next(self._getters)

    async def get(self):
        while self.empty():
            if self._shutdown:
                raise QueueShutDown

            await self._wait_turn(self._getters)

        return self.get_nowait()

    def get_nowait(self):
        if self.empty():
            raise QueueShutDown if self._shutdown else QueueEmpty

        item = self._get()
        _wake_next(self._putters)
        return item

    def task_done(self):
        if self._unfinished <= 0:
            raise ValueError("task_done() called too many times")

        self._unfinished -= 1
        if self._unfinished == 0:
            self._finished.set()

    async def join(self):
        if self._unfinished > 0:
            await self._finished.wait()

    def shutdown(self, immediate = False):
        """Impede novos put(). Com immediate=True descarta o que ainda estava na fila."""
        self._shutdown = True

        if immediate:
            while self._items:
                self._get()
                self._unfinished -= 1

            if self._unfinished <= 0:
                self._unfinished = 0
                self._finished.set()

        for waiters in (self._getters, self._putters):
            while waiters:
                waiters.popleft().set()

class LifoQueue(Queue):
    """Último a entrar, primeiro a sair."""
    def _init(self):
        self._items = []

    def _get(self):
        return self._items.pop()

class PriorityQueue(Queue):
    """Sai sempre o menor item (use tuplas (prioridade, item))."""
    def _init(self):
        self._items = []

    def _put(self, item):
        import heapq
        heapq.heappush(self._items, item)

    def _get(self):
        import heapq
        return heapq.heappop(self._items)

#===| TIMEOUT |===#
class _AnyioTimeout:
    def __init__(self, seconds):
        self._scope = anyio.fail_after(seconds)

    async def __aenter__(self):
        return self._scope.__enter__()

    async def __aexit__(self, exc_type, exc, tb):
        return self._scope.__exit__(exc_type, exc, tb)

def timeout(seconds):
    if _use_anyio():
        return _AnyioTimeout(seconds)

    return asyncio.timeout(seconds)

_timeout = timeout

async def wait_for(awaitable, timeout):
    async with _timeout(timeout):
        return await awaitable

#===| TASKS |===#
class _AsyncioScope:
    def __init__(self):
        self._tasks = set()

    async def __aenter__(self):
        self._token = _scope.set(self)
        return self

    async def __aexit__(self, exc_type, exc, tb):
        _scope.reset(self._token)

        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()

        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

class _AnyioTask:
    def __init__(self):
        self._cancel_scope = anyio.CancelScope()
        self._done = anyio.Event()

    async def _run(self, coro):
        with self._cancel_scope:
            try:
                await coro
            except Exception:
                logging.exception("Unhandled error in spawned task.")
            finally:
                self._done.set()

    def cancel(self):
        self._cancel_scope.cancel()

    def done(self):
        return self._done.is_set()

    def __await__(self):
        return self._done.wait().__await__()

class _AnyioScope:
    async def __aenter__(self):
        self._group = anyio.create_task_group()
        await self._group.__aenter__()
        self._token = _scope.set(self)
        return self

    async def __aexit__(self, exc_type, exc, tb):
        _scope.reset(self._token)
        self._group.cancel_scope.cancel()
        return await self._group.__aexit__(exc_type, exc, tb)

    def spawn(self, coro):
        task = _AnyioTask()
        self._group.start_soon(task._run, coro)
        return task

def open_scope():
    if _use_anyio():
        return _AnyioScope()

    return _AsyncioScope()

def spawn(coro):
    """Runs coro in the background. It returns an object with cancel().

    Inside open_scope() the task belongs to the scope and is cancelled when it
    closes. Outside of it, asyncio creates a loose task; anyio/trio raise.
    """
    scope = _scope.get()
    if scope is not None:
        return scope.spawn(coro)

    if _use_anyio():
        coro.close()
        raise RuntimeError("aio.spawn only works inside aio.open_scope().")

    task = asyncio.create_task(coro)
    _loose_tasks.add(task)
    task.add_done_callback(_loose_tasks.discard)
    return task

async def gather(*coros, return_exceptions=False):
    if not _use_anyio():
        return await asyncio.gather(*coros, return_exceptions=return_exceptions)

    results = [None] * len(coros)

    async def _collect(index, coro):
        try:
            results[index] = await coro
        except Exception as exc:
            if not return_exceptions:
                raise

            results[index] = exc

    async with anyio.create_task_group() as group:
        for index, coro in enumerate(coros):
            group.start_soon(_collect, index, coro)

    return results

#===| THREADS / RUN |===#
async def to_thread(func, *args, **kwargs):
    if _use_anyio():
        return await anyio.to_thread.run_sync(functools.partial(func, *args, **kwargs))

    return await asyncio.to_thread(func, *args, **kwargs)

async def wait_future(future):
    if _use_anyio():
        return await anyio.to_thread.run_sync(future.result)

    return await asyncio.wrap_future(future)

def run(main, *args, backend="asyncio"):
    if backend == "asyncio":
        return asyncio.run(main(*args))

    if anyio is None:
        raise RuntimeError(f"The '{backend}' backend requires the anyio package.")

    return anyio.run(main, *args, backend=backend)

def _exception_handler(loop, context):
    if isinstance(context.get("exception"), type):
        context = {key: value for key, value in context.items() if key != "exception"}

    loop.default_exception_handler(context)

def fix_exception_handler():
    loop = asyncio.get_running_loop()

    if loop.get_exception_handler() is None:
        loop.set_exception_handler(_exception_handler)
