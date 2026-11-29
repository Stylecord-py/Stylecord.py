import logging, httpx, time, os, mimetypes
from urllib.parse import quote

from .._shareability import aio, jsonlib
from ..errors import discord_errors, errors
from ..errors.exceptions import DiscordException

from .protocol import Header
from .fetcher import Fetcher
from .response import Response

from ..types.exponential_backoff import ExponentialBackoff

"""
📖 Salmo 46: Deus é o nosso Refúgio e Fortaleza

Este salmo é um hino de extrema confiança e coragem diante das crises e do caos do mundo. Ele inspirou o famoso hino "Castelo Forte é o Nosso Deus", escrito por Martinho Lutero durante a Reforma Protestante.
"""
cdef class HttpxService:
    cdef public object async_client
    cdef public object client
    
    def __init__(self):
        cdef dict async_httpx_hook = {
            "request": [self.async_log_request],
            "response": [self.async_log_response],
            "error": [self.async_log_error]
        }
        cdef dict httpx_hook = {
            "request": [self.log_request],
            "response": [self.log_response],
            "error": [self.log_error]
        }

        self.async_client = httpx.AsyncClient(event_hooks=async_httpx_hook)
        self.client = httpx.Client(event_hooks=httpx_hook)

    #===| ASYNC |===#
    async def async_log_request(self, req):
        self.log_request(req)

    async def async_log_response(self, resp):
        self.log_response(resp)

    async def async_log_error(self, exc):
        self.log_error(exc)

    #===| SYNC |===#
    def log_request(self, req):
        pass

    def log_response(self, resp):
        match resp.status_code:
            case 404:
                raise discord_errors.NotFound("Not found.")

            case 403:
                raise discord_errors.Forbidden("Unknown or without permission.")

    def log_error(self, exc):
        if isinstance(exc, httpx.ReadError):
            return
        else:
            logging.error(exc)
        
    #===| OUTHERS |===#
    def __repr__(self):
        return "You shouldn't be here 😕. Yes, this is an easter egg!"

"""
📖 Salmo 121: O Protetor de Israel

Este é um dos salmos mais bonitos e reconfortantes da Bíblia, classificado como um "Cântico de Romagem" (ou Cântico dos Degraus), que os peregrinos cantavam enquanto subiam as montanhas em direção a Jerusalém.
"""
cdef class DiscordRESTClient(HttpxService):
    cdef public object _intents
    cdef public object _manager
    cdef public dict _headers
    cdef public dict _json_headers
    cdef public dict _index
    cdef public object fetch

    cdef public dict _locks
    cdef public dict _reset_at
    cdef public double _global_until
    
    cdef public str rest_api

    def __init__(self, str token, intents):
        from .._utils.manager import StateManager
        super().__init__()
        
        self._headers = Header(token).authorization
        self._json_headers = {**self._headers, "Content-Type": "application/json"}
        self._intents = intents
        self._manager = StateManager(intents)
        self._manager.restapi = self
        self._index = {}
        self.fetch = Fetcher(self)

        self._locks = {}
        self._reset_at = {}
        self._global_until = 0.0
        
        self.rest_api = "https://discord.com/api/v10"
        
    #===| RESQUEST ===#
    cpdef _route_key(self, str path):
        parts = path.split("/")
        return "/".join(parts[:3] + ["{id}" if p.isdigit() else p for p in parts[3:]])

    cpdef _multipart(self, object payload, object files):
        cdef dict parts = {}
        cdef list attachments = []
        cdef dict body = dict(payload or {})
        cdef object ctype

        for index, file in enumerate(files):
            ctype = None

            if isinstance(file, (str, os.PathLike)):
                name = os.path.basename(file)
                with open(file, "rb") as f:
                    content = f.read()
            else:
                name, content, *rest = file
                ctype = rest[0] if rest else None

                if hasattr(content, "read"):
                    content = content.read()

            ctype = ctype or mimetypes.guess_type(name)[0] or "application/octet-stream"

            parts[f"files[{index}]"] = (name, content, ctype)
            attachments.append({"id": index, "filename": name})

        body["attachments"] = attachments

        return {"payload_json": jsonlib.dumps(body).decode()}, parts

    async def request(self, str path, dict params = None, object payload = None, object files = None, dict headers = None, str method = None):
        path = f"/{path}" if not path.startswith("/") else path
        
        cdef str route = self._route_key(path)
        cdef str url = f"{self.rest_api}{path}"
        cdef object lock = self._locks.get(route)
        cdef double wait, retry, now
        cdef int attempt
        cdef bint safe
        cdef dict options
        cdef object r, body, delay
        cdef object backoff = ExponentialBackoff(base_delay=1, max_delay=30, max_attempts=10)

        if method is None:
            method = "GET" if payload is None and not files else "POST"

        safe = method != "POST"

        if files:
            form, parts = self._multipart(payload, files)
            options = {"headers": self._headers, "data": form, "files": parts, "timeout": httpx.Timeout(30.0, write=120.0)}
        elif payload is None:
            options = {"headers": self._headers, "params": params}
        else:
            options = {"headers": self._json_headers, "content": jsonlib.dumps(payload)}

        if headers:
            options["headers"] = {**options["headers"], **headers}

        if lock is None:
            lock = self._locks[route] = aio.Lock()

        async with lock:
            for attempt in range(5):
                now = time.time()
                wait = max(self._reset_at.get(route, 0.0), self._global_until) - now
                if wait > 0:
                    await aio.sleep(wait)
                
                try:
                    r = await self.async_client.request(method, url, **options)
                    r.__class__ = Response # r.dict() decodifica com orjson

                except (httpx.ConnectError, httpx.ConnectTimeout, httpx.WriteTimeout) as e:
                    delay = self._backoff(backoff, e)
                    await aio.sleep(delay)
                    continue

                except httpx.TransportError as e:
                    if not safe:
                        raise

                    delay = self._backoff(backoff, e)
                    await aio.sleep(delay)
                    continue

                if r.status_code in (500, 502, 503, 504) and safe:
                    try:
                        delay = backoff.next_delay()
                    except RuntimeError:
                        return r

                    logging.warning(f"Discord answered {r.status_code} on {route}. Retry in {delay:.2f}s...")
                    await aio.sleep(delay)
                    continue

                if r.headers.get("X-RateLimit-Remaining") == "0":
                    self._reset_at[route] = time.time() + float(r.headers.get("X-RateLimit-Reset-After", 0))

                if r.status_code != 429:
                    return r

                try:
                    body = r.dict() or {}
                except ValueError:
                    body = {}

                retry = float(body.get("retry_after", r.headers.get("Retry-After", 1)))

                if body.get("global"):
                    self._global_until = time.time() + retry
                else:
                    self._reset_at[route] = time.time() + retry

        raise discord_errors.TooManyRequests("Timeout reached, too many requests.")

    def _backoff(self, object backoff, object error):
        try:
            delay = backoff.next_delay()
        except RuntimeError:
            logging.error(f"The maximum number of attempts on the request has been exhausted.")
            raise error
            
        logging.warning(f"Failed attempt {backoff.attempts}/{backoff.max_attempts} ({type(error).__name__}: {error}). Retry in {delay:.2f}s...")
        return delay
    
    #===| CACHE HELPERS |===#
    cpdef _index_get(self, key, int ttl, getter):
        cdef object entry = self._index.get(key)
        cdef list items
        cdef object ts, ids, item, _id

        if not entry:
            return None

        ts, ids = entry
        if (time.time() - ts) > ttl:
            del self._index[key]
            return None

        items = []
        for _id in ids:
            item = getter(_id)
            if item is None:
                del self._index[key]
                return None
            items.append(item)
        return items

    cpdef _index_set(self, key, ids):
        self._index[key] = (time.time(), ids)

    cpdef _get_member(self, guild_id, user_id):
        author = self._manager.get_author(user_id, guild_id)
        return author.member if author else None

    cpdef _get_user(self, user_id):
        author = self._manager.get_author(user_id)
        return author.user if author else None
        
    #===| FETCHS |===#
    # • gateway • #
    async def fetch_gateway_bot(self):
        r = await self.request("gateway/bot")

        if r.status_code == 401:
            raise errors.InvalidTokenError("Discord rejected the token on /gateway/bot.")

        return r.dict()

    #=== | FILES |===#
    async def get_file_buffer(self, str url):
        r = await self.async_client.get(url)
        return r.content

    #===| SEND|===#
    async def send(self, str channel_id, dict payload, object files = None, object message_reference = None):
        cdef list file_list
        cdef list multipart_files = []
    
        if files is None:
            file_list = []
        elif isinstance(files, list):
            file_list = files
        else:
            file_list = [files]
    
        try:
            for file_obj in file_list:
                multipart_files.append((file_obj.filename, file_obj.read(), file_obj.type))
    
            if message_reference:
                payload["message_reference"] = {"message_id": str(message_reference)}
    
            r = await self.request(
                f"channels/{channel_id}/messages",
                payload=payload,
                files=multipart_files
            )
        finally:
            for file_obj in file_list:
                if hasattr(file_obj, "close"):
                    file_obj.close()
    
        return r.dict()

    #===| EDIT |===#
    async def edit_role(self, str guild_id, str role_id, dict payload, str reason = None):
        cdef dict headers = {}
        if reason:
            headers["X-Audit-Log-Reason"] = quote(reason)

        r = await self.request(
            f"guilds/{guild_id}/roles/{role_id}",
            payload=payload,
            headers=headers,
            method="PATCH"
        )
        r.raise_for_status()

        return self._manager.parse_role(r.dict(), int(guild_id))

    async def edit_channel(self, str channel_id, dict payload, str reason = None):
        cdef dict headers = {}
        if reason:
            headers["X-Audit-Log-Reason"] = quote(reason)

        r = await self.request(
            f"channels/{channel_id}",
            payload=payload,
            headers=headers,
            method="PATCH"
        )
        r.raise_for_status()

        return await self._manager.parse_channel(r.dict())

    #===| OUTHERS |===#
    async def close(self):
        self.client.close()
        await self.async_client.aclose()

    def __repr__(self):
        return "You shouldn't be here 😕. Yes, this is an easter egg!"
    