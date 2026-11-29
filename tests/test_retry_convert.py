import asyncio
import json
import types as pytypes

import pytest

from stylecord._shareability import aio
from stylecord._utils import convert
from stylecord.errors.discord_errors import NotFound
from stylecord.errors.errors import BadArgument
from stylecord.errors.exceptions import StylecordException
from stylecord.ext.decorators.retry import retry


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def instant_sleep(monkeypatch):
    waits = []
    real = asyncio.sleep

    async def fake(delay):
        waits.append(delay)
        await real(0)

    monkeypatch.setattr(aio, "sleep", fake)
    return waits


#===| retry |===#
def test_retry_returns_on_first_success():
    calls = []

    @retry(max_attempts=3)
    async def f():
        calls.append(1)
        return "ok"

    assert run(f()) == "ok" and calls == [1]


def test_retry_retries_then_succeeds(instant_sleep):
    calls = []

    @retry(max_attempts=3, base_delay=1, jitter=False)
    async def f():
        calls.append(1)
        if len(calls) < 3:
            raise ValueError("nope")
        return "ok"

    assert run(f()) == "ok"
    assert len(calls) == 3
    assert instant_sleep == [1, 2]


def test_retry_gives_up_and_reraises_the_last_error():
    calls = []

    @retry(max_attempts=3, jitter=False)
    async def f():
        calls.append(1)
        raise ValueError(len(calls))

    with pytest.raises(ValueError) as info:
        run(f())
    assert str(info.value) == "4" and len(calls) == 4


@pytest.mark.xfail(strict=True, reason="max_attempts=3 runs the function 4 times (1 call + 3 retries) and logs 'attempt 3/3 ... Retry' before the 4th call")
def test_retry_max_attempts_bounds_total_calls():
    calls = []

    @retry(max_attempts=3, jitter=False)
    async def f():
        calls.append(1)
        raise ValueError

    with pytest.raises(ValueError):
        run(f())
    assert len(calls) == 3


def test_retry_only_catches_listed_exceptions():
    calls = []

    @retry(max_attempts=5, exceptions=(KeyError,))
    async def f():
        calls.append(1)
        raise ValueError("fatal")

    with pytest.raises(ValueError):
        run(f())
    assert len(calls) == 1


def test_retry_delay_is_capped(instant_sleep):
    @retry(max_attempts=5, base_delay=1, max_delay=3, factor=2, jitter=False)
    async def f():
        raise ValueError

    with pytest.raises(ValueError):
        run(f())
    assert instant_sleep == [1, 2, 3, 3, 3]


def test_retry_jitter_never_exceeds_the_delay(instant_sleep):
    @retry(max_attempts=6, base_delay=2, max_delay=2, jitter=True)
    async def f():
        raise ValueError

    with pytest.raises(ValueError):
        run(f())
    assert all(0 <= d <= 2 for d in instant_sleep) and len(instant_sleep) == 6


def test_retry_preserves_name_and_works_on_methods():
    class Thing:
        @retry(max_attempts=2, jitter=False)
        async def method(self, x):
            """doc"""
            return x * 2

    assert Thing.method.__name__ == "method" and Thing.method.__doc__ == "doc"
    assert run(Thing().method(4)) == 8


def test_retry_does_not_swallow_cancellation():
    @retry(max_attempts=5)
    async def f():
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        run(f())


def test_retry_rejects_the_delay_keyword_used_by_the_codebase():
    """client.py and geteway.pyx call retry(max_attempts=3, delay=(1, 30)); that keyword does not exist."""
    with pytest.raises(TypeError):
        retry(max_attempts=3, delay=(1, 30))


#===| convert: pure helpers |===#
def test_match_id_accepts_mentions_and_raw_ids():
    assert convert.match_id("<@!123>", convert.USER_MENTION) == "123"
    assert convert.match_id(" <@123> ", convert.USER_MENTION) == "123"
    assert convert.match_id("<#9>", convert.CHANNEL_MENTION) == "9"
    assert convert.match_id("<@&5>", convert.ROLE_MENTION) == "5"
    assert convert.match_id("175928847299117063", convert.USER_MENTION) == "175928847299117063"
    assert convert.match_id("12", convert.USER_MENTION) is None
    assert convert.match_id("<#9>", convert.USER_MENTION) is None


def test_emoji_regex():
    m = convert.EMOJI_MENTION.match("<a:wave:123>")
    assert m.groups() == ("a", "wave", "123")
    assert convert.EMOJI_MENTION.match("<:x:1>") is None


def test_fail_builds_a_bad_argument():
    exc = convert.fail("User", "bob", "why")
    assert isinstance(exc, BadArgument) and "User 'bob' not found." in str(exc)


def test_require_guild():
    guild = object()
    assert convert.require_guild(pytypes.SimpleNamespace(guild=guild), "x") is guild
    with pytest.raises(BadArgument):
        convert.require_guild(pytypes.SimpleNamespace(guild=None), "x")
    with pytest.raises(BadArgument):
        convert.require_guild(object(), "x")


#===| convert: lookups against a REST client that returns dicts |===#
class DictRest:
    def __init__(self):
        self.calls = []

    async def fetch_channel(self, cid):
        self.calls.append(("channel", cid))
        if cid == "404":
            raise NotFound("x")
        return {"id": cid, "type": 0}

    async def fetch_user(self, uid):
        return {"id": uid, "username": "u"}

    async def fetch_member(self, gid, uid):
        return {"user": {"id": uid}}

    async def fetch_guild(self, gid):
        return {"id": gid, "name": "g"}


CTX = pytypes.SimpleNamespace(guild=pytypes.SimpleNamespace(id=1))


@pytest.fixture
def dict_rest():
    rest = DictRest()
    return pytypes.SimpleNamespace(guild=pytypes.SimpleNamespace(id=1), _restapi=rest, rest=rest)


def test_find_lookups_succeed_when_the_client_returns_dicts(dict_rest):
    ctx = dict_rest
    assert run(convert.find_channel_data(ctx, "<#5>"))["id"] == "5"
    assert run(convert.find_user_data(ctx, "<@7>"))["id"] == "7"
    assert run(convert.find_member_data(ctx, "<@7>"))["user"]["id"] == "7"
    assert run(convert.find_guild_data(ctx, "123"))["name"] == "g"


def test_find_lookups_turn_not_found_into_bad_argument(dict_rest):
    with pytest.raises(BadArgument):
        run(convert.find_channel_data(dict_rest, "<#404>"))


def test_find_user_requires_a_mention_or_id():
    with pytest.raises(BadArgument):
        run(convert.find_user_data(CTX, "bob"))


def test_member_and_channel_names_need_a_guild():
    with pytest.raises(BadArgument):
        run(convert.find_member_data(pytypes.SimpleNamespace(guild=None), "bob"))
    with pytest.raises(BadArgument):
        run(convert.find_channel_data(pytypes.SimpleNamespace(guild=None), "general"))


def test_search_member_data_without_guild_or_query_is_none():
    assert run(convert.search_member_data(pytypes.SimpleNamespace(guild=None), "x")) is None
    assert run(convert.search_member_data(CTX, "  @ ")) is None


def test_a_context_without_restapi_cannot_convert():
    with pytest.raises(StylecordException):
        run(convert.find_channel_data(CTX, "<#5>"))
    with pytest.raises(StylecordException):
        convert.rest_of(None)


def test_find_lookups_work_with_what_the_real_rest_client_returns():
    from stylecord.models.channel import TextChannel
    from stylecord.models.guild import Guild
    from stylecord.models.user import Member, User

    class ModelRest:
        async def fetch_channel(self, cid, force=False):
            return TextChannel({"id": cid, "type": 0, "name": "g"})

        async def fetch_user(self, uid, force=False):
            return User({"id": uid, "username": "u"})

        async def fetch_member(self, gid, uid, force=False):
            return Member({"user": {"id": uid, "username": "u"}, "roles": []})

        async def fetch_guild(self, gid, force=False):
            return Guild({"id": gid, "name": "g"})

    ctx = pytypes.SimpleNamespace(guild=pytypes.SimpleNamespace(id=1), _restapi=ModelRest())
    assert run(convert.find_channel_data(ctx, "<#5>"))["id"] == "5"
    assert run(convert.find_user_data(ctx, "<@7>"))["id"] == "7"
    assert run(convert.find_member_data(ctx, "<@7>"))["user"]["id"] == "7"
    assert run(convert.find_guild_data(ctx, "123"))["id"] == "123"


def _real_ctx(monkeypatch_or_none=None):
    from stylecord._connection import restapi
    from stylecord.models.intents import Intents

    rest = restapi.DiscordRESTClient("TEST-TOKEN", Intents.all())
    return pytypes.SimpleNamespace(guild=pytypes.SimpleNamespace(id=1), _restapi=rest)


def test_get_json_uses_the_rest_client_of_the_context(stub_models, monkeypatch):
    import httpx

    seen = []

    async def handler(request):
        seen.append(request)
        return httpx.Response(200, json=[{"id": "1"}])

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    ctx = _real_ctx()
    assert run(convert._get_json(ctx._restapi, "/guilds/1/channels", limit=3)) == [{"id": "1"}]
    assert seen[0].headers["Authorization"] == "Bot TEST-TOKEN"
    assert seen[0].url.params["limit"] == "3"


def test_channel_and_guild_name_lookups_use_the_context_cache(stub_models):
    ctx = _real_ctx()
    manager = ctx._restapi._manager
    run(manager.parse_channel({"id": "5", "guild_id": "1", "name": "general", "type": 0}))
    run(manager.parse_guild({"id": "1", "name": "Some Name"}))
    assert run(convert.find_channel_data(ctx, "#general"))["id"] == "5"
    assert run(convert.find_guild_data(ctx, "some name"))["id"] == "1"
    with pytest.raises(BadArgument):
        run(convert.find_guild_data(ctx, "other"))
