import asyncio
import json
import time
import types as pytypes

import pytest

import fake_picows
from fake_picows import WSFrame, WSMsgType

from stylecord._connection import geteway, protocol
from stylecord._shareability import aio
from stylecord.errors.exceptions import StylecordException
from stylecord._utils.manager import StateManager
from stylecord.models.intents import Intents


class FakeClient:
    def __init__(self):
        self.ready = []
        self.messages = []
        self.pongs = []

    async def handle_ready(self, event, shard=None):
        self.ready.append((event, shard))

    async def handle_message(self, event, shard=None):
        self.messages.append((event, shard))

    async def handle_pong(self, rtt, shard=None):
        self.pongs.append((rtt, shard))


class FakeRest:
    def __init__(self):
        self.closed = False
        self._manager = StateManager(Intents.all())

    async def close(self):
        self.closed = True


class FakeShard:
    def __init__(self, shard_id=0, shard_count=1):
        self.shard_id = shard_id
        self.shard_count = shard_count
        self.url = "wss://gateway.discord.gg"
        self.ready = True
        self.identifies = 0
        self.errors = []
        self.restapi = FakeRest()

    async def wait_identify(self):
        self.identifies += 1

    def fail(self, code, reason=None):
        self.errors.append((code, reason))


@pytest.fixture(autouse=True)
def fresh_fake():
    fake_picows.reset()
    fake_picows.WSTransport.server_echoes_close = True
    yield
    fake_picows.reset()


@pytest.fixture
def lenient_transport(monkeypatch):
    """A transport that also exposes close_code/close_reason (NOT documented by picows)."""
    monkeypatch.setattr(fake_picows.WSTransport, "close_code", 1006, raising=False)
    monkeypatch.setattr(fake_picows.WSTransport, "close_reason", "", raising=False)


def new_ws(shard=None):
    ws = geteway.DiscordWebSocket(FakeClient(), shard or FakeShard())
    ws._token, ws._intents = "tok", Intents()
    return ws


def run(coro):
    return asyncio.run(coro)


def text_frame(obj):
    return WSFrame(WSMsgType.TEXT, json.dumps(obj).encode())


async def settle(times=3):
    for _ in range(times):
        await asyncio.sleep(0)


def sent_payloads(transport):
    return [json.loads(p) for t, p in transport.sent if t == WSMsgType.TEXT]


def test_constructor_defaults():
    ws = new_ws()
    assert ws.url == "wss://gateway.discord.gg/?v=10&encoding=json"
    assert ws._geteway_encoding == "encoding=json"
    assert ws._session_id is None and ws._sequence is None
    assert ws._reconnecting is False
    assert ws.rtt == 0.0
    assert ws._resume_url is None


def test_constructor_builds_the_url_from_the_shard_gateway():
    shard = FakeShard(2, 5)
    shard.url = "wss://gateway-us-east1-b.discord.gg"
    assert new_ws(shard).url == "wss://gateway-us-east1-b.discord.gg/?v=10&encoding=json"


def test_open_passes_documented_ws_connect_options():
    async def go():
        ws = new_ws()
        await ws.open()
        return ws

    ws = run(go())
    kw = fake_picows.CONNECT_KWARGS[0]
    assert kw["url"] == ws.url
    assert kw["enable_auto_ping"] is True
    assert kw["auto_ping_strategy"] == fake_picows.WSAutoPingStrategy.PING_PERIODICALLY
    assert kw["websocket_handshake_timeout"] == 5
    assert ws.request is fake_picows.CONNECTIONS[0]
    assert ws.response is ws


def test_connect_rejects_non_asyncio_backend(monkeypatch):
    monkeypatch.setattr(aio, "backend", lambda: "trio")
    with pytest.raises(StylecordException):
        run(new_ws().connect("tok", Intents()))
    assert fake_picows.CONNECTIONS == []


def test_connect_identifies_with_token_and_intents():
    async def go():
        ws = new_ws()
        await ws.connect("tok", Intents(guilds=True))
        return ws

    run(go())
    (payload,) = sent_payloads(fake_picows.CONNECTIONS[0])
    assert payload["op"] == 2
    assert payload["d"]["token"] == "tok"
    assert payload["d"]["intents"] == 1
    assert payload["d"]["shard"] == [0, 1]


def test_identify_carries_the_shard_id_and_count_of_its_shard():
    async def go():
        ws = new_ws(FakeShard(3, 8))
        await ws.connect("tok", Intents())

    run(go())
    (payload,) = sent_payloads(fake_picows.CONNECTIONS[0])
    assert payload["d"]["shard"] == [3, 8]


def test_connect_waits_for_the_identify_slot_but_resume_does_not():
    async def go():
        fresh, resuming = new_ws(), new_ws()
        resuming._session_id, resuming._sequence = "S", 1
        await fresh.connect("tok", Intents())
        await resuming.connect("tok", Intents())
        return fresh, resuming

    fresh, resuming = run(go())
    assert fresh._shard.identifies == 1
    assert resuming._shard.identifies == 0


def test_handshake_resumes_when_a_session_exists():
    async def go():
        ws = new_ws()
        ws._token, ws._intents = "tok", Intents()
        ws._session_id, ws._sequence = "abc", 12
        await ws.open()
        return ws

    run(go())
    (payload,) = sent_payloads(fake_picows.CONNECTIONS[0])
    assert payload == {"op": 6, "d": {"token": "tok", "session_id": "abc", "seq": 12}}


def test_hello_starts_heartbeats_with_sequence_number():
    async def go():
        ws = new_ws()
        ws._token, ws._intents = "t", Intents()
        await ws.open()
        await ws.match_events({"op": 10, "d": {"heartbeat_interval": 20}})
        await ws.match_events({"op": 0, "t": "FOO", "s": 5, "d": {}})
        await asyncio.sleep(0.07)
        ws._stop_event.set()
        ws._heartbeat_task.cancel()
        return ws

    ws = run(go())
    beats = [p for p in sent_payloads(fake_picows.CONNECTIONS[0]) if p["op"] == 1]
    assert len(beats) >= 2
    assert beats[-1]["d"] == 5


def test_sequence_is_tracked_from_every_dispatch():
    async def go():
        ws = new_ws()
        await ws.match_events({"op": 0, "t": "X", "s": 1, "d": {}})
        await ws.match_events({"op": 0, "t": "X", "s": 2, "d": {}})
        await ws.match_events({"op": 11, "d": None})
        return ws._sequence

    assert run(go()) == 2


def test_ready_stores_session_and_notifies_client():
    async def go():
        ws = new_ws()
        event = {"op": 0, "t": "READY", "s": 1, "d": {"session_id": "S1", "user": {"id": "1"}}}
        await ws.match_events(event)
        return ws

    ws = run(go())
    assert ws._session_id == "S1"
    event, shard = ws._client.ready[0]
    assert event["d"]["session_id"] == "S1"
    assert shard is ws._shard


def test_ready_keeps_the_resume_gateway_url():
    async def go():
        ws = new_ws()
        await ws.match_events({"op": 0, "t": "READY", "s": 1, "d": {"session_id": "S1", "resume_gateway_url": "wss://resume.discord.gg"}})
        return ws

    assert run(go())._resume_url == "wss://resume.discord.gg"


def test_ack_updates_latency_and_notifies_client():
    async def go():
        ws = new_ws()
        ws._last_heartbeat = time.perf_counter() - 0.05
        await ws.match_events({"op": 11, "d": None})
        return ws

    ws = run(go())
    assert 0.04 < ws.rtt < 0.5
    assert ws._client.pongs == [(ws.rtt, ws._shard)]
    assert ws._last_ack > 0


@pytest.mark.xfail(strict=True, raises=asyncio.CancelledError, reason="a second HELLO cancels the old heartbeat task and then awaits it: CancelledError escapes match_events and no new heartbeat starts")
def test_second_hello_replaces_the_heartbeat_task():
    async def go():
        ws = new_ws()
        ws._token, ws._intents = "t", Intents()
        await ws.open()
        await ws.match_events({"op": 10, "d": {"heartbeat_interval": 1000}})
        first = ws._heartbeat_task
        await ws.match_events({"op": 10, "d": {"heartbeat_interval": 1000}})
        second = ws._heartbeat_task
        ws._stop_event.set()
        second.cancel()
        return first, second

    first, second = run(go())
    assert first is not second


def test_message_create_is_cached_and_reaches_the_client(stub_models):
    async def go():
        ws = new_ws()
        await ws.match_events({"op": 0, "t": "MESSAGE_CREATE", "s": 3, "d": {"id": "1", "channel_id": "2"}})
        return ws

    ws = run(go())
    assert len(ws._client.messages) == 1
    assert ws._client.messages[0][1] is ws._shard
    assert ws._shard.restapi._manager.get_message(1) is not None


def test_channel_events_update_the_shard_cache(stub_models):
    async def go():
        ws = new_ws()
        manager = ws._shard.restapi._manager
        await ws.match_events({"op": 0, "t": "CHANNEL_CREATE", "d": {"id": "1", "guild_id": "9", "name": "a"}})
        created = manager.get_channel(1)
        await ws.match_events({"op": 0, "t": "CHANNEL_UPDATE", "d": {"id": "1", "guild_id": "9", "name": "b"}})
        updated = manager.get_channel(1)
        await ws.match_events({"op": 0, "t": "CHANNEL_DELETE", "d": {"id": "1"}})
        return created, updated, manager.get_channel(1)

    created, updated, deleted = run(go())
    assert created is not None and updated is created
    assert deleted is None


def test_guild_events_update_the_shard_cache(stub_models):
    async def go():
        ws = new_ws()
        manager = ws._shard.restapi._manager
        await ws.match_events({"op": 0, "t": "GUILD_UPDATE", "d": {"id": "9", "name": "g"}})
        await ws.match_events({"op": 0, "t": "CHANNEL_CREATE", "d": {"id": "1", "guild_id": "9"}})
        await ws.match_events({"op": 0, "t": "CHANNEL_CREATE", "d": {"id": "2", "guild_id": "8"}})
        kept = manager.get_guild(9) is not None
        await ws.match_events({"op": 0, "t": "GUILD_DELETE", "d": {"id": "9"}})
        return kept, manager.get_guild(9), manager.get_channel(1), manager.get_channel(2)

    kept, guild, gone, other = run(go())
    assert kept and guild is None and gone is None and other is not None


def test_each_shard_keeps_its_own_cache(stub_models):
    async def go():
        a, b = new_ws(FakeShard(0, 2)), new_ws(FakeShard(1, 2))
        await a.match_events({"op": 0, "t": "CHANNEL_CREATE", "d": {"id": "1"}})
        return a._shard.restapi._manager.get_channel(1), b._shard.restapi._manager.get_channel(1)

    mine, other = run(go())
    assert mine is not None and other is None


def test_reconnect_opcode_resumes_the_session(lenient_transport):
    async def go():
        ws = new_ws()
        await ws.connect("tok", Intents())
        await ws.match_events({"op": 0, "t": "READY", "s": 4, "d": {"session_id": "S"}})
        await ws.match_events({"op": 7, "d": None})
        await settle(10)
        return ws

    ws = run(go())
    assert len(fake_picows.CONNECTIONS) == 2
    assert sent_payloads(fake_picows.CONNECTIONS[1]) == [{"op": 6, "d": {"token": "tok", "session_id": "S", "seq": 4}}]


def test_invalid_session_resumable_resumes(lenient_transport):
    async def go():
        ws = new_ws()
        await ws.connect("tok", Intents())
        await ws.match_events({"op": 0, "t": "READY", "s": 4, "d": {"session_id": "S"}})
        await ws.match_events({"op": 9, "d": True})
        await settle(10)

    run(go())
    assert sent_payloads(fake_picows.CONNECTIONS[1])[0]["op"] == 6


def test_invalid_session_not_resumable_identifies_again(lenient_transport):
    async def go():
        ws = new_ws()
        await ws.connect("tok", Intents())
        await ws.match_events({"op": 0, "t": "READY", "s": 4, "d": {"session_id": "S"}})
        await ws.match_events({"op": 9, "d": False})
        await settle(10)
        return ws

    ws = run(go())
    assert sent_payloads(fake_picows.CONNECTIONS[1])[0]["op"] == 2
    assert ws._session_id is None
    assert ws._shard.identifies == 2


def test_unknown_opcodes_are_ignored():
    async def go():
        ws = new_ws()
        await ws.match_events({"op": 99})
        await ws.match_events({})

    run(go())


def test_text_frame_is_decoded_and_handed_to_frame_callback():
    async def go():
        ws = new_ws()
        await ws.open()
        t = fake_picows.CONNECTIONS[0]
        ws.on_ws_frame(t, text_frame({"op": 0, "t": "READY", "s": 1, "d": {"session_id": "z"}}))
        await settle()
        return ws

    ws = run(go())
    assert ws._session_id == "z"


def test_invalid_json_frame_raises_out_of_the_callback():
    """Characterisation: a malformed frame propagates the decode error into picows (low severity: Discord sends valid JSON)."""
    async def go():
        ws = new_ws()
        await ws.open()
        ws.on_ws_frame(fake_picows.CONNECTIONS[0], WSFrame(WSMsgType.TEXT, b"{not json"))

    with pytest.raises(ValueError):
        run(go())


def test_empty_json_object_is_tolerated():
    async def go():
        ws = new_ws()
        await ws.open()
        ws.on_ws_frame(fake_picows.CONNECTIONS[0], WSFrame(WSMsgType.TEXT, b"null"))
        await settle()

    run(go())


def test_binary_frames_are_ignored():
    async def go():
        ws = new_ws()
        await ws.open()
        ws.on_ws_frame(fake_picows.CONNECTIONS[0], WSFrame(WSMsgType.BINARY, b"\x00"))

    run(go())


def test_ping_roundtrip_measures_rtt():
    async def go():
        ws = new_ws()
        await ws.open()
        transport = fake_picows.CONNECTIONS[0]
        task = asyncio.create_task(ws.send_ping(timeout=2))
        await settle()
        (kind, payload), = [x for x in transport.sent if x[0] == WSMsgType.PING]
        await asyncio.sleep(0.02)
        ws.on_ws_frame(transport, WSFrame(WSMsgType.PONG, payload))
        return await task, ws, transport

    rtt, ws, transport = run(go())
    assert 0.015 < rtt < 1
    assert ws.rtt == rtt
    assert transport.pong_notified == 1
    assert ws.pending_pings == {}
    assert ws._pong_future is None


def test_ping_without_pong_times_out_to_none():
    async def go():
        ws = new_ws()
        await ws.open()
        return await ws.send_ping(timeout=0), ws

    result, ws = run(go())
    assert result is None
    assert ws._pong_future is None


def test_unrelated_pong_is_ignored():
    async def go():
        ws = new_ws()
        await ws.open()
        t = fake_picows.CONNECTIONS[0]
        assert ws.is_user_specific_pong(WSFrame(WSMsgType.PONG, b"nope")) is False
        assert ws.is_user_specific_pong(WSFrame(WSMsgType.TEXT, b"x")) is False
        ws.on_ws_frame(t, WSFrame(WSMsgType.PONG, b"nope"))

    run(go())


def test_send_payload_serialises_json_as_text_frame():
    async def go():
        ws = new_ws()
        await ws.open()
        ws.send_payload({"a": [1, "é"]})

    run(go())
    kind, raw = fake_picows.CONNECTIONS[0].sent[-1]
    assert kind == WSMsgType.TEXT
    assert json.loads(raw) == {"a": [1, "é"]}


def test_set_status_sends_presence_update():
    from stylecord.models.activity import Activity
    from stylecord.models.status import Status

    async def go():
        ws = new_ws()
        ws._token, ws._intents = "t", Intents()
        await ws.open()
        await ws.set_status([Activity("x")], Status.dnd)

    run(go())
    last = sent_payloads(fake_picows.CONNECTIONS[0])[-1]
    assert last["op"] == 3 and last["d"]["status"] == "dnd"


def test_disconnect_callback_requires_close_code_attribute_documented_nowhere():
    """picows documents no close_code/close_reason on WSTransport: this raises AttributeError (# verificar)."""
    async def go():
        ws = new_ws()
        await ws.open()
        t = fake_picows.CONNECTIONS[0]
        t.server_drops()
        await t.wait_disconnected()
        return t

    t = run(go())
    assert any(isinstance(e, AttributeError) and "close_code" in str(e) for e in t.callback_errors)


@pytest.mark.xfail(strict=True, reason="on_ws_disconnected reads transport.close_code, which picows does not document; reconnect is never scheduled")
def test_unexpected_drop_schedules_a_reconnect_with_documented_transport():
    calls = []

    async def go():
        ws = new_ws()
        ws._reconnect_callback = lambda **kw: calls.append(kw) or asyncio.sleep(0)
        await ws.open()
        t = fake_picows.CONNECTIONS[0]
        t.server_drops()
        await t.wait_disconnected()
        await settle()

    run(go())
    assert calls == [{}]


def test_drop_with_resumable_code_reconnects_keeping_the_session(lenient_transport):
    calls = []

    async def go():
        ws = new_ws()
        ws._reconnect_callback = lambda **kw: calls.append(kw) or asyncio.sleep(0)
        await ws.open()
        t = fake_picows.CONNECTIONS[0]
        t.server_drops()
        await t.wait_disconnected()
        await settle()

    run(go())
    assert calls == [{}]


@pytest.mark.parametrize("code", [4003, 4009])
def test_drop_with_listed_close_codes_reidentifies(code, monkeypatch, lenient_transport):
    monkeypatch.setattr(fake_picows.WSTransport, "close_code", code, raising=False)
    calls = []

    async def go():
        ws = new_ws()
        ws._reconnect_callback = lambda **kw: calls.append(kw) or asyncio.sleep(0)
        await ws.open()
        t = fake_picows.CONNECTIONS[0]
        t.server_drops()
        await t.wait_disconnected()
        await settle()

    run(go())
    assert calls == [{"force_reidentify": True}]


@pytest.mark.parametrize("code", [4004, 4010, 4011, 4012, 4013, 4014])
def test_fatal_close_codes_do_not_reconnect_and_tell_the_shard(code, monkeypatch, lenient_transport):
    monkeypatch.setattr(fake_picows.WSTransport, "close_code", code, raising=False)
    monkeypatch.setattr(fake_picows.WSTransport, "close_reason", "why", raising=False)
    calls = []

    async def go():
        ws = new_ws()
        ws._reconnect_callback = lambda **kw: calls.append(kw) or asyncio.sleep(0)
        await ws.open()
        t = fake_picows.CONNECTIONS[0]
        t.server_drops()
        await t.wait_disconnected()
        await settle()
        return ws

    ws = run(go())
    assert calls == []
    assert ws._shard.errors == [(code, "why")]
    assert ws._stop_event.is_set()


def test_reconnect_resumes_with_same_session(lenient_transport):
    async def go():
        ws = new_ws()
        await ws.connect("tok", Intents())
        await ws.match_events({"op": 0, "t": "READY", "s": 9, "d": {"session_id": "S"}})
        old = fake_picows.CONNECTIONS[0]
        await ws.reconnect()
        return ws, old

    ws, old = run(go())
    assert len(fake_picows.CONNECTIONS) == 2
    assert old.is_disconnected
    assert sent_payloads(fake_picows.CONNECTIONS[1]) == [{"op": 6, "d": {"token": "tok", "session_id": "S", "seq": 9}}]
    assert ws._reconnecting is False
    assert ws._shard.identifies == 1


def test_reconnect_with_a_session_uses_the_resume_gateway_url(lenient_transport):
    async def go():
        ws = new_ws()
        await ws.connect("tok", Intents())
        await ws.match_events({"op": 0, "t": "READY", "s": 9, "d": {"session_id": "S", "resume_gateway_url": "wss://resume.discord.gg"}})
        await ws.reconnect()

    run(go())
    assert fake_picows.CONNECT_KWARGS[0]["url"] == "wss://gateway.discord.gg/?v=10&encoding=json"
    assert fake_picows.CONNECT_KWARGS[1]["url"] == "wss://resume.discord.gg/?v=10&encoding=json"


def test_reconnect_without_a_session_goes_back_to_the_default_gateway(lenient_transport):
    async def go():
        ws = new_ws()
        await ws.connect("tok", Intents())
        await ws.match_events({"op": 0, "t": "READY", "s": 9, "d": {"session_id": "S", "resume_gateway_url": "wss://resume.discord.gg"}})
        await ws.reconnect(force_reidentify=True)

    run(go())
    assert fake_picows.CONNECT_KWARGS[1]["url"] == "wss://gateway.discord.gg/?v=10&encoding=json"


def test_reconnect_with_force_reidentify_drops_the_session(lenient_transport):
    async def go():
        ws = new_ws()
        await ws.connect("tok", Intents(guilds=True))
        await ws.match_events({"op": 0, "t": "READY", "s": 9, "d": {"session_id": "S"}})
        await ws.reconnect(force_reidentify=True)
        return ws

    ws = run(go())
    (payload,) = sent_payloads(fake_picows.CONNECTIONS[1])
    assert payload["op"] == 2
    assert ws._session_id is None and ws._sequence is None
    assert ws._shard.ready is False
    assert ws._shard.identifies == 2


def test_reconnect_does_nothing_while_already_reconnecting_or_stopped():
    async def go():
        ws = new_ws()
        await ws.connect("tok", Intents())
        ws._reconnecting = True
        await ws.reconnect()
        ws._reconnecting = False
        ws._stop_event.set()
        await ws.reconnect()

    run(go())
    assert len(fake_picows.CONNECTIONS) == 1


def test_reconnect_cancels_heartbeat_task(lenient_transport):
    async def go():
        ws = new_ws()
        await ws.connect("tok", Intents())
        await ws.match_events({"op": 10, "d": {"heartbeat_interval": 10000}})
        task = ws._heartbeat_task
        await ws.reconnect()
        await settle()
        return ws, task

    ws, task = run(go())
    assert task.cancelled()
    assert ws._heartbeat_task is None


def test_reconnect_retries_when_the_socket_cannot_open(lenient_transport, monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(aio, "sleep", lambda d: real_sleep(0))
    fake_picows.FAIL_NEXT.extend([OSError("down"), OSError("down")])

    async def go():
        ws = new_ws()
        await ws.reconnect()
        return ws

    ws = run(go())
    assert len(fake_picows.CONNECTIONS) == 1
    assert ws._reconnecting is False


def test_reconnect_gives_up_after_max_attempts(lenient_transport, monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(aio, "sleep", lambda d: real_sleep(0))
    fake_picows.FAIL_NEXT.extend([OSError("down")] * 5)

    async def go():
        ws = new_ws()
        await ws.reconnect()

    with pytest.raises(OSError):
        run(go())


def test_heartbeat_detects_lost_connection_and_asks_for_reconnect():
    calls = []

    async def go():
        ws = new_ws()
        ws._reconnect_callback = lambda **kw: calls.append(kw) or asyncio.sleep(0)
        await ws.open()
        ws._heartbeat_interval = 20
        ws._last_ack = time.perf_counter() - 10
        task = asyncio.create_task(ws.heartbeat())
        await asyncio.wait_for(task, 1)
        await settle()

    run(go())
    assert calls == [{}]


def test_heartbeat_survives_send_errors(caplog):
    async def go():
        ws = new_ws()
        await ws.open()
        ws._heartbeat_interval = 10
        fake_picows.CONNECTIONS[0].is_disconnected = True
        task = asyncio.create_task(ws.heartbeat())
        await asyncio.sleep(0.05)
        alive = not task.done()
        ws._stop_event.set()
        await asyncio.wait_for(task, 1)
        return alive

    assert run(go()) is True
    assert any("Error in heartbeat" in r.getMessage() for r in caplog.records)


def test_heartbeat_stops_when_stop_event_is_set():
    async def go():
        ws = new_ws()
        await ws.open()
        ws._heartbeat_interval = 10
        ws._stop_event.set()
        await asyncio.wait_for(ws.heartbeat(), 1)

    run(go())


def test_close_sends_normal_closure_and_leaves_the_rest_client_to_the_shard():
    async def go():
        ws = new_ws()
        await ws.connect("tok", Intents())
        await ws.match_events({"op": 10, "d": {"heartbeat_interval": 10000}})
        await asyncio.wait_for(ws.close(), 2)
        return ws

    ws = run(go())
    assert fake_picows.CONNECTIONS[0].closes == [(1000, "Connection Close.")]
    assert ws._shard.restapi.closed is False
    assert ws._stop_event.is_set()
    assert ws._heartbeat_task is None
    assert ws.request is None


def test_close_does_not_trigger_reconnect(lenient_transport):
    async def go():
        ws = new_ws()
        await ws.connect("tok", Intents())
        await asyncio.wait_for(ws.close(), 2)
        await settle(5)

    run(go())
    assert len(fake_picows.CONNECTIONS) == 1


def test_close_before_connect_is_harmless():
    run(new_ws().close())


def test_connect_can_be_called_again_after_close(lenient_transport):
    async def go():
        ws = new_ws()
        await ws.connect("tok", Intents())
        await asyncio.wait_for(ws.close(), 2)
        await ws.connect("tok", Intents())
        return ws

    ws = run(go())
    assert not ws._stop_event.is_set()
    assert len(fake_picows.CONNECTIONS) == 2


def test_typed_attributes_reject_wrong_types():
    ws = new_ws()
    with pytest.raises(TypeError):
        ws._token = 123
    with pytest.raises(TypeError):
        ws.url = 5
