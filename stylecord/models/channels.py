from __future__ import annotations

import base64

from typing import ParamSpec
from contextlib import asynccontextmanager
from enum import Enum, IntEnum

from .._utils.convert import find_channel_data, rest_of

from ..types.snowflake import Snowflake, is_discord_snowflake
from ..types.duration import Duration
from ..types.color import Color

from .._shareability.slots import auto_slots
from .._shareability import aio

from .assets import Asset
from .permissions import PermissionOverwrite
from .user import User
from .tags import ForumTag
from .emojis import Emoji
from .files import File
from .message import Message

P = ParamSpec("P")

def from_dict(data:dict, restapi=None):
    type = data.get("type")

    match type:
        case 0:
            return TextChannel(data, restapi)

        case 1:
            return DM(data, restapi)

        case 2:
            return VoiceChannel(data, restapi)

        case 3:
            return DMGroup(data, restapi)

        case 4:
            return GuildCategory(data, restapi)

        case 5:
            return AnnouncementChannel(data, restapi)

        case 10:
            return AnnouncementThread(data, restapi)

        case 11:
            return PublicThread(data, restapi)

        case 12:
            return PrivateThread(data, restapi)

        case 13:
            return StageChannel(data, restapi)

        case 14:
            #return DirectoryChannel(data, restapi)
            return GuildChannel(data, restapi)

        case 15:
            return ForumChannel(data, restapi)

        #case 16:
        #    return MediaChannel(data, restapi)

        case _:
            return UnknowChannel(data, restapi)

#===| flags |===#
class ChannelFlags(Enum):
    PINNED = 1 << 1
    REQUIRE_TAG = 1 << 4
    HIDE_MEDIA_DOWNLOAD_OPTIONS = 1 << 15
    CHANNEL_OBFUSCATED = 1 << 17
    IS_SPOILER_CHANNEL = 1 << 21

class ForumLayout(IntEnum):
    not_set = 0
    list_view = 1
    gallery_view = 2

class ForumSortOrder(IntEnum):
    latest_activity = 0
    creation_date = 1

#===| BASE |===#
@auto_slots
class Channel:
    def __init__(self, data:dict, restapi=None):
        self.id:Snowflake = (
            Snowflake(data.get("id")) if data.get("id")
            else None
        )

        self.raw_data:dict = data
        self._restapi = restapi

        self.type:int = data.get("type")
        self.flags:int = data.get("flags", 0)

    async def sync(self) -> Channel:
        if self._restapi is None:
            raise StylecordException("This channel has no restapi to sync data.")
        
        data = await self._restapi.fetch(str(self.id), force=True)
        return from_dict(data)
    
    @staticmethod
    async def convert(ctx, value:str) -> Channel:
        data = await find_channel_data(ctx, value)
        return from_dict(data, rest_of(ctx)) or Channel(data, rest_of(ctx))
    
    def __repr__(self):
        return (
            f"<{self.__class__.__name__} "
            f"id={self.id.value} "
            f"name={getattr(self, 'name', None)} "
            f"type={self.type} "
            f"flags=0x{self.flags:X}>"
        )

#===| base models |===#
@auto_slots
class MessageableMixin:
    def __init__(self, data:dict, restapi, **kwargs):
        super().__init__(data, restapi, **kwargs)
        
        self.last_message_id:Snowflake | None = (
            Snowflake(data["last_message_id"]) if data.get("last_message_id")
            else None
        )
        
        self.rate_limit_per_user:int = data.get("rate_limit_per_user", 0)

    @property
    def slowmode_delay(self) -> int:
        return self.raw_data.get("rate_limit_per_user", 0)

    async def send(self, *args:P.args, **kwargs:P.kwargs) -> Message:
        if "reference" in kwargs:
            raise TypeError("send() got an unexpected keyword argument 'reference'. Use .reply() instead.")
        return await self._send(*args, reference=None, **kwargs)

    async def reply(self, reference: Snowflake | Message, *args:P.args, **kwargs:P.kwargs) -> Message:
        if not reference:
            raise ValueError("A reply requires a valid message reference.")
        return await self._send(*args, reference=reference, **kwargs)

    async def trigger_typing(self):
        if self._restapi is None:
            raise StylecordException("This channel has no restapi to send messages.")

        if not self._restapi._intents._get_flag("guild_message_typing"):
            #raise ...() from None
            pass

        await self._restapi.request(
            f"channels/{str(self.id)}/typing",
            method="POST"
        )

    @asynccontextmanager
    async def typing(self):
        async def keep_typing():
            while True:
                await aio.sleep(8)
                await self.trigger_typing()
    
        task = aio.spawn(keep_typing())
        try:
            yield
        finally:
            task.cancel()

    async def _send(
        self,
        content:str | None = None,
        reference:Snowflake | Message | None = None,
        *,
        files:File | None = None,
        tts:bool = False
    ) -> Message:

        if self._restapi is None:
            raise StylecordException("This channel has no restapi to send messages.")
        
        if not (content or files):
            # raise ...() from None
            pass

        payload = {
            "content": str(content),
            "tts": bool(tts)
        }
        multipart_files = []
    
        if files is None:
            file_list = []
        elif isinstance(files, list):
            file_list = files
        else:
            file_list = [files]
    
        try:
            for file_obj in file_list:
                multipart_files.append((file_obj.filename, file_obj.read(), file_obj.type))
    
            if reference:
                msg_id = (
                    reference.id if isinstance(reference, Message)
                    else Snowflake(reference) if is_discord_snowflake(reference)
                    else None
                )
                if msg_id:
                    payload["message_reference"] = {"message_id": str(msg_id)}
    
            r = await self._restapi.request(
                f"channels/{str(self.id)}/messages",
                method="POST",
                payload=payload,
                files=multipart_files
            )
        finally:
            for file_obj in file_list:
                if hasattr(file_obj, "close"):
                    file_obj.close()

        data = r.dict()
        msg = await self._restapi._manager.parse_message(data)
        
        return msg
        
@auto_slots
class GuildChannel(Channel):
    def __init__(self, data:dict, restapi=None, **kwargs):
        super().__init__(data, restapi, **kwargs)

        self.id:Snowflake = (
            Snowflake(data["id"]) if data.get("id")
            else None
        )
        
        self.guild_id:Snowflake = (
            Snowflake(data["guild_id"]) if data.get("guild_id")
            else None
        )
        
        self.directory_id:Snowflake = (
            Snowflake(data["parent_id"]) if data.get("parent_id")
            else None
        )

        self.permission_overwrites:dict[Snowflake, PermissionOverwrite] = {
            Snowflake(d["id"]): PermissionOverwrite(pair=(
                int(d.get("allow", 0)), 
                int(d.get("deny", 0))
            ))
            for d in data.get("permission_overwrites", [])
        }
        
        self.position:int = data.get("position")
        self.name:str = data.get("name")
        self.is_nsfw:bool = data.get("nsfw", False)

    async def get_directory(self, force:bool = False) -> DirectoryChannel:
        return await self._restapi.fetch.channel(self.directory_id)

    async def get_parent(self, *args:P.args, **kwargs:P.kwargs):
        return await self.get_directory(*args, **kwargs)
    
    @property
    def parent_id(self) -> Snowflake | None:
        return self.directory_id
    
    @property
    def is_pinned(self) -> bool:
        return bool(self.flags & ChannelFlags.PINNED)

    @property
    def is_required_tag(self) -> bool:
        return bool(self.flags & ChannelFlags.REQUIRE_TAG)

    @property
    def media_downloads_hidden(self) -> bool:
        return bool(self.flags & ChannelFlags.HIDE_MEDIA_DOWNLOAD_OPTIONS)
    
    @property
    def is_obfuscated(self) -> bool:
        return bool(self.flags & ChannelFlags.CHANNEL_OBFUSCATED)

    @property
    def is_spoiler_channel(self) -> bool:
        return bool(self.flags & ChannelFlags.IS_SPOILER_CHANNEL)

    async def _edit(
        self,
        name:str | None = None,
        type:int = None,
        position:int = None,
        description:str = None
    ):
        pass

@auto_slots
class VoiceBase(MessageableMixin, GuildChannel):
    def __init__(self, data:dict, restapi=None, **kwargs):
        super().__init__(data, restapi, **kwargs)

        self.bitrate:int = data.get("bitrate", 64000)
        self.user_limite:int = data.get("user_limite", 0)
        self.rtc_region:str | None = data.get("rtc_region")

@auto_slots
class DMChannel(Channel):
    def __init__(self, data:dict, restapi, **kwargs):
        super().__init__(data, restapi, **kwargs)

        self.id:Snowflake = (
            Snowflake(data["id"]) if data.get("id")
            else None
        )

        self.recipients:dict[Snowflake, User] = {
            Snowflake(d["id"]): User(d, restapi)
            for d in data.get("recipients", [])
        }

    #===| recipients |===#
    @property
    def recipients_list(self) -> list[User]:
        return list(self.recipients.values())

    def get_recipient(self, id:Snowflake = None, name:str = None) -> User | None:
        target_id = Snowflake(id) if id else None
        
        for user in self.recipients.values():
            if target_id is not None and user.id is not None and user.id != id:
                continue

            if name is not None and user.name is not None and user.name != name:
                continue

            return user

        return None

@auto_slots
class ThreadChannel(MessageableMixin, GuildChannel):
    def __init__(self, data:dict, restapi, **kwargs):
        super().__init__(data, restapi, **kwargs)

        self.raw_thread_metadata:dict = data.get("thread_metadata", {})
        
        self.owner_id:Snowflake | None = (
            Snowflake(data["owner_id"]) if data.get("owner_id")
            else None
        )
        self.applied_tags: list[Snowflake] = [
            Snowflake(tag_id) for tag_id in data.get("applied_tags", [])
        ]

        self.message_counter:int = data.get("message_counter", 0)
        self.member_counter:int = data.get("member_counter", 0)
        self.total_message_sent:int = data.get("total_message_sent", 0)

        self.archive_timestamp:Duration | None = (
            Duration(timestamp=self.raw_thread_metadata["archive_timestamp"]) if self.raw_thread_metadata.get("archive_timestamp")
            else None
        )
        
        self.is_archived:bool = self.raw_thread_metadata.get("archived", False)
        self.is_locked:bool = self.raw_thread_metadata.get("locked", False)
        self.auto_archive_duration:int = self.raw_thread_metadata.get("auto_archive_duration", 1440)

class UnknowChannel(Channel):
    def __init__(self, data:dict, restapi, **kwargs):
        super().__init__(data, restapi, **kwargs)
        
#===| channels |===#
@auto_slots
class TextChannel(MessageableMixin, GuildChannel):
    def __init__(self, data:dict, restapi, **kwargs):
        super().__init__(data, restapi, **kwargs)

        self.archive_duration:int = data.get("default_auto_archive_duration", 0)
        self.description:str | None = data.get("topic")

    @staticmethod
    async def convert(ctx, value:str) -> TextChannel:
        data = await find_channel_data(ctx, value, types=(0,))
        if data.get("type") != 0:
            raise BadArgument(f"'{value}' is not a 'text' channel.")
        return TextChannel(data, rest_of(ctx))
        
class DM(MessageableMixin, DMChannel):
    def __init__(self, data:dict, restapi=None, **kwargs):
        super().__init__(data, restapi, **kwargs)

    @staticmethod
    async def convert(ctx, value:str) -> DM:
        data = await find_channel_data(ctx, value, types=(1,))
        if data.get("type") != 1:
            raise BadArgument(f"'{value}' is not a 'DM' channel.")
        return DM(data, rest_of(ctx))

class VoiceChannel(VoiceBase):
    def __init__(self, data:dict, restapi=None):
        super().__init__(data, restapi)

        icon_data = data.get("icon_emoji")
        self.icon_emoji:Emoji | None= (
            Emoji(icon_data, restapi) if icon_data
            else None
        )

        self.theme_color:Color | None = (
            Color(data["theme_color"]) if data.get("theme_color")
            else None
        )

        self.active_application_id:Snowflake | None = (
            Snowflake(data["application_id"]) if data.get("application_id")
            else None
        )

    @staticmethod
    async def convert(ctx, value:str) -> VoiceChannel:
        data = await find_channel_data(ctx, value, types=(2,))
        if data.get("type") != 2:
            raise BadArgument(f"'{value}' is not a 'voice' channel.")
        return VoiceChannel(data, rest_of(ctx))

@auto_slots
class DMGroup(DM):
    def __init__(self, data:dict, restapi=None):
        super().__init__(data, restapi)

        self.icon_hash:str = data.get("icon")

        self.icon:Asset = (
            Asset(restapi, f"https://cdn.discordapp.com/channel-icons/{self.id}/{self.icon_hash}") if self.icon_hash
            else None
        )
        
        self.owner_id:Snowflake = (
            Snowflake(data["owner_id"]) if data.get("owner_id")
            else None
        )

        self.name:str = data.get("name")

    async def edit(
        self,
        *,
        name:str = None,
        icon:bytes | Asset | Attachment | File = None,
        reason:str | None = None
    ):
        payload = {}
        if name is not None:
            payload["name"] = str(name)

        if icon is not None:
            raw_bytes =  await aio.call(icon.read()) if hasattr(icon, "read") else bytes(icon)
            encoded = base64.b64encode(raw_bytes).encode("utf-8")
            
            payload["icon"] = f"data:image/jpeg;base64,{encoded}"

        headers = {}
        if reason:
            headers["X-Audit-Log-Reason"] = str(reason)
        
        await self._restapi.request(
            f"channels/{str(self.id)}",
            method="PATCH",
            payload=payload,
            headers=headers
        )
    
    @staticmethod
    async def convert(ctx, value:str) -> DMGroup:
        data = await find_channel_data(ctx, value, types=(3,))
        if data.get("type") != 3:
            raise BadArgument(f"'{value}' is not a 'DM group' channel.")
        return DMGroup(data, rest_of(ctx))
        
class GuildCategory(GuildChannel):
    def __init__(self, data:dict, restapi=None):
        super().__init__(data, restapi)

    @staticmethod
    async def convert(ctx, value:str) -> GuildCategory:
        data = await find_channel_data(ctx, value, types=(4,))
        if data.get("type") != 4:
            raise BadArgument(f"'{value}' is not a 'guild category' channel.")
        return GuildCategory(data, rest_of(ctx))

class AnnouncementChannel(TextChannel):
    def __init__(self, data:dict, restapi=None):
        super().__init__(data, restapi)

    @staticmethod
    async def convert(ctx, value:str) -> AnnouncementChannel:
        data = await find_channel_data(ctx, value, types=(5,))
        if data.get("type") != 5:
            raise BadArgument(f"'{value}' is not a 'announcement' channel.")
        return AnnouncementChannel(data, rest_of(ctx))

class AnnouncementThread(ThreadChannel):
    def __init__(self, data:dict, restapi=None):
        super().__init__(data, restapi)

    @staticmethod
    async def convert(ctx, value:str) -> AnnouncementThread:
        data = await find_channel_data(ctx, value, types=(10,))
        if data.get("type") != 10:
            raise BadArgument(f"'{value}' is not a 'announcement thread' channel.")
        return AnnouncementThread(data, rest_of(ctx))

class PublicThread(ThreadChannel):
    def __init__(self, data:dict, restapi=None):
        super().__init__(data, restapi)

    @staticmethod
    async def convert(ctx, value:str) -> PublicThread:
        data = await find_channel_data(ctx, value, types=(11,))
        if data.get("type") != 11:
            raise BadArgument(f"'{value}' is not a 'public thread' channel.")
        return PublicThread(data, rest_of(ctx))

class PrivateThread(ThreadChannel):
    def __init__(self, data:dict, restapi=None):
        super().__init__(data, restapi)

    @staticmethod
    async def convert(ctx, value:str) -> PrivateThread:
        data = await find_channel_data(ctx, value, types=(12,))
        if data.get("type") != 12:
            raise BadArgument(f"'{value}' is not a 'private thread' channel.")
        return PrivateThread(data, rest_of(ctx))

class StageChannel(VoiceBase):
    def __init__(self, data:dict, restapi=None):
        super().__init__(data, restapi)

        self.description:str | None = data.get("topic")

    @staticmethod
    async def convert(ctx, value:str) -> StageChannel:
        data = await find_channel_data(ctx, value, types=(13,))
        if data.get("type") != 13:
            raise BadArgument(f"'{value}' is not a 'stage' channel.")
        return StageChannel(data, rest_of(ctx))

class ForumChannel(MessageableMixin, GuildChannel):
    def __init__(self, data:dict, restapi=None):
        super().__init__(data, restapi)

        self.template:str | None = data.get("template")
        self.description:str | None = data.get("topic")
        self.archive_duration:int = data.get("default_auto_archive_duration", 0)
        self.thread_rate_limit_per_user:int = data.get("default_thread_rate_limit_per_user", 0)

        self.available_tags:dict[Snowflake, ForumTag] = {
            Snowflake(d["id"]): ForumTag(d, restapi)
            for d in data.get("available_tags", [])
        }
        
        emoji_data = data.get("default_reaction_emoji")
        self.default_reaction:Emoji | None = (
            Emoji(emoji_data, restapi) if emoji_data
            else None
        )

        self.default_sort_order:IntEnum = ForumSortOrder(data.get("default_sort_order", 0))
        self.default_forum_layout:IntEnum = ForumLayout(data.get("default_forum_layout", 0))
        self.default_tag_setting:str = data.get("default_tag_setting")

        icon_data = data.get("icon_emoji")
        self.icon_emoji:Emoji | None= (
            Emoji(icon_data, restapi) if icon_data
            else None
        )

        self.theme_color:Color | None = (
            Color(data["theme_color"]) if data.get("theme_color")
            else None
        )
    
    @property
    def slowmode_thread_delay(self) -> int:
        return self.raw_data.get("default_thread_rate_limit_per_user", 0)
    
    @property
    def available_tags_list(self) -> list[ForumTag]:
        return list(self.available_tags.values())

    def get_tag(self, id:Snowflake = None, name:str = None) -> ForumTag | None:
        target_id = Snowflake(id) if id else None
        
        for tag in self.available_tags.values():
            if target_id is not None and tag.id != target_id:
                continue

            if name is not None and tag.name and tag.name.lower() != name.lower():
                continue

            return tag

        return None

    @staticmethod
    async def convert(ctx, value:str) -> ForumChannel:
        data = await find_channel_data(ctx, value, types=(15,))
        if data.get("type") != 15:
            raise BadArgument(f"'{value}' is not a 'forum' channel.")
        return ForumChannel(data, rest_of(ctx))
        