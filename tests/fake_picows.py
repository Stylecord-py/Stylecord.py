"""Test double for picows, shaped after the public documentation (picows.readthedocs.io, stable).

Documented on WSTransport: send, send_close, disconnect, wait_disconnected,
notify_user_specific_pong_received, request, response, is_close_frame_sent,
is_disconnected, underlying_transport. There is NO close_code / close_reason attribute.
ws_connect() returns (WSTransport, WSListener).
"""
import asyncio
import enum


class WSMsgType(enum.IntEnum):
    CONTINUATION = 0
    TEXT = 1
    BINARY = 2
    CLOSE = 8
    PING = 9
    PONG = 10


class WSAutoPingStrategy(enum.IntEnum):
    PING_WHEN_IDLE = 1
    PING_PERIODICALLY = 2


class WSListener:
    def on_ws_connected(self, transport):
        pass

    def on_ws_frame(self, transport, frame):
        pass

    def on_ws_disconnected(self, transport):
        pass

    def send_user_specific_ping(self, transport):
        transport.send_ping()

    def is_user_specific_pong(self, frame):
        return False


class WSFrame:
    def __init__(self, msg_type, payload=b"", close_code=None):
        self.msg_type = msg_type
        self._payload = payload
        self._close_code = close_code

    def get_payload_as_bytes(self):
        return bytes(self._payload)

    def get_close_code(self):
        return self._close_code


class WSTransport:
    server_echoes_close = True

    def __init__(self, listener):
        self.listener = listener
        self.sent = []
        self.closes = []
        self.pong_notified = 0
        self.callback_errors = []
        self.is_close_frame_sent = False
        self.is_disconnected = False
        self._done = asyncio.Event()

    def send(self, msg_type, message, *args, **kwargs):
        if self.is_disconnected:
            raise ConnectionError("transport closed")
        self.sent.append((msg_type, bytes(message)))

    def send_ping(self, message=None):
        self.sent.append((WSMsgType.PING, message or b""))

    def send_close(self, close_code=1005, close_message=None):
        self.closes.append((close_code, close_message))
        self.is_close_frame_sent = True
        if self.server_echoes_close:
            asyncio.get_running_loop().call_soon(self.disconnect)

    def disconnect(self, graceful=True):
        if not self.is_disconnected:
            self.is_disconnected = True
            asyncio.get_running_loop().call_soon(self._connection_lost)

    def _connection_lost(self):
        try:
            self.listener.on_ws_disconnected(self)
        except Exception as exc:
            self.callback_errors.append(exc)
        self._done.set()

    async def wait_disconnected(self):
        await self._done.wait()

    def notify_user_specific_pong_received(self):
        self.pong_notified += 1

    def server_drops(self):
        self.disconnect()


CONNECTIONS = []
CONNECT_KWARGS = []
FAIL_NEXT = []


async def ws_connect(ws_listener_factory, url, **kwargs):
    CONNECT_KWARGS.append({"url": url, **kwargs})
    if FAIL_NEXT:
        raise FAIL_NEXT.pop(0)
    listener = ws_listener_factory()
    transport = WSTransport(listener)
    CONNECTIONS.append(transport)
    listener.on_ws_connected(transport)
    return transport, listener


def reset():
    CONNECTIONS.clear()
    CONNECT_KWARGS.clear()
    FAIL_NEXT.clear()
