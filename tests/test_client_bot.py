import asyncio
import inspect
import sys
import types as pytypes

import pytest

from stylecord import client as client_mod
from stylecord._connection import shards as shards_mod
from stylecord._shareability import aio, runner
from stylecord.errors import errors
from stylecord.errors.exceptions import StylecordException
from stylecord.ext.commands.bot import Bot
from stylecord.ext.commands.cogs import Cog
from stylecord.ext.commands.context import Context
from stylecord.ext.commands.decorators import command, listener
from stylecord.ext.commands.token_view import TokenView
from stylecord.models.activity import Activity
from stylecord.models.guild import Guild
from stylecord.models.intents import Intents
from stylecord.models.message import Message
from stylecord.models.status import Status

UID = "175928847299117063"
USER = {"id": UID, "username": "neo", "global_name": "Neo"}


def run(coro):
    return asyncio.run(coro)


def make_msg(content, mid="9"):
    return Message({"id": mid, "content": content, "author": USER})


#===| TokenView / decorators |===#
def test_token_view_tokens_and_rest():
    tv = TokenView("  !ping   a  b\tc  rest of it ")
    assert [tv.next_token() for _ in range(3)] == ["!ping", "a", "b"]
    assert tv.read_rest() == "c  rest of it "
    assert tv.next_token() is None


def test_token_view_empty():
    assert TokenView("").next_token() is None
    assert TokenView("   ").read_rest() == ""


def test_command_decorator_metadata():
    @command(name="x", aliases=["y"], prefix="?", prefixes=["!"])
    def f(ctx):
        pass

    assert f.__stylecord_command__ == {"name": "x", "aliases": ["y"], "prefixes": ["!", "?"]}


def test_command_decorator_defaults():
    @command()
    def hello(ctx):
        pass

    assert hello.__stylecord_command__ == {"name": "hello", "aliases": [], "prefixes": []}


def test_listener_decorator():
    @listener()
    def on_ready(self):
        pass

    @listener("on_x")
    def other(self):
        pass

    assert on_ready.__stylecord_listener__ == "on_ready" and other.__stylecord_listener__ == "on_x"


#===| Client |===#
def new_client():
    return client_mod.Client(Intents.all())


def test_client_requires_intents_instance():
    with pytest.raises(TypeError):
        client_mod.Client("nope")


@pytest.mark.xfail(strict=True, reason="Client(intents=None) is the declared default but raises TypeError")
def test_client_default_intents():
    client_mod.Client()


def test_event_decorator_forms():
    c = new_client()

    @c.event
    async def on_a():
        pass

    @c.event("on_b")
    async def whatever():
        pass

    @c.event()
    async def on_c():
        pass

    @c.event(mode="thread")
    def on_d():
        pass

    assert set(c.events) == {"on_a", "on_b", "on_c", "on_d"}
    assert not hasattr(on_a, "_mode") and on_d._mode == "thread"


def test_dispatch_runs_handler_with_arguments():
    seen = []

    async def go():
        c = new_client()

        @c.event
        async def on_thing(a, b=None):
            seen.append((a, b))

        async with aio.open_scope():
            await c.dispatch("on_thing", 1, b=2)
            await asyncio.sleep(0.05)
            await c.dispatch("on_unknown")

    run(go())
    assert seen == [(1, 2)]


def test_dispatch_thread_mode():
    import threading

    seen = []

    async def go():
        c = new_client()

        @c.event(mode="thread")
        def on_thing():
            seen.append(threading.current_thread() is threading.main_thread())

        async with aio.open_scope():
            await c.dispatch("on_thing")
            await asyncio.sleep(0.2)

    try:
        run(go())
    finally:
        runner.shutdown()
    assert seen == [False]


def test_handler_errors_are_logged_not_raised(caplog):
    async def go():
        c = new_client()

        @c.event
        async def on_boom():
            raise RuntimeError("kaput")

        async with aio.open_scope():
            await c.dispatch("on_boom")
            await asyncio.sleep(0.05)

    run(go())
    assert any("on_boom" in r.getMessage() and "kaput" in r.getMessage() for r in caplog.records)


def test_handle_ready_populates_state_and_dispatches():
    seen = []

    async def go():
        c = new_client()

        @c.event
        async def on_ready():
            seen.append(c.user.name)

        async with aio.open_scope():
            await c.handle_ready({"t": "READY", "s": 1, "op": 0, "d": {
                "v": 10, "user": {**USER, "verified": True}, "session_id": "S",
                "resume_gateway_url": "wss://x", "application": {"id": "1"}, "guilds": [{"id": "1"}]}})
            await asyncio.sleep(0.05)
        return c

    c = run(go())
    assert seen == ["neo"]
    assert (c.v, c.s, c.t, c.op, c._session_id) == (10, 1, "READY", 0, "S")
    assert c.resume_gateway_url == "wss://x" and c.application == {"id": "1"}
    assert c.guilds == []


def test_handle_ready_with_empty_payload():
    async def go():
        c = new_client()
        await c.handle_ready({"d": {}})

    with pytest.raises(AttributeError):
        run(go())


def test_handle_pong_sets_latency_and_dispatches():
    seen = []

    async def go():
        c = new_client()

        @c.event
        async def on_pong(ping):
            seen.append(ping)

        async with aio.open_scope():
            await c.handle_pong(0.123)
            await asyncio.sleep(0.05)
        return c

    assert run(go()).latency == 0.123
    assert seen == [0.123]


def test_handle_message_dispatches_message_object():
    seen = []

    async def go():
        c = new_client()

        @c.event
        async def on_message(m):
            seen.append(m.content)

        async with aio.open_scope():
            await c.handle_message({"d": {"id": "1", "content": "yo", "author": USER}})
            await asyncio.sleep(0.05)

    run(go())
    assert seen == ["yo"]


@pytest.mark.parametrize("method,args", [
    ("fetch_channel", (1,)), ("fetch_guild", (1,)), ("fetch_members", (1,)), ("fetch_member", (1, 2)),
])
def test_fetch_requires_intents(method, args):
    c = client_mod.Client(Intents())
    with pytest.raises(errors.MissingIntent):
        run(getattr(c, method)(*args))


def test_prioritize_activity():
    c = new_client()
    a, b, d = Activity("a"), Activity("b"), Activity("d")
    assert [x.name for x in c.prioritize_activity([a, b, d], b)] == ["b", "a", "d"]


def test_client_repr_after_ready():
    c = new_client()
    c.s = 3
    assert "Client" in repr(c)


def test_client_repr_before_ready():
    assert "Client" in repr(new_client())


#===| shards on the client |===#
class FakeShardRest:
    def __init__(self, tag):
        self.tag = tag
        self.calls = []

    async def fetch_guild(self, gid, force=False):
        self.calls.append(("guild", gid, force))
        return Guild({"id": gid, "name": self.tag})

    async def fetch_channel(self, cid, force=False):
        self.calls.append(("channel", cid, force))
        return self.tag

    async def fetch_all_members(self, gid, force=False):
        self.calls.append(("members", gid, force))
        return [self.tag]

    async def fetch_member(self, gid, uid, force=False):
        self.calls.append(("member", gid, uid, force))
        return self.tag


class FakeShard:
    def __init__(self, shard_id, shard_count, tag=None):
        self.shard_id, self.shard_count = shard_id, shard_count
        self.ready = False
        self.latency = None
        self.restapi = FakeShardRest(tag or f"rest{shard_id}")
        self.sent = []

    async def set_status(self, activities, status):
        self.sent.append(("status", activities, status))

    async def ping(self, timeout):
        self.sent.append(("ping", timeout))
        return self.latency


def sharded_client(count=2):
    c = new_client()
    c.shards.shard_count = count
    c.shards.shards = [FakeShard(i, count) for i in range(count)]
    return c


def guild_for_shard(shard_id, count=2):
    return (((1 << 22) * 0) + (shard_id << 22)) or (count << 22)


def test_fetch_guild_returns_the_guild_from_the_shard_that_owns_it():
    c = sharded_client()
    gid = 1 << 22
    guild = run(c.fetch_guild(gid))
    assert isinstance(guild, Guild) and guild.name == "rest1"
    assert c.shards.shards[1].restapi.calls == [("guild", str(gid), False)]
    assert c.shards.shards[0].restapi.calls == []


def test_fetch_members_and_member_use_the_shard_of_the_guild():
    c = sharded_client()
    assert run(c.fetch_members(2 << 22, True)) == ["rest0"]
    assert run(c.fetch_member(3 << 22, 5)) == "rest1"


def test_fetch_channel_without_guild_uses_the_first_shard():
    assert run(sharded_client().fetch_channel(5)) == "rest0"


def test_fetch_before_the_shards_start_is_a_clear_error():
    with pytest.raises(StylecordException):
        run(new_client().fetch_channel(5))


def test_client_shard_arguments_and_properties():
    c = client_mod.Client(Intents.all(), shard_count=4, shard_ids=[1, 3])
    assert c.shard_count == 4 and c.shards.shard_ids == [1, 3]
    assert client_mod.Client(Intents.all()).shard_count is None
    assert c.shard_id_for((6 << 22) + 12) == 2


def test_bot_accepts_and_forwards_the_shard_arguments():
    bot = Bot(prefix="!", intents=Intents.all(), shard_count=2, shard_ids=[0])
    assert bot.shard_count == 2 and bot.shards.shard_ids == [0]


def test_latencies_and_get_shard():
    c = sharded_client()
    c.shards.shards[0].latency = 0.1
    assert c.latencies == [(0, 0.1), (1, None)]
    assert c.get_shard(1) is c.shards.shards[1] and c.get_shard(7) is None


def test_set_status_reaches_every_shard_or_only_the_chosen_one():
    c = sharded_client()
    a = Activity("x")
    run(c.set_status(a, Status.dnd))
    assert [s.sent for s in c.shards.shards] == [[("status", [a], Status.dnd)]] * 2
    run(c.set_status(a, Status.idle, shard_id=1))
    assert len(c.shards.shards[0].sent) == 1 and len(c.shards.shards[1].sent) == 2
    with pytest.raises(errors.BadArgument):
        run(c.set_status(a, shard_id=9))


def test_ping_averages_the_shards_or_asks_one():
    c = sharded_client()
    c.shards.shards[0].latency, c.shards.shards[1].latency = 0.2, 0.4
    assert run(c.ping(5)) == pytest.approx(0.3)
    assert run(c.ping(5, shard_id=1)) == 0.4
    c.shards.shards[0].latency = c.shards.shards[1].latency = None
    assert run(c.ping(5)) is None


def test_cycle_status_rotates_activities(monkeypatch):
    calls = []

    class Cycle(FakeShard):
        async def set_status(self, activities, status):
            calls.append([a.name for a in activities])
            if len(calls) == 3:
                raise asyncio.CancelledError

    monkeypatch.setattr(aio, "sleep", lambda d: asyncio.sleep(0))
    c = new_client()
    c.shards.shards = [Cycle(0, 1)]
    with pytest.raises(asyncio.CancelledError):
        run(c.cycle_status([Activity("a"), Activity("b")], next_status=0))
    assert calls == [["a", "b"], ["b", "a"], ["a", "b"]]


def test_ready_per_shard_then_on_ready_once_when_all_are_ready():
    seen = []

    async def go():
        c = sharded_client()

        @c.event
        async def on_shard_ready(shard_id):
            seen.append(("shard", shard_id))

        @c.event
        async def on_ready():
            seen.append("ready")

        ready = {"t": "READY", "s": 1, "op": 0, "d": {"v": 10, "user": USER, "session_id": "S"}}
        async with aio.open_scope():
            await c.handle_ready(ready, c.shards.shards[0])
            await asyncio.sleep(0.02)
            seen.append("--")
            await c.handle_ready(ready, c.shards.shards[1])
            await asyncio.sleep(0.02)
            await c.handle_ready(ready, c.shards.shards[1])
            await asyncio.sleep(0.02)
            c.shards.shards[1].ready = False
            await c.handle_ready(ready, c.shards.shards[1])
            await asyncio.sleep(0.02)

    run(go())
    assert seen == [("shard", 0), "--", ("shard", 1), "ready", ("shard", 1), ("shard", 1), "ready"]


def test_only_the_first_shard_sets_the_client_session():
    async def go():
        c = sharded_client()
        async with aio.open_scope():
            await c.handle_ready({"d": {"user": USER, "session_id": "ONE"}}, c.shards.shards[1])
            first = c._session_id
            await c.handle_ready({"d": {"user": USER, "session_id": "ZERO"}}, c.shards.shards[0])
        return first, c._session_id

    assert run(go()) == (None, "ZERO")


def test_pong_from_a_shard_updates_the_average_latency():
    async def go():
        c = sharded_client()
        c.shards.shards[0].latency, c.shards.shards[1].latency = 0.1, 0.3
        async with aio.open_scope():
            await c.handle_pong(0.1, c.shards.shards[0])
        return c.latency

    assert run(go()) == pytest.approx(0.2)


def test_message_is_built_with_the_restapi_and_id_of_its_shard():
    seen = []

    async def go():
        c = sharded_client()

        @c.event
        async def on_message(m):
            seen.append(m)

        async with aio.open_scope():
            await c.handle_message({"d": {"id": "1", "content": "yo", "author": USER, "channel_id": "5", "guild_id": "6"}}, c.shards.shards[1])
            await asyncio.sleep(0.05)

    run(go())
    (m,) = seen
    assert m.shard_id == 1 and m._restapi is sharded_rest(m)
    assert m.channel == "rest1" and m.guild.name == "rest1"


def sharded_rest(message):
    return message._restapi


def test_bot_handle_message_also_gets_the_shard():
    seen = []

    async def go():
        bot = new_bot()
        bot.shards.shards = [FakeShard(0, 2), FakeShard(1, 2)]

        @bot.event
        async def on_message(m):
            seen.append((m.shard_id, m._restapi.tag))

        async with aio.open_scope():
            await bot.handle_message({"d": {"id": "1", "content": "x", "author": USER}}, bot.shards.shards[1])
            await asyncio.sleep(0.05)

    run(go())
    assert seen == [(1, "rest1")]


def test_context_keeps_the_restapi_and_shard_of_its_message():
    rest = FakeShardRest("r")
    msg = Message({"id": "9", "content": "x", "author": USER}, restapi=rest)
    msg.shard_id = 3
    ctx = Context(msg)
    assert ctx._restapi is rest and ctx.shard_id == 3


#===| Client.start / run |===#
class FakeWS:
    instances = []

    def __init__(self, client, shard):
        self.client = client
        self.shard = shard
        self.events = []
        self.rtt = 0.0
        FakeWS.instances.append(self)

    async def connect(self, token, intents):
        self.events.append(("connect", str(token), intents))
        aio.spawn(self._later())

    async def _later(self):
        await aio.sleep(0.05)
        self.shard.manager.stop.set()

    async def close(self):
        self.events.append(("close",))


class FakeRestClient:
    instances = []
    gateway = {"url": "wss://gateway.discord.gg", "shards": 1,
               "session_start_limit": {"total": 1000, "remaining": 1000, "reset_after": 0, "max_concurrency": 1}}

    def __init__(self, token, intents):
        self.token, self.closed = token, False
        FakeRestClient.instances.append(self)

    async def fetch_gateway_bot(self):
        return dict(FakeRestClient.gateway)

    async def close(self):
        self.closed = True


@pytest.fixture
def fake_gateway(monkeypatch):
    FakeWS.instances.clear()
    FakeRestClient.instances.clear()
    monkeypatch.setattr(shards_mod.geteway, "DiscordWebSocket", FakeWS)
    monkeypatch.setattr(shards_mod.restapi, "DiscordRESTClient", FakeRestClient)
    monkeypatch.setattr(client_mod.Token, "_check_token", staticmethod(lambda token: True))
    return FakeWS


GOOD = "A" * 59


def test_start_runs_setup_hook_connects_waits_and_closes(fake_gateway):
    order = []

    class Mine(client_mod.Client):
        async def setup_hook(self):
            order.append("setup")

    c = Mine(Intents.all())
    run(c.start(GOOD))
    (ws,) = fake_gateway.instances
    assert order == ["setup"]
    assert [e[0] for e in ws.events] == ["connect", "close"]
    assert ws.events[0][1] == GOOD
    assert all(rest.closed for rest in FakeRestClient.instances)


def test_start_shuts_runner_down_even_on_failure(fake_gateway, monkeypatch):
    closed = []
    monkeypatch.setattr(runner, "shutdown", lambda: closed.append(True))

    async def boom(self, token, intents):
        raise RuntimeError("no network")

    monkeypatch.setattr(FakeWS, "connect", boom)
    with pytest.raises(RuntimeError):
        run(new_client().start(GOOD))
    assert closed == [True]
    assert fake_gateway.instances[0].events == [("close",)]
    assert all(rest.closed for rest in FakeRestClient.instances)


def test_start_rejects_invalid_token_before_connecting(fake_gateway, monkeypatch):
    monkeypatch.setattr(client_mod.Token, "_check_token", staticmethod(lambda token: False))
    with pytest.raises(errors.InvalidTokenError):
        run(new_client().start(GOOD))
    assert fake_gateway.instances == []


def test_run_returns_quietly_on_keyboard_interrupt(monkeypatch):
    def interrupted(main, *args):
        raise KeyboardInterrupt

    monkeypatch.setattr(aio, "run", interrupted)
    new_client().run("x")


def test_run_drives_start_on_asyncio(fake_gateway):
    new_client().run(GOOD)
    assert len(fake_gateway.instances) == 1


def test_start_builds_one_shard_per_recommended_shard_with_its_own_rest_and_gateway(fake_gateway, monkeypatch):
    monkeypatch.setitem(FakeRestClient.gateway, "shards", 3)
    c = new_client()
    run(c.start(GOOD))
    assert [s.shard_id for s in c.shards] == [0, 1, 2]
    assert {s.shard_count for s in c.shards} == {3}
    assert len({id(s.restapi) for s in c.shards}) == 3 and len({id(s.geteway) for s in c.shards}) == 3
    assert len(fake_gateway.instances) == 3
    assert c.shard_count == 3


def test_start_stops_and_raises_when_a_shard_fails_for_good(fake_gateway, monkeypatch):
    async def later(self):
        await aio.sleep(0.02)
        self.shard.fail(4014, "Disallowed intents")

    monkeypatch.setattr(FakeWS, "_later", later)
    with pytest.raises(StylecordException, match="Disallowed intents"):
        run(new_client().start(GOOD))
    assert fake_gateway.instances[0].events[-1] == ("close",)


#===| Bot |===#
def new_bot(prefix="!"):
    return Bot(prefix=prefix, intents=Intents.all())


def test_bot_command_registration():
    bot = new_bot()

    @bot.command()
    async def ping(ctx):
        pass

    @bot.command(name="x", aliases=["y"], prefixes=["?"], mode="thread")
    async def other(ctx):
        pass

    assert bot.commands["ping"]["prefixes"] == ["!"]
    assert bot.commands["x"] == {"func": other, "aliases": ["y"], "prefixes": ["?"]}
    assert other._mode == "thread"


async def _process(bot, content):
    await bot.process_commands(make_msg(content))


def test_process_commands_matches_name_alias_and_prefix():
    bot = new_bot()
    seen = []

    @bot.command(aliases=["p"])
    async def ping(ctx):
        seen.append(("ping", type(ctx).__name__))

    @bot.command(prefixes=["?"])
    async def only_q(ctx):
        seen.append("q")

    async def go():
        for text in ["!ping", "!p", "!nothing", "ping", "?only_q", "!only_q", "", "   "]:
            await _process(bot, text)

    run(go())
    assert seen == [("ping", "Context"), ("ping", "Context"), "q"]


def test_process_commands_converts_arguments():
    bot = new_bot()
    seen = []

    class Num:
        @staticmethod
        async def convert(ctx, raw):
            return f"num:{raw}"

    async def twice(ctx, raw):
        return raw * 2

    def shout(raw):
        return raw.upper()

    @bot.command()
    async def cmd(ctx, a: int, b: float, c: str, d: Num, e: shout, f: twice, g, h=5):
        seen.append((a, b, c, d, e, f, g, h))

    run(_process(bot, "!cmd 1 2.5 s n up ab raw"))
    assert seen == [(1, 2.5, "s", "num:n", "UP", "abab", "raw", 5)]


def test_process_commands_conversion_failure_passes_raw_text():
    bot = new_bot()
    seen = []

    @bot.command()
    async def cmd(ctx, a: int):
        seen.append(a)

    run(_process(bot, "!cmd abc"))
    assert seen == ["abc"]


def test_process_commands_varargs_kwargs_and_keyword_only():
    bot = new_bot()
    seen = []

    @bot.command()
    async def many(ctx, *items):
        seen.append(items)

    @bot.command()
    async def kw(ctx, **options):
        seen.append(options)

    @bot.command()
    async def rest(ctx, first, *, text):
        seen.append((first, text))

    async def go():
        await _process(bot, "!many a b c")
        await _process(bot, "!kw a=1 b=2 junk")
        await _process(bot, "!rest one two three  four")

    run(go())
    assert seen == [("a", "b", "c"), {"a": "1", "b": "2"}, ("one", "two three  four")]


def test_missing_arguments_become_none_or_default_silently():
    bot = new_bot()
    seen = []

    @bot.command()
    async def cmd(ctx, a, b="dflt"):
        seen.append((a, b))

    run(_process(bot, "!cmd"))
    assert seen == [(None, "dflt")]


def test_sync_command_in_task_mode_is_rejected_as_the_dcp_specifies():
    """DCP 'runner': mode='task' requires a coroutine. The original awaited func(...) too, so sync commands never worked."""
    from stylecord.errors.exceptions import StylecordException

    bot = new_bot()

    @bot.command()
    def cmd(ctx, a):
        pass

    with pytest.raises(StylecordException):
        run(_process(bot, "!cmd x"))


def test_thread_mode_command_runs_off_the_loop():
    import threading

    bot = new_bot()
    seen = []

    @bot.command(mode="thread")
    def cmd(ctx):
        seen.append(threading.current_thread() is threading.main_thread())

    try:
        run(_process(bot, "!cmd"))
    finally:
        runner.shutdown()
    assert seen == [False]


def test_process_mode_command_receives_no_context(monkeypatch):
    bot = new_bot()
    captured = {}

    async def fake_run(func, *args, mode, **kwargs):
        captured.update(args=args, mode=mode)

    monkeypatch.setattr(runner, "run", fake_run)

    @bot.command(mode="process")
    def cmd(ctx, a):
        pass

    run(_process(bot, "!cmd x"))
    assert captured == {"args": (None, "x"), "mode": "process"}


def test_command_without_prefix_configured_breaks_on_any_message():
    bot = new_bot(prefix=None)

    @bot.command()
    async def cmd(ctx):
        pass

    with pytest.raises(TypeError):
        run(_process(bot, "hello"))


def test_handle_message_runs_commands_unless_on_message_is_defined():
    seen = []

    async def go(define_on_message):
        bot = new_bot()

        @bot.command()
        async def cmd(ctx):
            seen.append("cmd")

        if define_on_message:
            @bot.event
            async def on_message(m):
                seen.append("on_message")

        async with aio.open_scope():
            await bot.handle_message({"d": {"id": "1", "content": "!cmd", "author": USER}})
            await asyncio.sleep(0.05)

    run(go(False))
    run(go(True))
    assert seen == ["cmd", "on_message"]


@pytest.mark.xfail(strict=True, reason="Bot.add_converter has no 'self' and writes to an undefined name 'converters'; invoke() never reads such a registry")
def test_add_converter():
    bot = new_bot()
    bot.add_converter(bytes, lambda raw: raw.encode())


def test_bot_repr_before_ready():
    assert "Bot" in repr(new_bot())


def test_bot_context_wraps_message():
    ctx = Context(make_msg("x"))
    assert ctx.content == "x" and ctx.id == 9


#===| Cogs |===#
def make_cog():
    class Greeter(Cog):
        @command(aliases=["hi"])
        async def hello(self, ctx, name="world"):
            self.last = name

        @Cog.command(prefixes=["?"])
        async def bye(self, ctx):
            pass

        @listener()
        async def on_ready(self):
            pass

        @Cog.listener("on_pong")
        async def pinged(self, ping):
            pass

    return Greeter


def test_cog_load_registers_commands_and_cog():
    bot = new_bot()
    cog = run(make_cog().load(bot))
    assert bot.cogs["Greeter"] is cog
    assert set(bot.commands) == {"hello", "bye"}
    assert bot.commands["hello"]["prefixes"] == ["!"] and bot.commands["bye"]["prefixes"] == ["?"]
    assert bot.commands["hello"]["aliases"] == ["hi"]
    assert set(cog.listeners) == {"on_ready", "on_pong"}


def test_cog_command_runs_bound_to_the_cog_instance():
    bot = new_bot()
    cog = run(make_cog().load(bot))
    run(_process(bot, "!hello Neo"))
    assert cog.last == "Neo"
    run(_process(bot, "!hi"))
    assert cog.last == "world"


@pytest.mark.xfail(strict=True, reason="Cog.load stores listeners as lists in bot.events but Client.dispatch expects one callable: cog listeners never fire")
def test_cog_listener_fires_on_dispatch():
    bot = new_bot()
    cog = run(make_cog().load(bot))
    fired = []

    async def on_ready(self):
        fired.append(1)

    cog.on_ready = on_ready.__get__(cog)
    bot.events["on_ready"] = [cog.on_ready]

    async def go():
        async with aio.open_scope():
            await bot.dispatch("on_ready")
            await asyncio.sleep(0.05)

    run(go())
    assert fired == [1]


@pytest.mark.xfail(strict=True, reason="Cog.load does list.extend on bot.events[name]; an existing @bot.event function there raises AttributeError")
def test_cog_listener_alongside_bot_event():
    bot = new_bot()

    @bot.event
    async def on_ready():
        pass

    run(make_cog().load(bot))


@pytest.mark.xfail(strict=True, reason="Cog.unload iterates 'self.listeners' without .items() (ValueError unpacking the event names)")
def test_cog_unload_removes_everything():
    bot = new_bot()
    cog = run(make_cog().load(bot))
    run(cog.unload())
    assert bot.commands == {} and bot.cogs == {} and bot.events == {}


def test_cog_unload_without_listeners_works():
    class Quiet(Cog):
        @command()
        async def q(self, ctx):
            pass

    bot = new_bot()
    cog = run(Quiet.load(bot))
    run(cog.unload())
    assert bot.commands == {} and bot.cogs == {}


def test_cog_unload_twice_raises_keyerror():
    class Quiet(Cog):
        pass

    bot = new_bot()
    cog = run(Quiet.load(bot))
    run(cog.unload())
    with pytest.raises(KeyError):
        run(cog.unload())


def test_cog_reload_replaces_registration():
    class Quiet(Cog):
        @command()
        async def q(self, ctx):
            pass

    bot = new_bot()
    old = run(Quiet.load(bot))
    run(old.reload())
    assert bot.cogs["Quiet"] is not old and "q" in bot.commands


def test_add_cog_with_setup_function(monkeypatch):
    mod = pytypes.ModuleType("fake_ext_setup")
    got = []
    mod.setup = lambda bot: got.append(bot)
    monkeypatch.setitem(sys.modules, "fake_ext_setup", mod)
    bot = new_bot()
    run(bot.add_cog("fake_ext_setup"))
    assert got == [bot]


def test_add_cog_with_async_setup(monkeypatch):
    mod = pytypes.ModuleType("fake_ext_async")
    got = []

    async def setup(bot):
        got.append(bot)

    mod.setup = setup
    monkeypatch.setitem(sys.modules, "fake_ext_async", mod)
    bot = new_bot()
    run(bot.add_cog("fake_ext_async"))
    assert got == [bot]


def test_add_cog_discovers_cog_subclasses(monkeypatch):
    mod = pytypes.ModuleType("fake_ext_cogs")
    mod.Greeter = make_cog()
    mod.Cog = Cog
    monkeypatch.setitem(sys.modules, "fake_ext_cogs", mod)
    bot = new_bot()
    run(bot.add_cog("fake_ext_cogs"))
    assert "Greeter" in bot.cogs


def test_add_cog_missing_module():
    with pytest.raises(ModuleNotFoundError):
        run(new_bot().add_cog("definitely.not.a.module"))
