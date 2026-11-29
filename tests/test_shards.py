import asyncio
import time

import pytest

from stylecord._connection import protocol, shards as shards_mod
from stylecord._connection.shards import Bucket, GatewayBot, Shard, ShardManager
from stylecord._shareability import aio
from stylecord.errors.errors import BadArgument
from stylecord.errors.exceptions import StylecordException
from stylecord.models.activity import Activity
from stylecord.models.intents import Intents
from stylecord.models.status import Status

GATEWAY = {"url": "wss://gateway.discord.gg", "shards": 2,
           "session_start_limit": {"total": 1000, "remaining": 1000, "reset_after": 0, "max_concurrency": 1}}


def run(coro):
    return asyncio.run(coro)


class FakeRest:
    instances = []
    gateway = GATEWAY
    failures = 0

    def __init__(self, token, intents):
        self.token, self.intents, self.closed = token, intents, False
        FakeRest.instances.append(self)

    async def fetch_gateway_bot(self):
        if FakeRest.failures:
            FakeRest.failures -= 1
            raise OSError("down")
        return dict(FakeRest.gateway)

    async def close(self):
        self.closed = True


class FakeWS:
    instances = []

    def __init__(self, client, shard):
        self.client, self.shard = client, shard
        self.rtt = 0.0
        self.log = []
        self._session_id = None
        FakeWS.instances.append(self)

    async def connect(self, token, intents):
        self.log.append(("connect", token))
        await self.shard.wait_identify()
        self.log.append(("identify", time.monotonic()))

    async def close(self):
        self.log.append(("close",))

    async def send_ping(self, timeout):
        return self.rtt or None

    async def set_status(self, activities, status):
        self.log.append(("status", activities, status))


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    FakeRest.instances.clear()
    FakeWS.instances.clear()
    FakeRest.gateway, FakeRest.failures = GATEWAY, 0
    monkeypatch.setattr(shards_mod.restapi, "DiscordRESTClient", FakeRest)
    monkeypatch.setattr(shards_mod.geteway, "DiscordWebSocket", FakeWS)


def start(manager, token="T"):
    run(manager.start(token, Intents.all()))
    return manager


def gateway(**changes):
    data = {**GATEWAY, "session_start_limit": dict(GATEWAY["session_start_limit"])}
    for key, value in changes.items():
        if key in data["session_start_limit"]:
            data["session_start_limit"][key] = value
        else:
            data[key] = value
    return data


#===| GatewayBot |===#
def test_gateway_bot_reads_the_response_into_attributes():
    info = GatewayBot({"url": "wss://x", "shards": 4, "session_start_limit": {"total": 10, "remaining": 7, "reset_after": 500, "max_concurrency": 16}})
    assert (info.url, info.shards, info.total, info.remaining, info.reset_after, info.max_concurrency) == ("wss://x", 4, 10, 7, 500, 16)


def test_gateway_bot_has_safe_defaults():
    info = GatewayBot({})
    assert info.url == "wss://gateway.discord.gg" and info.shards == 1 and info.max_concurrency == 1


#===| Shard |===#
def test_shard_has_its_own_rest_client_and_gateway():
    manager = ShardManager(object())
    a = Shard(manager, "client", 0, 2, "T", Intents(), "wss://u")
    b = Shard(manager, "client", 1, 2, "T", Intents(), "wss://u")
    assert (a.shard_id, a.shard_count, a.url) == (0, 2, "wss://u")
    assert a.restapi is not b.restapi and a.geteway is not b.geteway
    assert a.geteway.shard is a and a.restapi.token == "T"
    assert a.ready is False and a.error is None


def test_shard_owns_the_guilds_that_hash_to_it():
    manager = ShardManager(object())
    shard = Shard(manager, None, 1, 4, "T", Intents(), "u")
    assert shard.owns((5 << 22) + 99) and not shard.owns((6 << 22) + 99)
    assert [i for i in range(8) if shard.owns(i << 22)] == [1, 5]


def test_shard_latency_comes_from_its_gateway():
    shard = Shard(ShardManager(object()), None, 0, 1, "T", Intents(), "u")
    assert shard.latency is None
    shard.geteway.rtt = 0.25
    assert shard.latency == 0.25


def test_shard_fail_records_the_error_and_stops_the_manager():
    manager = ShardManager(object())
    manager.stop = aio.Event()
    shard = Shard(manager, None, 0, 1, "T", Intents(), "u")
    shard.fail(4014, "x")
    assert isinstance(shard.error, StylecordException) and "privileged intents" in str(shard.error)
    assert manager.stop.is_set() and manager.error is None


def test_shard_fail_with_an_unknown_code_still_has_a_message():
    manager = ShardManager(object())
    manager.stop = aio.Event()
    shard = Shard(manager, None, 0, 1, "T", Intents(), "u")
    shard.fail(4999)
    assert "closed the connection" in str(shard.error)


def test_shard_close_closes_its_gateway_and_its_rest_client():
    shard = Shard(ShardManager(object()), None, 0, 1, "T", Intents(), "u")
    run(shard.close())
    assert shard.geteway.log == [("close",)] and shard.restapi.closed


def test_shard_repr():
    assert "id=3" in repr(Shard(ShardManager(object()), None, 3, 4, "T", Intents(), "u"))


#===| ShardManager.start |===#
def test_the_recommended_shard_count_is_used_when_none_is_given():
    manager = start(ShardManager(object()))
    assert manager.shard_count == 2
    assert [s.shard_id for s in manager] == [0, 1] and len(manager) == 2
    assert {s.shard_count for s in manager} == {2}
    assert {s.url for s in manager} == {"wss://gateway.discord.gg"}


def test_an_explicit_shard_count_wins():
    manager = start(ShardManager(object(), shard_count=5))
    assert manager.shard_count == 5 and len(manager) == 5


def test_shard_ids_run_only_that_slice():
    manager = start(ShardManager(object(), shard_count=8, shard_ids=[2, 5]))
    assert [s.shard_id for s in manager] == [2, 5] and manager.shard_count == 8
    assert manager.get(5) is manager.shards[1] and manager.get(0) is None
    assert manager.main.shard_id == 2


def test_shard_ids_out_of_range_are_rejected():
    with pytest.raises(BadArgument):
        start(ShardManager(object(), shard_count=2, shard_ids=[2]))
    with pytest.raises(BadArgument):
        start(ShardManager(object(), shard_count=2, shard_ids=[-1]))


def test_shard_count_must_be_positive():
    with pytest.raises(BadArgument):
        ShardManager(object(), shard_count=0)


def test_not_enough_identifies_left_is_a_clear_error():
    FakeRest.gateway = gateway(remaining=1, reset_after=3_600_000)
    with pytest.raises(StylecordException, match="Not enough IDENTIFYs"):
        start(ShardManager(object()))
    assert FakeWS.instances == []


def test_the_token_reaches_every_rest_client_and_gateway_as_a_plain_str():
    class Tok(str):
        pass

    manager = ShardManager(object())
    run(manager.start(Tok("TOKEN"), Intents.all()))
    assert {type(r.token) for r in FakeRest.instances} == {str}
    assert all(ws.log[0] == ("connect", "TOKEN") for ws in FakeWS.instances)


def test_the_bootstrap_rest_client_is_closed_and_each_shard_keeps_its_own():
    manager = start(ShardManager(object()))
    bootstrap, *owned = FakeRest.instances
    assert bootstrap.closed is True
    assert [s.restapi for s in manager] == owned and not any(r.closed for r in owned)


def test_the_gateway_lookup_retries(monkeypatch):
    sleeps = []

    async def fast(delay):
        sleeps.append(delay)

    monkeypatch.setattr(aio, "sleep", fast)
    FakeRest.failures = 2
    manager = start(ShardManager(object(), shard_count=1))
    assert len(manager) == 1 and len(sleeps) == 2


def test_the_gateway_lookup_gives_up_after_three_attempts(monkeypatch):
    async def fast(delay):
        pass

    monkeypatch.setattr(aio, "sleep", fast)
    FakeRest.failures = 9
    with pytest.raises(OSError):
        start(ShardManager(object()))


#===| identify buckets |===#
def test_identifies_in_the_same_bucket_are_five_seconds_apart(monkeypatch):
    sleeps = []
    clock = [100.0]

    async def fake_sleep(delay):
        sleeps.append(round(delay, 3))
        clock[0] += delay

    monkeypatch.setattr(aio, "sleep", fake_sleep)
    monkeypatch.setattr(shards_mod.time, "monotonic", lambda: clock[0])
    manager = start(ShardManager(object(), shard_count=3))
    assert sleeps == [5.0, 5.0]
    assert [b.ready_at for b in manager.buckets] == [pytest.approx(115.0)]


def test_different_buckets_do_not_wait_for_each_other(monkeypatch):
    FakeRest.gateway = gateway(max_concurrency=2)
    sleeps = []

    async def fake_sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(aio, "sleep", fake_sleep)
    manager = start(ShardManager(object(), shard_count=4))
    assert len(manager.buckets) == 2 and manager.max_concurrency == 2
    assert len(sleeps) == 2


def test_the_first_identify_does_not_wait():
    sleeps = []
    manager = ShardManager(object())
    manager.max_concurrency, manager.buckets = 1, [Bucket()]
    shard = Shard(manager, None, 0, 1, "T", Intents(), "u")
    started = time.monotonic()
    run(manager.wait_identify(shard))
    assert time.monotonic() - started < 0.5
    assert manager.buckets[0].ready_at > time.monotonic()


def test_shards_map_to_buckets_by_modulo():
    manager = ShardManager(object())
    manager.max_concurrency, manager.buckets = 2, [Bucket(), Bucket()]
    manager.shards = [Shard(manager, None, i, 4, "T", Intents(), "u") for i in range(4)]

    async def go():
        for shard in manager.shards[:3]:
            await manager.wait_identify(shard)

    start_time = time.monotonic()
    manager.buckets[0].ready_at = manager.buckets[1].ready_at = 0
    run(go())
    assert time.monotonic() - start_time < 6.5
    assert manager.buckets[1].ready_at < manager.buckets[0].ready_at


#===| lookups |===#
def test_for_guild_picks_the_owner_or_falls_back_to_the_first_shard():
    manager = start(ShardManager(object(), shard_count=4, shard_ids=[1, 2]))
    assert manager.shard_id_for((6 << 22) + 1) == 2
    assert manager.for_guild((6 << 22) + 1).shard_id == 2
    assert manager.for_guild((7 << 22)).shard_id == 1
    assert manager.restapi is manager.shards[0].restapi


def test_shards_that_did_not_start_raise_a_clear_error():
    manager = ShardManager(object())
    with pytest.raises(StylecordException):
        manager.main
    with pytest.raises(StylecordException):
        manager.restapi


def test_average_latency_ignores_shards_without_one():
    manager = start(ShardManager(object(), shard_count=3))
    assert manager.latency is None
    manager.shards[0].geteway.rtt, manager.shards[1].geteway.rtt = 0.1, 0.3
    assert manager.latency == pytest.approx(0.2)


def test_error_reports_the_first_failed_shard():
    manager = start(ShardManager(object()))
    assert manager.error is None
    manager.shards[1].fail(4011, None)
    assert "Sharding required" in str(manager.error) and manager.stop.is_set()


#===| broadcast |===#
def test_set_status_and_ping():
    manager = start(ShardManager(object(), shard_count=2))
    a = Activity("x")
    run(manager.set_status([a], Status.dnd))
    assert all(ws.log[-1] == ("status", [a], Status.dnd) for ws in FakeWS.instances)
    run(manager.set_status([a], Status.idle, 1))
    assert FakeWS.instances[0].log[-1][2] == Status.dnd and FakeWS.instances[1].log[-1][2] == Status.idle
    FakeWS.instances[0].rtt, FakeWS.instances[1].rtt = 0.2, 0.4
    assert run(manager.ping(5)) == pytest.approx(0.3) and run(manager.ping(5, 0)) == 0.2
    with pytest.raises(BadArgument):
        run(manager.ping(5, 9))


def test_close_closes_every_shard_even_if_one_fails():
    manager = start(ShardManager(object(), shard_count=3))

    async def boom():
        raise RuntimeError("x")

    manager.shards[0].close = boom
    run(manager.close())
    assert [ws.log[-1] for ws in FakeWS.instances[1:]] == [("close",), ("close",)]


def test_manager_repr():
    assert "count=2" in repr(start(ShardManager(object())))


#===| protocol |===#
def test_identify_payload_carries_the_shard_pair():
    class S:
        shard_id, shard_count = 3, 8

    payload = protocol.Payloads.identify("T", Intents(), S())
    assert payload["d"]["shard"] == [3, 8] and payload["d"]["token"] == "T"


def test_identify_payload_without_a_shard_has_no_shard_field():
    assert "shard" not in protocol.Payloads.identify("T", Intents())["d"]
