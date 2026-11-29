import asyncio
import types as pytypes

import pytest

from stylecord.errors.errors import BadArgument
from stylecord.errors.exceptions import StylecordException
from stylecord.models import channel as channel_mod
from stylecord.models.activity import Activity, ActivityType
from stylecord.models.assets import Asset, GuildAssets, StickerAssets, UserAssets
from stylecord.models.channel import Channel, DMChannel, TextChannel
from stylecord.models.client_user import ClientUser
from stylecord.models.emoji import Emoji
from stylecord.models.guild import Guild
from stylecord.models.intents import FLAGS, Intents
from stylecord.models.message import InteractionMetadata, Message
from stylecord.models.role import Role
from stylecord.models.status import Status, StatusType
from stylecord.models.sticker import Sticker
from stylecord.models.user import Author, Member, User
from stylecord.types.snowflake import Snowflake

UID = "175928847299117063"
GID = "81384788765712384"

USER = {"id": UID, "username": "neo", "global_name": "Neo", "discriminator": "0", "avatar": "abc", "bot": True}
MEMBER = {"user": USER, "roles": ["1"], "nick": "the one", "joined_at": "2020-01-01T00:00:00Z", "mute": True}


class FakeRest:
    """Stands in for the DiscordRESTClient a shard hands to the models."""

    def __init__(self):
        self.calls = []

    @property
    def sends(self):
        return [call for call in self.calls if call[0] == "send"]

    async def fetch_channel(self, cid, force=False):
        self.calls.append(("channel", cid))
        return await Channel.from_dict({"id": cid, "type": 0}, self)

    async def fetch_guild(self, gid, force=False):
        self.calls.append(("guild", gid))
        return Guild({"id": gid, "name": "g"})

    async def fetch_user(self, uid, force=False):
        self.calls.append(("user", uid))
        return User(USER)

    async def fetch_dm(self, uid):
        self.calls.append(("dm", uid))
        return await Channel.from_dict({"id": "77", "type": 1, "recipients": [USER]}, self)

    async def send(self, channel_id, content, tts=False, message_reference=None):
        self.calls.append(("send", channel_id, content, tts, message_reference))
        return {"id": "100", "content": content, "author": USER, "channel_id": channel_id}


def run(coro):
    return asyncio.run(coro)


#===| Intents |===#
def test_intents_flags_are_distinct_bits():
    assert len(set(FLAGS.values())) == len(FLAGS)
    assert FLAGS["guilds"] == 1 and FLAGS["message_content"] == 1 << 15


def test_intents_set_and_get():
    i = Intents(guilds=True, members=False, messages=True)
    assert int(i) == 1 | 512
    assert i.guilds and i.messages and not i.members
    i.members = True
    assert int(i) == 1 | 2 | 512
    i.guilds = False
    assert not i.guilds


def test_intents_validation():
    with pytest.raises(ValueError):
        Intents(nope=True)
    with pytest.raises(TypeError):
        Intents(guilds=1)
    with pytest.raises(TypeError):
        Intents().guilds = "yes"


def test_intents_all_and_default():
    assert int(Intents.all()) == sum(FLAGS.values())
    assert int(Intents.default()) == 0
    assert "guilds" in repr(Intents(guilds=True))


#===| Status / Activity |===#
def test_status_presets():
    assert Status.online.value == "online" and Status.dnd.value == "dnd"
    assert Status().value is None and Status().afk is False
    assert "online" in repr(Status.online)


@pytest.mark.xfail(strict=True, reason="Status.online/idle/... exist as class attributes, so __getattr__ (which would carry afk over) is never reached: Status(afk=True).idle.afk is False")
def test_status_attribute_switches_type_keeping_afk():
    s = Status(afk=True, status_type=StatusType.online).idle
    assert s.value == "idle" and s.afk is True


def test_status_unknown_attribute():
    with pytest.raises(AttributeError):
        Status().banana


def test_activity_to_dict():
    assert Activity("x").to_dict() == {"name": "x", "type": 0}
    assert Activity("x", ActivityType.streaming, "https://t.tv/x").to_dict() == {"name": "x", "type": 1, "url": "https://t.tv/x"}
    assert Activity("hello", ActivityType.custom).to_dict() == {"type": 4, "name": "Custom Status", "state": "hello"}
    assert dict(Activity("x")) == {"name": "x", "type": 0}
    assert Activity("x", 3).type is ActivityType.watching
    with pytest.raises(ValueError):
        Activity("x", 99)
    assert "watching" in repr(Activity("x", 3))


#===| Assets |===#
def test_asset_url():
    assert Asset("a/b.png").url == "https://cdn.discordapp.com/a/b.png"
    assert Asset(None).url is None


def test_user_assets_detect_animated_avatar():
    a = UserAssets(Snowflake(5), avatar_hash="a_xyz", banner_hash="b", avatar_decoration_data={"asset": "d"})
    assert a.avatar.url.endswith("/avatars/5/a_xyz.gif")
    assert a.banner.url.endswith("/banners/5/b.png")
    assert a.avatar_decoration.url.endswith("/avatar-decorations/5/d.png")
    assert UserAssets(Snowflake(5)).avatar.url is None


def test_guild_assets_urls():
    g = GuildAssets(Snowflake(9), icon_hash="i", splash_hash="s")
    assert g.icon.url.endswith("/icons/9/i.png") and g.splash.url.endswith("/splashes/9/s.png")
    assert g.banner.url is None and g.guild_id == 9


def test_sticker_assets_formats():
    assert StickerAssets(1, 1).asset.url.endswith("stickers/1.png")
    assert StickerAssets(1, 2).asset.url.endswith("stickers/1.png")
    assert StickerAssets(1, 3).asset.url.endswith("stickers/1.json")
    assert StickerAssets(1, 4).asset.url is None


#===| User / Member / Author |===#
def test_user_fields():
    u = User(USER)
    assert u.id == int(UID) and u.name == "neo" and u.is_bot is True
    assert u.avatar.url.endswith(f"/avatars/{UID}/abc.png")
    assert u.tag == "neo#0" and u.display_name == "Neo" and str(u) == "Neo"
    assert int(u) == int(UID)
    assert "neo" in repr(u)


def test_user_tag_without_discriminator():
    assert User({**USER, "discriminator": None}).tag == "neo"


def test_user_accepts_user_id_key():
    assert User({"user_id": "7", "username": "x"}).id == 7


@pytest.mark.xfail(strict=True, reason="User() / User({}) crash: UserAssets does user_id.value with user_id=None")
def test_user_without_id_can_be_built():
    User()


def test_member_wraps_nested_user():
    m = Member(MEMBER)
    assert m.id == int(UID) and m.name == "neo"
    assert m.roles == ["1"] and m.nick == "the one" and m.mute is True and m.deaf is False
    assert m.display_name == "the one" and str(m) == "the one"
    assert "the one" in repr(m)


def test_member_display_name_ignores_global_name():
    m = Member({"user": USER})
    assert m.display_name is None
    assert str(m) == "neo"


def test_author_from_plain_user():
    a = Author(USER)
    assert a.user.name == "neo" and a.member is None
    assert a.name == "neo"


def test_author_from_message_author_key():
    assert Author({"author": USER}).user.id == int(UID)


def test_author_attribute_error():
    with pytest.raises(AttributeError):
        Author(USER).nonexistent


def test_author_with_member_data():
    a = Author({"author": USER, "member": {"roles": ["1"], "nick": "n"}})
    assert a.member.nick == "n"


def test_author_from_member_payload():
    a = Author(MEMBER)
    assert a.member.nick == "the one"
    assert a.user.id == int(UID)


def test_author_hands_the_restapi_to_user_and_member():
    rest = FakeRest()
    a = Author({"author": USER, "member": {"roles": ["1"], "nick": "n"}}, rest)
    assert a.user._restapi is rest and a.member._restapi is rest


def test_models_keep_the_raw_data_they_were_built_from():
    assert User(USER).raw_data == USER
    assert Member(MEMBER).raw_data == MEMBER


def test_user_dm_channel_lazy_wrapper_awaits_create_dm(monkeypatch):
    calls = []

    async def create_dm(self):
        calls.append("dm")
        return "channel"

    monkeypatch.setattr(User, "create_dm", create_dm)
    assert run(_await(User(USER).channel)) == "channel"


async def _await(x):
    return await x


def test_user_create_dm_uses_the_restapi_it_was_created_with():
    rest = FakeRest()
    dm = run(User(USER, rest).create_dm())
    assert isinstance(dm, DMChannel) and rest.calls == [("dm", UID)]


def test_user_send_goes_through_the_dm_channel():
    rest = FakeRest()
    msg = run(User(USER, rest).send("hello"))
    assert msg.content == "hello"
    assert rest.sends[-1][:3] == ("send", "77", "hello")


def test_user_without_restapi_refuses_to_create_a_dm():
    with pytest.raises(StylecordException):
        run(User(USER).create_dm())


def test_client_user():
    c = ClientUser({**USER, "verified": True, "email": "a@b.c", "mfa_enabled": True})
    assert c.bot is True and c.verified and c.email == "a@b.c"
    assert "ClientUser" in repr(c)


#===| Role / Emoji / Sticker |===#
ROLES = [{"id": "10", "name": "Admin", "position": 5}, {"id": "11", "name": "mod", "position": 2}, {"id": "12", "name": "Everyone", "position": 0}]
CTX = pytypes.SimpleNamespace(guild=pytypes.SimpleNamespace(
    id=1, roles=[Role(r) for r in ROLES], emojis=[Emoji({"id": "20", "name": "Smile"})]))


def test_role_fields_and_repr():
    r = Role({"id": "1", "name": "n", "color": 5, "hoist": True})
    assert r.id == 1 and r.hoist and str(r) == "n" and int(r) == 1 and "n" in repr(r)


@pytest.mark.parametrize("value,expected", [("<@&10>", 10), ("11", None), ("@ADMIN", 10), ("mod", 11)])
def test_role_convert(value, expected):
    if value == "11":
        with pytest.raises(BadArgument):
            run(Role.convert(CTX, value))
        return
    assert run(Role.convert(CTX, value)).id == expected


def test_role_convert_by_raw_id_and_errors():
    big = pytypes.SimpleNamespace(guild=pytypes.SimpleNamespace(roles=[Role({"id": "123456789012345678", "name": "x"})]))
    assert run(Role.convert(big, "123456789012345678")).name == "x"
    with pytest.raises(BadArgument):
        run(Role.convert(CTX, "ghost"))
    with pytest.raises(BadArgument):
        run(Role.convert(pytypes.SimpleNamespace(guild=None), "x"))


def test_emoji_convert_mentions_and_guild_lookup():
    e = run(Emoji.convert(None, "<a:wave:123>"))
    assert e.animated and e.name == "wave" and e.id == 123
    assert run(Emoji.convert(CTX, ":smile:")).id == 20
    assert run(Emoji.convert(CTX, "smile")).id == 20
    with pytest.raises(BadArgument):
        run(Emoji.convert(CTX, "nope"))
    with pytest.raises(BadArgument):
        run(Emoji.convert(None, "plain"))


def test_emoji_repr():
    assert "wave" in repr(Emoji({"id": "1", "name": "wave"}))


def test_sticker_formats():
    assert Sticker({"id": "1", "format_type": 1}).asset.url.endswith("stickers/1.png")
    assert Sticker({"id": "1", "format_type": 3}).sticker_asset.asset.url.endswith("stickers/1.json")
    assert Sticker({"id": "1"}).asset.url is None


#===| Channel |===#
@pytest.mark.parametrize("code,name", [
    (0, "TextChannel"), (1, "DMChannel"), (2, "VoiceChannel"), (3, "GroupDMChannel"), (4, "CategoryChannel"),
    (5, "AnnouncementChannel"), (10, "AnnouncementThreadChannel"), (11, "PublicThreadChannel"),
    (12, "PrivateThreadChannel"), (13, "StageChannel"), (14, "DirectoryChannel"), (15, "ForumChannel"),
    (16, "MediaChannel"), (17, "LobbyChannel"), (18, "GuildDirectoryChannel"), (19, "ServerGuideChannel"),
    (20, "ReservedChannel"), (21, "ApplicationChannel"), (99, "Channel"),
])
def test_channel_from_dict_picks_class_by_type(code, name):
    ch = run(Channel.from_dict({"id": "5", "type": code, "name": "n"}))
    assert type(ch).__name__ == name


def test_channel_defaults_to_text_when_type_missing():
    assert isinstance(run(Channel.from_dict({"id": "5"})), TextChannel)


def test_channel_fields():
    ch = TextChannel({"id": "5", "guild_id": GID, "name": "general", "topic": "t", "nsfw": True, "position": 3, "parent_id": "9", "type": 0})
    assert ch.id == 5 and ch.guild_id == int(GID) and ch.position == 3 and ch.parent_id == "9"
    assert ch.is_nsfw() and ch.has_topic() and str(ch) == "general" and int(ch) == 5 and bool(ch)
    assert ch.raw_type == 0 and ch.raw_data["id"] == "5"


def test_dm_channel_recipients():
    dm = DMChannel({"id": "5", "type": 1, "recipients": [USER]})
    assert dm.recipients[0].name == "neo"


def test_empty_channel_is_falsy():
    assert not Channel()


def test_text_channel_convert_checks_type(monkeypatch):
    async def fake(ctx, value, types=None):
        return {"id": "5", "type": 2, "name": "voice"}

    monkeypatch.setattr(channel_mod, "find_channel_data", fake)
    with pytest.raises(BadArgument):
        run(TextChannel.convert(None, "#voice"))


def test_channel_convert_uses_lookup(monkeypatch):
    async def fake(ctx, value, types=None):
        return {"id": "5", "type": 0, "name": "g"}

    monkeypatch.setattr(channel_mod, "find_channel_data", fake)
    rest = FakeRest()
    channel = run(Channel.convert(pytypes.SimpleNamespace(_restapi=rest), "<#5>"))
    assert isinstance(channel, TextChannel) and channel._restapi is rest


@pytest.mark.xfail(strict=True, reason="Channel.__repr__ uses undefined 'guild_id' and a non-existent self.parent (NameError)")
def test_channel_repr():
    repr(Channel({"id": "5", "name": "x"}))


@pytest.mark.xfail(strict=True, reason="Channel.__str__ returns self.name, which is None for DMs (TypeError)")
def test_channel_str_without_name():
    assert isinstance(str(DMChannel({"id": "5", "type": 1})), str)


def test_channel_send_uses_its_restapi():
    rest = FakeRest()
    msg = run(TextChannel({"id": "5", "type": 0}, rest).send("hi", tts=True))
    assert rest.sends == [("send", "5", "hi", True, None)]
    assert msg.content == "hi" and msg._restapi is rest


def test_channel_without_restapi_refuses_to_send():
    with pytest.raises(StylecordException):
        run(TextChannel({"id": "5", "type": 0}).send("hi"))
    with pytest.raises(StylecordException):
        run(DMChannel({"id": "5", "type": 1}).send("hi"))


def test_from_dict_hands_the_restapi_to_every_channel_type():
    rest = FakeRest()
    for kind in (0, 1, 2, 3, 4, 5, 15, 99):
        assert run(Channel.from_dict({"id": "5", "type": kind}, rest))._restapi is rest


def test_dm_recipients_share_the_channel_restapi():
    rest = FakeRest()
    dm = DMChannel({"id": "5", "type": 1, "recipients": [USER]}, rest)
    assert dm.recipients[0]._restapi is rest


#===| Guild |===#
GUILD = {"id": GID, "name": "Guild", "icon": "i", "roles": ROLES, "emojis": [{"id": "20", "name": "e"}],
         "stickers": [{"id": "30", "format_type": 1}], "features": ["X"]}


def test_guild_fields():
    g = Guild(GUILD)
    assert g.id == int(GID) and g.name == "Guild" and g.features == ["X"]
    assert g.icon.url.endswith(f"/icons/{GID}/i.png")
    assert [r.name for r in g.roles] == ["Admin", "mod", "Everyone"]
    assert g.emojis[0].name == "e" and g.stickers[0].id == 30
    assert g.guild_assets.icon.url == g.icon.url
    assert int(g) == int(GID) and str(g) == "Guild" and bool(g)


def test_guild_without_id_has_no_assets():
    g = Guild({"name": "x"})
    assert g.guild_assets is None and g.id is None


def test_guild_create_without_linked_objects():
    g = run(Guild.create(GUILD))
    assert g.afk_channel is None and g.owner is None


def test_guild_get_member():
    g = Guild(GUILD)
    g.members["5"] = "m"
    assert g.get_member(5) == "m"
    assert g.get_member(6) is None


def test_guild_repr():
    assert "Guild" in repr(Guild(GUILD))


def test_guild_default_arguments_are_not_shared():
    a, b = Guild(), Guild()
    a.members["x"] = 1
    assert b.members == {}


def test_guild_create_with_linked_channel():
    rest = FakeRest()
    g = run(Guild.create({**GUILD, "afk_channel_id": "5", "rules_channel_id": "6"}, rest))
    assert g.afk_channel.id == 5 and g.rules_channel.id == 6
    assert g._restapi is rest


def test_guild_create_with_owner():
    assert run(Guild.create({**GUILD, "owner_id": UID}, FakeRest())).owner.name == "neo"


def test_guild_create_without_restapi_makes_no_requests():
    g = run(Guild.create({**GUILD, "afk_channel_id": "5", "owner_id": UID}))
    assert g.afk_channel is None and g.owner is None and g._restapi is None


#===| Message |===#
MSG = {"id": "9", "content": "hi", "author": USER, "timestamp": "t", "pinned": True, "mentions": [USER]}


def test_message_fields():
    m = Message(MSG)
    assert m.id == 9 and m.content == "hi" and m.pinned and m.mentions == [USER]
    assert m.author.name == "neo" and m.user.name == "neo"
    assert m.member is None and not m.is_replied
    assert int(m) == 9 and str(m) == "hi" and bool(m)
    assert "hi" in repr(m)


def test_message_builds_member_when_guild_given():
    m = Message({**MSG, "member": {"roles": ["1"], "nick": "n"}}, guild=object())
    assert m.member.nick == "n" and m.member.name == "neo"


def test_message_create_unwraps_gateway_envelope():
    m = run(Message.create({"op": 0, "t": "MESSAGE_CREATE", "d": MSG}))
    assert m.id == 9 and m.channel is None


def test_message_create_with_referenced_message():
    ref = {**MSG, "id": "8", "content": "old"}
    m = run(Message.create({**MSG, "referenced_message": ref}))
    assert m.is_replied and m.referenced_message.content == "old"


def test_message_create_with_channel_and_guild_ids_fetches_them():
    rest = FakeRest()
    m = run(Message.create({**MSG, "channel_id": "5", "guild_id": "6"}, rest))
    assert m.channel.id == 5 and m.guild.id == 6
    assert m._restapi is rest and m.author._restapi is rest
    assert rest.calls == [("channel", "5"), ("guild", "6")]


def test_message_create_without_restapi_returns_without_requests():
    m = run(Message.create({**MSG, "channel_id": "5", "guild_id": "6"}))
    assert m.channel is None and m.guild is None and m._restapi is None


def test_message_create_hands_the_restapi_to_the_referenced_message():
    rest = FakeRest()
    m = run(Message.create({**MSG, "referenced_message": {**MSG, "id": "8"}}, rest))
    assert m.referenced_message._restapi is rest


def test_message_send_and_reply_use_the_restapi_of_the_message():
    rest = FakeRest()
    m = run(Message.create({**MSG, "channel_id": "5"}, rest))
    run(m.send("a"))
    reply = run(m.reply("b"))
    assert rest.sends == [("send", "5", "a", False, None), ("send", "5", "b", False, "9")]
    assert reply._restapi is rest


def test_message_without_restapi_refuses_to_send_or_reply():
    m = Message(MSG)
    with pytest.raises(StylecordException):
        run(m.send("a"))
    with pytest.raises(StylecordException):
        run(m.reply("a"))


def test_message_knows_no_shard_until_the_client_sets_it():
    assert Message(MSG).shard_id is None


@pytest.mark.xfail(strict=True, reason="Message.__str__ returns content, None when the payload has none (TypeError)")
def test_message_without_content_has_a_string():
    assert isinstance(str(Message({"id": "1", "author": USER})), str)


def test_message_requires_id():
    with pytest.raises(TypeError):
        Message({"author": USER})


@pytest.mark.xfail(strict=True, reason="Message with no author crashes (User({}) -> user_id.value on None)")
def test_message_without_author():
    Message({"id": "1"})


def test_interaction_metadata():
    im = InteractionMetadata({"id": "1", "type": 2, "user": USER, "target_user": USER, "color": "x"})
    assert im.is_application_command and not im.is_component and not im.is_unknown
    assert im.get("color") == "x" and bool(im) and "InteractionMetadata" in repr(im)
    modal = InteractionMetadata({"id": "2", "type": 5, "triggering_interaction_metadata": {"id": "3"}})
    assert modal.is_modal_submit
    assert InteractionMetadata({"type": 1}).is_unknown
    assert not InteractionMetadata({"type": 1})
    assert InteractionMetadata({"id": "4", "original_response_message_id": "5"}).is_followup
