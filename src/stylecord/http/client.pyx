from __future__ import annotations
from typing import Any

import httpx

from .._utils.config import LibraryInfo

from ..compatibility import aio
from ..compatibility.smart_collections import SmartCache

from ..managers.bucket_manager import BucketManager
from ..types.exponential_backoff import ExponentialBackoff
from ..exceptions import http_exceptions

from .response import Response
from .bucket import Bucket
from .route import Route


"""
CACHES ─
_lock_ttl_policy, _on_lock_deleted
"""
def _lock_ttl_policy(object lock):
    if getattr(lock, "locked", lambda: False)():
        return None
    return 300.0


cpdef void _on_lock_deleted(object key, object value, str reason):
    pass


#====================#
cdef class HTTPClient:
    cdef bint closed
    
    cdef str _token
    cdef object _bucket_manager
    
    cdef object _locks
    cdef dict _STATUS_EXCEPTIONS

    cdef object _client
    
    def __cinit__(self, str token, object bucket_manager):
        self.closed = False
        
        self._token = token
        self._bucket_manager = bucket_manager
        
        self._locks = SmartCache(
            maxsize=1024,
            default_ttl=300.0,
            type_rules = {
                aio.Lock: _lock_ttl_policy,
            },
            on_delete=_on_lock_deleted,
        )
        self._STATUS_EXCEPTIONS = {
            304: http_exceptions.NotModified,
            
            400: http_exceptions.BadRequest,
            401: http_exceptions.Unauthorized,
            403: http_exceptions.Forbidden,
            404: http_exceptions.NotFound,
            405: http_exceptions.MethodNotAllowed,
            429: http_exceptions.TooManyRequests,

            502: http_exceptions.GatewayUnavailable,
        }
        
        self._client = httpx.AsyncClient(
            headers={"Authorization": f"Bot {token}", "User-Agent": LibraryInfo.user_agent, "Content-Type": "application/json"},
            timeout=30.0,
            event_hooks={
                "request": [self.on_request],
                "response": [self.on_response]
            }
        )

    async def __aenter__(self) -> HTTPClient:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        await self.close()
        return False

    async def close(self, object reason = None):
        cdef object client = self._client
        if client is not None and not client.is_closed:
            try:
                await client.aclose()
            except Exception as e: 
                raise http_exceptions.HTTPException(
                    "Error closing HTTP connection."
                ) from e
            finally:
                await self._locks.aclear()
                self.closed = True

    """
    HTTPX HOOKS ─ 
    on_request, on_response
    """
    async def on_request(self, object req):
        pass

    async def on_response(self, object resp):
        pass
        #raise self._build_api_error(resp)
    
    """
    REQUEST ─
    request, _build_api_error, _parse_retry_after
    """
    async def request(
            self,
            object route,
            *, 
            bint passthrough_httpx_errors = False,
            int max_attempts = 5,
            **kwargs,
        ) -> Any:
        if self.closed:
            raise RuntimeError("HTTPClient is closed.")
        
        cdef bint use_follow_redirects = False
        cdef str bucket_key = route.bucket_key()
        cdef object bucket = await self._bucket_manager.get_bucket(route)
        
        cdef object lock = await self._locks.aget_lock(
            bucket_key,
            ttl=None,
            create=True,
        )
        cdef object backoff = ExponentialBackoff(
            base=0.5,
            max_delay=15.0,
            factor=2,
            jitter="full",
            max_attempts=max_attempts
        )


        async with lock:
            while True:
                r = None
                try:
                    async with bucket:
                        raw_response = await self._client.request(
                            route.method,
                            route.path,
                            follow_redirects=use_follow_redirects,
                            **kwargs
                        )
                        raw_response.__class__ = Response
                        r = raw_response
                
                except httpx.RequestError as exc:
                    try:
                        await backoff.sleep()
                    except RuntimeError as limit_exc:
                        if passthrough_httpx_errors:
                            raise exc from limit_exc
                        raise http_exceptions.HTTPException(
                            f"Network failure after {backoff.attempts}/{backoff.max_attempts} attempts on {route.path}."
                        ) from limit_exc
                    continue

                except TypeError as exc:
                    raise http_exceptions.HTTPException(
                        f"Failed to cast httpx.Response to Response for {route.path}."
                    ) from exc
        
                if r is None:
                    raise http_exceptions.HTTPException(
                        f"Empty response state after request on {route.path}."
                    )

                bucket.update_from_headers(r.headers)

                match r.status_code:
                    case 429:
                        retry_after = self._parse_retry_after(r)
                        await aio.sleep(retry_after)
                        continue

                    case s if s >= 300 and s < 400:
                        use_follow_redirects=True
                        continue

                    case s if s >= 500 and s < 600:
                        try:
                            await backoff.sleep()
                        except RuntimeError as limit_exc:
                            raise http_exceptions.HTTPException(
                                f"Persistent error {r.status_code} in {route.path}.",
                                status=r.status_code
                            ) from limit_exc
                        continue

                backoff.reset()

                if 200 <= r.status_code < 300:
                    #if r.status_code == 204 or not r.content:
                    #    return None
                    return r

                raise self._build_api_error(r)

    cpdef _build_api_error(self, object response):
        cdef int status = response.status_code
        cdef object code = None
        cdef object api_message = None
        cdef object payload = None

        try:
            data = response.dict
            payload = data
            if isinstance(data, dict):
                raw_code = data.get("code")
                if isinstance(raw_code, int):
                    code = raw_code
                
                raw_msg = data.get("message")
                if isinstance(raw_msg, str) and raw_msg:
                    api_message = raw_msg
        except Exception:
            text = response.text.strip()
            payload = text or None
            if text:
                api_message = text[:300]

        if status in self._STATUS_EXCEPTIONS:
            exc_cls = self._STATUS_EXCEPTIONS[status]
        elif status >= 500:
            exc_cls = http_exceptions.ServerError
        else:
            exc_cls = http_exceptions.HTTPException
    
        detail = api_message or "No details were provided in the body of the response."
        code_part = f" (code {code})" if code is not None else ""
        message = f"HTTP {status}{code_part}: {detail}"
    
        return exc_cls(message, status=status, code=code, payload=payload)
                    
    cpdef _parse_retry_after(self, object response, float default = 1.0):
        header_value = response.headers.get("Retry-After")
        if header_value is not None:
            try:
                return max(0.0, float(header_value))
            except ValueError:
                pass
    
        try:
            payload = response.json()
            if isinstance(payload, dict) and "retry_after" in payload:
                return max(0.0, float(payload["retry_after"]))
        except Exception:
            pass
    
        return default