import asyncio
import inspect
import json
import time

import httpx
import pytest

from stylecord._connection import restapi
from stylecord.errors import discord_errors, errors
from stylecord.models.intents import Intents


class Api:
    """cdef classes have no __dict__, so the test bookkeeping lives beside the client."""

    def __init__(self, client, state):
        object.__setattr__(self, "_c", client)
        object.__setattr__(self, "state", state)

    def __getattr__(self, name):
        return getattr(self._c, name)


@pytest.fixture
def make_api(monkeypatch, stub_models):
    def factory():
        state = {"calls": [], "handler": lambda request: httpx.Response(200, json={})}

        async def handler(request):
            state["calls"].append(request)
            result = state["handler"](request)
            if inspect.isawaitable(result):
                result = await result
            return result

        real = httpx.AsyncClient
        monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
        return Api(restapi.DiscordRESTClient("TEST-TOKEN", Intents.all()), state)

    return factory


@pytest.fixture
def api(make_api):
    return make_api()


def respond(api, *responses):
    queue = list(responses)

    def handler(request):
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        return item(request) if callable(item) else item

    api.state["handler"] = handler


def run(coro):
    return asyncio.run(coro)


def jr(data, status=200, **headers):
    return httpx.Response(status, json=data, headers=headers)


def test_route_key_keeps_major_parameter_only():
    c = restapi.DiscordRESTClient.__new__(restapi.DiscordRESTClient)
    assert c._route_key("/channels/123/messages/456") == "/channels/123/messages/{id}"
    assert c._route_key("/guilds/9") == "/guilds/9"
    assert c._route_key("/users/@me/guilds") == "/users/@me/guilds"


def test_request_sends_auth_header_and_params(api):
    respond(api, jr({"ok": 1}))
    r = run(api._request("guilds/1", {"limit": 5}))
    request = api.state["calls"][0]
    assert r.json() == {"ok": 1}
    assert request.headers["Authorization"] == "Bot TEST-TOKEN"
    assert request.url.path == "/api/v10/guilds/1"
    assert request.url.params["limit"] == "5"


def test_request_accepts_leading_slash(api):
    respond(api, jr({}))
    run(api._request("/guilds/1"))
    assert api.state["calls"][0].url.path == "/api/v10/guilds/1"


def test_request_retries_after_429_using_retry_after(api):
    respond(api, jr({"retry_after": 0.05, "global": False}, 429), jr({"ok": True}))
    start = time.time()
    r = run(api._request("channels/1"))
    assert r.status_code == 200
    assert len(api.state["calls"]) == 2
    assert time.time() - start >= 0.04


def test_global_429_blocks_every_route(api):
    async def go():
        respond(api, jr({"retry_after": 0.05, "global": True}, 429), jr({}))
        await api._request("channels/1")
        assert api._global_until > 0

    run(go())


def test_429_with_non_json_body_falls_back_to_header(api):
    respond(api, httpx.Response(429, text="oops", headers={"Retry-After": "0.02"}), jr({}))
    assert run(api._request("channels/1")).status_code == 200


def test_gives_up_after_five_rate_limits(api):
    respond(api, jr({"retry_after": 0.001}, 429))
    with pytest.raises(discord_errors.TooManyRequests):
        run(api._request("channels/1"))
    assert len(api.state["calls"]) == 5


def test_remaining_zero_delays_next_request_on_same_route(api):
    respond(api, jr({}, 200, **{"X-RateLimit-Remaining": "0", "X-RateLimit-Reset-After": "0.1"}))

    async def go():
        await api._request("channels/1")
        t0 = time.time()
        await api._request("channels/1")
        return time.time() - t0

    assert run(go()) >= 0.08


def test_different_routes_do_not_wait_for_each_other(api):
    respond(api, jr({}, 200, **{"X-RateLimit-Remaining": "0", "X-RateLimit-Reset-After": "0.3"}))

    async def go():
        await api._request("channels/1")
        t0 = time.time()
        await api._request("guilds/1")
        return time.time() - t0

    assert run(go()) < 0.2


def _concurrency_probe(api):
    gauge = {"now": 0, "max": 0}

    async def handler(request):
        gauge["now"] += 1
        gauge["max"] = max(gauge["max"], gauge["now"])
        await asyncio.sleep(0.02)
        gauge["now"] -= 1
        return jr({})

    api.state["handler"] = handler
    return gauge


def test_same_route_requests_are_serialised(api):
    gauge = _concurrency_probe(api)

    async def go():
        await asyncio.gather(*(api._request("channels/1") for _ in range(4)))

    run(go())
    assert len(api.state["calls"]) == 4
    assert gauge["max"] == 1


def test_different_routes_run_concurrently(api):
    gauge = _concurrency_probe(api)

    async def go():
        await asyncio.gather(api._request("channels/1"), api._request("channels/2"), api._request("guilds/1"))

    run(go())
    assert gauge["max"] == 3


def test_404_becomes_NotFound(api):
    respond(api, jr({"message": "Unknown Guild"}, 404))
    with pytest.raises(discord_errors.NotFound):
        run(api.fetch_guild("1"))


def test_403_becomes_Forbidden(api):
    respond(api, jr({"message": "Missing Access"}, 403))
    with pytest.raises(discord_errors.Forbidden):
        run(api.fetch_guild("1"))


def test_fetch_guild_uses_cache_unless_forced(api):
    respond(api, jr({"id": "1", "name": "a"}))

    async def go():
        a = await api.fetch_guild("1")
        b = await api.fetch_guild("1")
        c = await api.fetch_guild("1", True)
        return a, b, c

    a, b, c = run(go())
    assert a is b
    assert len(api.state["calls"]) == 2


def test_fetch_guild_requires_str_id(api):
    with pytest.raises(TypeError):
        run(api.fetch_guild(1))


def test_force_must_be_a_real_bool(api):
    respond(api, jr({"id": "1"}))
    with pytest.raises(TypeError):
        run(api.fetch_guild("1", 1))


def test_fetch_all_guilds_paginates_and_caches(api):
    page1 = [{"id": str(i)} for i in range(1, 201)]
    page2 = [{"id": "201"}]

    def handler(request):
        after = request.url.params.get("after")
        return jr(page1 if after is None else page2 if after == "200" else [])

    respond(api, handler)

    async def go():
        guilds = await api.fetch_all_guilds()
        calls = len(api.state["calls"])
        again = await api.fetch_all_guilds()
        return guilds, calls, again

    guilds, calls, again = run(go())
    assert len(guilds) == 201
    assert calls == 2
    assert len(again) == 201
    assert len(api.state["calls"]) == 2


def test_fetch_all_guilds_empty(api):
    respond(api, jr([]))
    assert run(api.fetch_all_guilds()) == []


def test_fetch_channel_and_all_channels(api):
    def handler(request):
        if request.url.path.endswith("/channels"):
            return jr([{"id": "5"}, {"id": "6"}])
        return jr({"id": "5"})

    respond(api, handler)

    async def go():
        one = await api.fetch_channel("5")
        many = await api.fetch_all_channels("1")
        again = await api.fetch_all_channels("1")
        return one, many, again

    one, many, again = run(go())
    assert [c.id for c in many] == ["5", "6"]
    assert [c.id for c in again] == ["5", "6"]
    assert len(api.state["calls"]) == 2


def test_close_closes_both_http_clients(api):
    run(api.close())
    assert api.async_client.is_closed
    assert api.client.is_closed


def test_reprs_are_easter_eggs(api):
    assert "easter egg" in repr(api._c)


def _spy_on_error_hooks(monkeypatch):
    seen = []
    monkeypatch.setattr(restapi.HttpxService, "log_error", lambda self, exc: seen.append(exc))
    return seen


def _connect_error(api):
    def boom(request):
        raise httpx.ConnectError("down")

    respond(api, boom)
    with pytest.raises(httpx.ConnectError):
        run(api._request("channels/1"))


def test_http_error_event_hook_is_ignored_by_httpx(make_api, monkeypatch):
    """httpx only supports 'request' and 'response' hooks, so log_error is never called."""
    seen = _spy_on_error_hooks(monkeypatch)
    _connect_error(make_api())
    assert seen == []


@pytest.mark.xfail(strict=True, reason="'error' is not an httpx event hook; log_error/async_log_error are dead code")
def test_http_error_hook_gets_called(make_api, monkeypatch):
    seen = _spy_on_error_hooks(monkeypatch)
    _connect_error(make_api())
    assert seen


def test_log_error_ignores_read_error_and_logs_others(api, caplog):
    api.log_error(httpx.ReadError("x"))
    assert not caplog.records
    api.log_error(RuntimeError("bad"))
    assert caplog.records


def test_fetch_user(api):
    respond(api, jr({"id": "7", "username": "u"}))
    assert run(api.fetch_user("7"))["id"] == "7"
    run(api.fetch_user("7"))
    assert len(api.state["calls"]) == 1


def test_fetch_member(api):
    respond(api, jr({"user": {"id": "7"}, "roles": []}))
    assert run(api.fetch_member("1", "7"))["user"]["id"] == "7"


def test_fetch_all_members(api):
    respond(api, jr([{"user": {"id": "7"}, "roles": []}]))
    assert len(run(api.fetch_all_members("1"))) == 1


def test_fetch_message(api):
    respond(api, jr({"id": "9", "content": "x"}))
    assert run(api.fetch_message("9", "1")).id == "9"


def test_fetch_all_users_from_cache_only(api):
    api._manager.parse_authors({"id": "1"})
    api._manager.parse_authors({"user": {"id": "2"}, "roles": []}, 5)
    users = run(api.fetch_all_users())
    assert len(users) == 2
    assert api.state["calls"] == []


def test_the_token_becomes_the_authorization_header():
    client = restapi.DiscordRESTClient("TOKEN", Intents())
    assert client._headers["Authorization"] == "Bot TOKEN"


def test_the_state_manager_knows_the_restapi_that_owns_it():
    client = restapi.DiscordRESTClient("TOKEN", Intents())
    assert client._manager.restapi is client


def test_every_client_has_its_own_state_and_rate_limits():
    a, b = restapi.DiscordRESTClient("A", Intents()), restapi.DiscordRESTClient("B", Intents())
    assert a._manager is not b._manager and a._locks is not b._locks and a._headers != b._headers


def test_there_is_no_global_client_anymore():
    assert not hasattr(restapi, "client") and not hasattr(restapi, "init_client")


#===| POST / gateway |===#
def test_send_posts_a_json_body(api):
    respond(api, jr({"id": "1", "content": "hi"}))
    data = run(api.send("5", "hi", tts=True))
    request = api.state["calls"][0]
    assert data["id"] == "1"
    assert request.method == "POST" and request.url.path == "/api/v10/channels/5/messages"
    assert request.headers["Content-Type"] == "application/json"
    assert request.headers["Authorization"] == "Bot TEST-TOKEN"
    assert json.loads(request.content) == {"content": "hi", "tts": True}


def test_send_reply_uses_a_message_reference_object(api):
    respond(api, jr({"id": "1"}))
    run(api.send("5", "hi", message_reference="9"))
    assert json.loads(api.state["calls"][0].content)["message_reference"] == {"message_id": "9"}


def test_post_also_waits_after_a_429(api):
    respond(api, jr({"retry_after": 0.02}, 429), jr({"id": "1"}))
    assert run(api.send("5", "hi"))["id"] == "1"
    assert len(api.state["calls"]) == 2


def test_fetch_dm_opens_the_channel_and_caches_it(api):
    respond(api, jr({"id": "77", "type": 1}))
    dm = run(api.fetch_dm("7"))
    request = api.state["calls"][0]
    assert dm.id == "77" and request.url.path == "/api/v10/users/@me/channels"
    assert json.loads(request.content) == {"recipient_id": "7"}
    assert api._manager.get_channel(77) is dm


def test_fetch_gateway_bot_returns_the_json(api):
    respond(api, jr({"url": "wss://x", "shards": 2, "session_start_limit": {"max_concurrency": 1}}))
    assert run(api.fetch_gateway_bot())["shards"] == 2
    assert api.state["calls"][0].url.path == "/api/v10/gateway/bot"


def test_fetch_gateway_bot_with_a_rejected_token(api):
    respond(api, jr({"message": "401: Unauthorized"}, 401))
    with pytest.raises(errors.InvalidTokenError):
        run(api.fetch_gateway_bot())
