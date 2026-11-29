import logging, time, struct, socket
from urllib.parse import urlsplit
from picows import WSListener, ws_connect, WSMsgType, WSAutoPingStrategy

from .protocol import Payloads

from .._shareability import aio, jsonlib
from ..errors.exceptions import StylecordException
from ..ext.decorators.retry import retry

class PicowsCoreClient(WSListener):
    def __init__(
        self,
        str geteway_url,
        object connect_callback = None,
        object frame_callback = None,
        object reconnect_callback = None,
        object fatal_callback = None
    ):
        self._connect_callback = connect_callback
        self._frame_callback = frame_callback
        self._reconnect_callback = reconnect_callback
        self._fatal_callback = fatal_callback

        self.pending_pings = {}
        self.rtt = 0.0
        self._pong_future = None
        self._close_code = None
        self._close_reason = None

        self.url = geteway_url
        self.request = None
        self.response = None
        self.transport = None

    async def open(self):
        self.request, self.response = await ws_connect(
            ws_listener_factory=lambda: self,
            url=self.url,
            enable_auto_ping=True,
            enable_auto_pong=True,
            auto_ping_strategy=WSAutoPingStrategy.PING_PERIODICALLY,
            auto_ping_idle_timeout=10,
            auto_ping_reply_timeout=10,
            read_buffer_init_size=65536,
            use_aiofastnet=True,
            websocket_handshake_timeout=5
        )

    #===| CALLBACKS |===#
    def on_ws_connected(self, object transport):
        self.transport = transport
        self._close_code = None
        self._close_reason = None
        self._connect_callback()

    def send_user_specific_ping(self, object transport):
        self._assert_transport(transport)

        cdef double now = time.perf_counter()
        cdef bytes payload = struct.pack("!d", now)

        self.pending_pings[payload] = now
        self.transport.send(WSMsgType.PING, payload)

    def is_user_specific_pong(self, object frame):
        cdef bytes pong_bytes
        cdef double sent_time

        if frame.msg_type == WSMsgType.PONG:
            pong_bytes = frame.get_payload_as_bytes()

            if pong_bytes in self.pending_pings:
                sent_time = self.pending_pings.pop(pong_bytes)
                self.rtt = (time.perf_counter() - sent_time)

                if self._pong_future and not self._pong_future.done():
                    self._pong_future.set_result(self.rtt)

                self.transport.notify_user_specific_pong_received()

                return True

        return False

    def on_ws_frame(self, object transport, object frame):
        cdef object event

        self._assert_transport(transport)

        if frame.msg_type == WSMsgType.TEXT:
            if self._frame_callback:
                event = jsonlib.loads(frame.get_payload_as_memoryview())
                aio.spawn(self._frame_callback(event or {}))

        elif frame.msg_type == WSMsgType.PONG:
            self.is_user_specific_pong(frame)

        elif frame.msg_type == WSMsgType.CLOSE:
            self._close_code = frame.get_close_code()
            self._close_reason = frame.get_close_message()

    def on_ws_disconnected(self, object transport):
        self._assert_transport(transport)

        code = self._close_code or getattr(self.transport, "close_code", None)
        reason = self._close_reason or getattr(self.transport, "close_reason", None)
        self._close_code = None
        self._close_reason = None
        #logging.info(f"Connection closed ({code}), reason: '{reason}'")

        if code in (4004, 4010, 4011, 4012, 4013, 4014):
            self._fatal_callback(code, reason)
            return

        if code in (4003, 4009):
            aio.spawn(self._reconnect_callback(force_reidentify=True))
            return

        aio.spawn(self._reconnect_callback())

    #===| FUNCTIONS |===#
    def _assert_transport(self, object transport):
        if not transport is self.transport:
            self.transport = transport

    def send_payload(self, dict payload):
        self.transport.send(WSMsgType.TEXT, jsonlib.dumps(payload))

    def send_close(self, int code, str reason):
        if isinstance(reason, memoryview):
            reason = bytes(reason).decode("utf-8", errors="ignore")
        elif isinstance(reason, bytes):
            reason = reason.decode("utf-8", errors="ignore")
            
        self.request.send_close(code, reason)

    def disconnect(self):
        self.request.disconnect()

    async def wait_disconnected(self):
        await self.request.wait_disconnected()

class DiscordWebSocket(PicowsCoreClient):
    def __init__(self, object client, object shard):
        self._geteway_encoding = "encoding=json"
        self._geteway_url = f"{shard.url}/?v=10&{self._geteway_encoding}"

        self._client = client
        self._shard = shard
        self._resume_url = None
        self._heartbeat_task = None
        self._stop_event = aio.Event()

        self._token = None
        self._intents = None

        self._heartbeat_interval = 0.0
        self._session_id = None
        self._sequence = None
        self._last_ack = 0.0
        self._last_heartbeat = 0.0
        self._reconnecting = False

        super().__init__(
            self._geteway_url,
            connect_callback=self._handshake,
            frame_callback=self.match_events,
            reconnect_callback=self.reconnect,
            fatal_callback=self._fatal
        )

    def __repr__(self):
        return "You shouldn't be here 😕. Yes, this is an easter egg!"

    #===| Picows |===#
    async def match_events(self, dict event):
        cdef object manager = self._shard.restapi._manager
        op = event.get("op")
        t = event.get("t")
        d = event.get("d")
        if event.get("s") is not None:
            self._sequence = event["s"]

        match op:
            case 0:
                match t:
                    case "READY":
                        self._session_id = d.get("session_id")
                        self._resume_url = d.get("resume_gateway_url")
                        await self._client.handle_ready(event, self._shard)

                    case "MESSAGE_CREATE":
                        manager.parse_message(d)
                        await self._client.handle_message(event, self._shard)

                    case "CHANNEL_CREATE" | "CHANNEL_UPDATE":
                        await manager.parse_channel(d)

                    case "CHANNEL_DELETE":
                        manager.channels.pop(int(d["id"]), None)

                    case "GUILD_UPDATE":
                        await manager.parse_guild(d)

                    case "GUILD_ROLE_CREATE":
                        guild_id = int(d["guild_id"])
                        manager.parse_role(d["role"], guild_id)
                        self._shard.restapi._index.pop(("roles", guild_id), None)

                    case "GUILD_ROLE_UPDATE":
                        manager.parse_role(d["role"], int(d["guild_id"]))

                    case "GUILD_ROLE_DELETE":
                        guild_id = int(d["guild_id"])
                        manager.roles.pop(int(d["role_id"]), None)
                        self._shard.restapi._index.pop(("roles", guild_id), None)

                    case "GUILD_DELETE":
                        guild_id = int(d["id"])
                        manager.guilds.pop(guild_id, None)
                        manager.clear_members(guild_id)
                        manager.clear_roles(guild_id)
                        self._shard.restapi._index.pop(("roles", guild_id), None)
                        for cid, (channel, _) in list(manager.channels.items()):
                            if int((getattr(channel, "raw_data", None) or {}).get("guild_id") or 0) == guild_id:
                                manager.channels.pop(cid, None)

            case 7:
                aio.spawn(self.reconnect())

            case 9:
                aio.spawn(self.reconnect(force_reidentify=not d))

            case 10:
                self._heartbeat_interval = d["heartbeat_interval"]
                if self._heartbeat_task:
                    self._heartbeat_task.cancel()
                    await self._heartbeat_task

                self._heartbeat_task = aio.spawn(self.heartbeat())

            case 11:
                self._last_ack = time.perf_counter()
                if self._last_heartbeat:
                    self.rtt = self._last_ack - self._last_heartbeat

                await self._client.handle_pong(self.rtt, self._shard)

    def identify(self):
        self.send_payload(Payloads.identify(self._token, self._intents, self._shard))

    def resume(self):
        self.send_payload(Payloads.resume(self._token, self._session_id, self._sequence))

    def _handshake(self):
        self._last_ack = 0.0

        if self._session_id:
            self.resume()
        else:
            self.identify()

    #===| FUNCS |===#
    def _fatal(self, code, reason):
        self._stop_event.set()
        self._shard.fail(code, reason)

    async def connect(self, str token, object intents):
        if aio.backend() != "asyncio":
            raise StylecordException("The gateway only runs on asyncio.", reason="picows is asyncio-only")

        self._token = token
        self._intents = intents
        self._stop_event.clear()

        aio.fix_exception_handler()

        await self._open_slot()

    async def _open_slot(self):
        if not self._session_id:
            await self._shard.wait_identify()

        await self.open()

    async def close(self):
        try:
            self._stop_event.set()

            if self._heartbeat_task:
                self._heartbeat_task.cancel()
                self._heartbeat_task = None

            if self.request:
                self.send_close(1000, "Connection Close.")
                await self.wait_disconnected()
                self.request = None

        except Exception as e:
            logging.error(f"Error in close websockets: {e}", exc_info=True)

    async def reconnect(self, bint force_reidentify = False):
        try:
            await self._reconnect(force_reidentify)

        except Exception as e: # os retry acabaram, não tem mais o que tentar
            if self._stop_event.is_set():
                return

            self._fatal(None, f"{type(e).__name__}: {e}")

    async def _wait_network(self):
        host = urlsplit(self.url).hostname or "gateway.discord.gg"

        while not self._stop_event.is_set():
            try:
                connection = await aio.to_thread(socket.create_connection, (host, 443), 5)
                connection.close()
                return

            except OSError:
                await aio.sleep(2)

    @retry(max_attempts=3, base_delay=1, max_delay=30)
    async def _reconnect(self, bint force_reidentify = False):
        if self._reconnecting or self._stop_event.is_set():
            return

        self._reconnecting = True

        try:
            if force_reidentify:
                self._session_id = None
                self._sequence = None
                self._shard.ready = False

            if self._heartbeat_task:
                self._heartbeat_task.cancel()
                self._heartbeat_task = None

            if self.request:
                self.disconnect()
                await self.wait_disconnected()
                self.request = None

            if self._session_id and self._resume_url:
                self.url = f"{self._resume_url}/?v=10&{self._geteway_encoding}"
            else:
                self.url = self._geteway_url

            while True:
                try:
                    await self._open_slot()
                    break

                except OSError as e: # erro de rede: espera ela voltar e continua a reconexão normal
                    if self._stop_event.is_set():
                        raise

                    logging.warning(f"No network ({type(e).__name__}: {e}). Waiting for it to come back...")
                    await self._wait_network()

                    if self._stop_event.is_set():
                        return

        finally:
            self._reconnecting = False

    #===| Discord |===#
    async def heartbeat(self):
        cdef double interval_sec = self._heartbeat_interval / 1000
        cdef double now

        while not self._stop_event.is_set():
            try:
                await aio.sleep(interval_sec)

                self._last_heartbeat = time.perf_counter()
                self.send_payload(Payloads.heartbeat(self._sequence))
                now = time.perf_counter()

                if self._last_ack and (now - self._last_ack > interval_sec * 2):
                    logging.warning("Lost heartbeat, reconnecting...")
                    aio.spawn(self._reconnect_callback())
                    return

            except Exception as e:
                logging.error(f"Error in heartbeat: {e}", exc_info=True)

    async def send_ping(self, int timeout = 60):
        self._pong_future = aio.Future()

        self.send_user_specific_ping(self.transport)

        try:
            return await aio.wait_for(self._pong_future, timeout=timeout)
        except aio.TimeoutError:
            return None
        finally:
            self._pong_future = None

    async def set_status(self, activities, status):
        self.send_payload(Payloads.status(activities, status))
