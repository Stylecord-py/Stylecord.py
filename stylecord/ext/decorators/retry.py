import functools, logging, inspect
from typing import Type, Tuple

from ..._shareability import aio
from ...types.exponential_backoff import ExponentialBackoff

def retry(
    base_delay:float = 1.0,
    max_delay:float = 60.0,
    factor:float = 2.0,
    jitter:bool = True,
    max_attempts:int = 3,
	exceptions:Type[Exception] | Tuple[Type[Exception], ...] = Exception,
    fatal:Type[Exception] | Tuple[Type[Exception], ...] = ()
):
    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            backoff = ExponentialBackoff(
                base_delay=base_delay,
                max_delay=max_delay,
                factor=factor,
                jitter=jitter,
                max_attempts=max_attempts
            )
            
            while True:
                try:
                    result = func(*args, **kwargs)
                    if inspect.isawaitable(result):
                        return await result
                    return result
                except fatal:
                    raise
                except exceptions as e:
                    try:
                        delay = backoff.next_delay()
                    except RuntimeError:
                        logging.error(f"The maximum number of attempts on {func.__name__} has been exhausted.")
                        raise e from None

                    logging.warning(
                        f"Failed attempt {backoff.attempts}/{max_attempts} ({type(e).__name__}: {e}). "
						f"Retry in {delay:.2f}s..."
                    )
                    await aio.sleep(delay)

        return wrapper
    return decorator