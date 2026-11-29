import asyncio
import time

import pytest

from stylecord._utils import manager as manager_mod
from stylecord.models.intents import Intents

DISCORD_EPOCH = 1420070400000


def snowflake_at(seconds_ago):
    ms = int((time.time() - seconds_ago) * 1000) - DISCORD_EPOCH
    return str(ms << 22)


@pytest.fixture
def mgr(stub_models):
    return manager_mod.StateManager(Intents(guilds=True, members=True, messages=True))


def run(coro):
    return asyncio.run(coro)


def test_limits_depend_on_intents():
    big = manager_mod.StateManager(Intents.all())
    small = manager_mod.StateManager(Intents())
    assert (big.max_guilds, big.max_channels, big.max_authors, big.max_messages) == (2500, 37500, 450000, 50000)
    assert (small.max_guilds, small.max_channels, small.max_authors, small.max_messages) == (1000, 15000, 30000, 10000)


def test_constructor_without_intents_is_unusable():
    """The signature says intents=None is allowed, but None._get_flag blows up."""
    with pytest.raises(AttributeError):
        manager_mod.StateManager()


def test_parse_guild_creates_then_reuses(mgr):
    first = run(mgr.parse_guild({"id": "10", "name": "a"}))
    assert mgr.get_guild(10) is first
    assert mgr._metrics["GUILDS"] == 1


def test_parse_guild_reuses_object_and_applies_changes(mgr):
    async def go():
        a = await mgr.parse_guild({"id": "10", "name": "a"})
        a.name = "a"
        b = await mgr.parse_guild({"id": "10", "name": "b"})
        return a, b

    a, b = run(go())
    assert a is b
    assert a.raw_data["name"] == "b"


def test_parse_guild_evicts_oldest_when_full(mgr):
    mgr.max_guilds = 2

    async def go():
        for i in (1, 2, 3):
            await mgr.parse_guild({"id": str(i)})

    run(go())
    assert list(mgr.guilds) == [2, 3]


def test_get_guild_unknown_returns_none(mgr):
    assert mgr.get_guild(999) is None


def test_get_guild_expires(mgr):
    run(mgr.parse_guild({"id": "10"}))
    guild, ts = mgr.guilds[10]
    mgr.guilds[10] = (guild, ts - 901)
    assert mgr.get_guild(10) is None
    assert mgr._metrics["EXPIRED_GUILDS"] == 1


def test_guild_with_channels_lives_longer(mgr):
    run(mgr.parse_guild({"id": "10"}))
    guild, ts = mgr.guilds[10]
    guild.channels = []
    mgr.guilds[10] = (guild, ts - 1000)
    assert mgr.get_guild(10) is guild
    mgr.guilds[10] = (guild, ts - 3600 * 6 - 1)
    assert mgr.get_guild(10) is None


def test_get_all_guilds_drops_expired(mgr):
    async def go():
        await mgr.parse_guild({"id": "1"})
        await mgr.parse_guild({"id": "2"})

    run(go())
    g, ts = mgr.guilds[1]
    mgr.guilds[1] = (g, ts - 5000)
    assert list(mgr.get_all_guilds()) == [2]


def test_get_guild_requires_integer(mgr):
    with pytest.raises(TypeError):
        mgr.get_guild("10")


def test_channel_ttl_depends_on_activity(mgr):
    recent = snowflake_at(60)
    old = snowflake_at(86400 * 30)
    assert manager_mod.channel_ttl(None, time.time()) == 900
    assert manager_mod.channel_ttl(recent, time.time()) == 14400
    assert manager_mod.channel_ttl(old, time.time()) == 1800


def test_parse_channel_and_get(mgr):
    channel = run(mgr.parse_channel({"id": "5", "last_message_id": snowflake_at(10)}))
    assert mgr.get_channel(5) is channel
    assert list(mgr.get_all_channels()) == [5]


def test_parse_channel_expiry(mgr):
    run(mgr.parse_channel({"id": "5"}))
    ch, ts = mgr.channels[5]
    mgr.channels[5] = (ch, ts - 901)
    assert mgr.get_channel(5) is None
    assert mgr._metrics["EXPIRED_CHANNELS"] == 1


def test_parse_channel_evicts_oldest_when_full(mgr):
    mgr.max_channels = 2

    async def go():
        for i in (1, 2, 3):
            await mgr.parse_channel({"id": str(i)})

    run(go())
    assert list(mgr.channels) == [2, 3]


def test_parse_channel_refreshing_existing_keeps_cache_full_size(mgr):
    mgr.max_channels = 2

    async def go():
        await mgr.parse_channel({"id": "1"})
        await mgr.parse_channel({"id": "2"})
        await mgr.parse_channel({"id": "1"})

    run(go())
    assert sorted(mgr.channels) == [1, 2]


def test_author_ttl():
    assert manager_mod.author_ttl(None) == 1800
    assert manager_mod.author_ttl({"id": "1"}) == 1800
    assert manager_mod.author_ttl({"member": {}}) == 7200
    assert manager_mod.author_ttl({"roles": []}) == 7200


def test_parse_authors_user_and_member_stores_are_separate(mgr):
    user = mgr.parse_authors({"id": "1", "username": "u"})
    member = mgr.parse_authors({"user": {"id": "1"}, "roles": []}, 99)
    assert mgr.get_author(1) is user
    assert mgr.get_author(1, 99) is member
    assert mgr._members_total == 1


def test_parse_authors_message_shape(mgr):
    author = mgr.parse_authors({"id": "m", "author": {"id": "7"}})
    assert mgr.get_author(7) is author


def test_get_author_missing_guild_store(mgr):
    assert mgr.get_author(1, 12345) is None
    assert mgr.get_all_authors(12345) == {}


def test_get_author_expiry_updates_total(mgr):
    mgr.parse_authors({"user": {"id": "1"}, "roles": []}, 99)
    author, ts = mgr.members[99][1]
    mgr.members[99][1] = (author, ts - 7201)
    assert mgr.get_author(1, 99) is None
    assert mgr._members_total == 0


def test_get_all_authors_drops_expired(mgr):
    mgr.parse_authors({"id": "1"})
    mgr.parse_authors({"id": "2"})
    a, ts = mgr.authors[1]
    mgr.authors[1] = (a, ts - 1801)
    assert list(mgr.get_all_authors()) == [2]


def test_parse_authors_upgrades_user_to_member_data(mgr):
    first = mgr.parse_authors({"id": "1"}, 5)
    assert first.member is None
    second = mgr.parse_authors({"user": {"id": "1"}, "roles": []}, 5)
    assert second is not first
    assert second.member is not None


def test_parse_authors_evicts_user_store_when_full(mgr):
    mgr.max_authors = 2
    for i in (1, 2, 3):
        mgr.parse_authors({"id": str(i)})
    assert list(mgr.authors) == [2, 3]


def test_member_limit_evicts_batch_and_invalidates_completeness(mgr):
    mgr.max_authors = 200
    for i in range(200):
        mgr.parse_authors({"user": {"id": str(i + 1)}, "roles": []}, 1)
    mgr.mark_complete("members", 1, 200)
    mgr.parse_authors({"user": {"id": "1000"}, "roles": []}, 1)
    assert mgr._members_total <= 200
    assert mgr.complete_count("members", 1, 7200) == -1
    assert 1000 in mgr.members[1]


def test_evict_member_never_goes_negative_with_tiny_limit(mgr):
    mgr.max_authors = 1
    for i in range(1, 6):
        mgr.parse_authors({"user": {"id": str(i)}, "roles": []}, 1)
    assert mgr._members_total == sum(len(s) for s in mgr.members.values())
    assert mgr._members_total >= 1


def test_complete_markers(mgr):
    assert mgr.complete_count("members", 1, 100) == -1
    mgr.mark_complete("members", 1, 5)
    assert mgr.complete_count("members", 1, 100) == 5
    key = ("members", 1)
    mgr._complete[key] = (time.time() - 200, 5)
    assert mgr.complete_count("members", 1, 100) == -1


def test_clear_members(mgr):
    mgr.parse_authors({"user": {"id": "1"}, "roles": []}, 1)
    mgr.parse_authors({"user": {"id": "2"}, "roles": []}, 1)
    mgr.mark_complete("members", 1, 2)
    mgr.clear_members(1)
    assert mgr._members_total == 0
    assert 1 not in mgr.members
    assert mgr.complete_count("members", 1, 100) == -1
    mgr.clear_members(404)


def test_get_guild_members_requires_complete_list(mgr):
    mgr.parse_authors({"user": {"id": "1"}, "roles": []}, 1)
    assert mgr.get_guild_members(1, 2) is None
    assert len(mgr.get_guild_members(1, 1)) == 1
    assert mgr.get_guild_members(99, 0) is None


def test_clear_resets_everything(mgr):
    run(mgr.parse_guild({"id": "1"}))
    mgr.parse_authors({"id": "1"})
    mgr.parse_authors({"user": {"id": "1"}, "roles": []}, 2)
    mgr.mark_complete("members", 2, 1)
    mgr.clear()
    assert (len(mgr.guilds), len(mgr.authors), len(mgr.members), mgr._members_total, len(mgr._complete)) == (0, 0, 0, 0, 0)


def test_message_ttl():
    now = time.time()
    assert manager_mod.message_ttl(True, 0, now) == 21600
    assert manager_mod.message_ttl(False, int(snowflake_at(10)), now) == 14400
    assert manager_mod.message_ttl(False, int(snowflake_at(86400)), now) == 1800
    assert manager_mod.message_ttl(False, 0, now) == 1800


def test_parse_message_and_get(mgr):
    message = mgr.parse_message({"id": snowflake_at(5), "content": "x"})
    assert mgr.get_message(int(message.id)) is message
    assert list(mgr.get_all_messages()) == [int(message.id)]


def test_get_message_expiry(mgr):
    message = mgr.parse_message({"id": snowflake_at(86400 * 3)})
    mid = int(message.id)
    m, ts = mgr.messages[mid]
    mgr.messages[mid] = (m, ts - 1801)
    assert mgr.get_message(mid) is None
    assert mgr._metrics["EXPIRED_MESSAGES"] == 1


def test_parse_message_evicts_oldest_when_full(mgr):
    mgr.max_messages = 2
    for i in (1, 2, 3):
        mgr.parse_message({"id": str(i)})
    assert list(mgr.messages) == [2, 3]


def test_parse_message_is_synchronous():
    """REST code awaits it; this proves why that cannot work (see test_restapi)."""
    import inspect

    assert not inspect.iscoroutinefunction(manager_mod.StateManager.parse_message)
    assert not inspect.iscoroutinefunction(manager_mod.StateManager.parse_authors)


def test_repr_mentions_counts(mgr):
    mgr.parse_authors({"id": "1"})
    text = repr(mgr)
    assert "authors=1" in text and "StateManager" in text


def test_init_state_manager_sets_global():
    manager_mod.init_state_manager(Intents())
    assert isinstance(manager_mod.state_manager, manager_mod.StateManager)
