#from datetime import datetime 

from ..errors.exceptions import StylecordException
from ..types.snowflake import Snowflake

from .attachments import Attachment
from .guild import Guild
from .user import Member, User, Author

class Message:
    def __init__(self, data:dict, channel=None, guild=None, member=None, referenced_message=None, restapi=None):
        self._restapi = restapi
        self.shard_id = None

        # Identificação básica
        id = data.get("id")
        self.id = Snowflake(id)
        self.raw_data = data
        self.content = data.get("content")
        self.timestamp = data.get("timestamp")
        self.edited_timestamp = data.get("edited_timestamp")
        self.tts = data.get("tts", False)
        self.pinned = data.get("pinned", False)
        self.nonce = data.get("nonce")
        self.type = data.get("type", 0)
        self.flags = data.get("flags", 0)
        
        # Objetos relacionados
        self.member = member
        self.channel = channel
        self.guild = guild
        self.author = Author(data.get("author", {}), restapi)
        self.user = User(data.get("author", {}), restapi)
        if guild and not self.member:
            member_data = dict(data.get("member") or {})
            member_data["user"] = data.get("author", {})
            self.member = Member(member_data, restapi)
        self.referenced_message = referenced_message
            
        # Listas
        self.mentions = data.get("mentions", [])
        self.mention_roles = data.get("mention_roles", [])
        self.mention_everyone = data.get("mention_everyone", False)
        self.embeds = data.get("embeds", [])

        manager = getattr(restapi, "_manager", None)
        self.attachments = [
            manager.parse_attachment(a) if manager is not None else Attachment(a, restapi)
            for a in data.get("attachments", [])
        ]

    @classmethod
    async def create(cls, data:dict, restapi = None):
        from .channels import Channel
        
        d = data.get("d") or data
        self = cls(d, restapi=restapi)

        channel_id = d.get("channel_id")
        if channel_id and restapi is not None:
            self.channel = await restapi.fetch.channel(channel_id)

        guild_id = d.get("guild_id")
        if guild_id and restapi is not None:
            self.guild = await restapi.fetch.guild(guild_id)

        ref = d.get("referenced_message")
        if ref:
            self.referenced_message = await cls.create(ref, restapi)
        else:
            self.referenced_message = None
        
        return self

    @property
    def is_replied(self):
        return self.referenced_message is not None

    async def send(
        self,
        content:str,
        message_reference = None,
        *,
        files:list = None,
        tts:bool = False
    ):
        msg = await self.channel.send(content, message_reference, files=files, tts=tts)
        return msg

        """
        if self._restapi is None:
            raise StylecordException("This message has no restapi to send messages.")

        msg = await self._restapi.send(
            str(self.channel.id),
            content=content,
            tts=tts
        )

        return await Message.create(msg, self._restapi)
    """

    async def reply(
        self,
        content:str,
        *,
        files:list = None,
        tts:bool = False
    ):
        msg = await self.channel.send(content, self, files=files, tts=tts)
        return msg
        
        """
        if self._restapi is None:
            raise StylecordException("This message has no restapi to send messages.")
        
        msg = await self._restapi.send(
            str(self.channel.id),
            message_reference=str(self.id),
            content=content,
            tts=tts
        )
        
        return await Message.create(msg, self._restapi)
        """

    def __int__(self):
        return self.id.value
        
    def __str__(self):
        return self.content

    def __bool__(self):
        return self.id.value is not None
    
    def __repr__(self):
        return f"<Message id={self.id.value} author={self.author.name} content={self.content!r}>"

class InteractionMetadata:
    def __init__(self, data:dict):
        data = data
        self.raw_data = data

        # ===| Campos-base |===#
        self.id = (
            Snowflake(data["id"])
            if data.get("id")
            else None
        )

        self.type = data.get("type")

        self.user = (
            User(data["user"])
            if data.get("user")
            else None
        )

        self.authorizing_integration_owners = (
            data.get(
                "authorizing_integration_owners",
                {}
            )
        )

        self.original_response_message_id = (
            Snowflake(
                data["original_response_message_id"]
            )
            if data.get(
                "original_response_message_id"
            )
            else None
        )

        # =========
        # Application Command
        # =========

        self.target_message_id = (
            Snowflake(data["target_message_id"])
            if data.get("target_message_id")
            else None
        )

        self.target_user = (
            User(data["target_user"])
            if data.get("target_user")
            else None
        )

        # =========
        # Message Component
        # =========

        self.interacted_message_id = (
            Snowflake(
                data["interacted_message_id"]
            )
            if data.get(
                "interacted_message_id"
            )
            else None
        )

        # =========
        # Modal Submit
        # =========

        trigger = data.get(
            "triggering_interaction_metadata"
        )

        self.triggering_interaction_metadata = (
            InteractionMetadata(trigger)
            if trigger
            else None
        )

        # =========
        # Campos extras para compatibilidade futura
        # =========

        known = {
            "id",
            "type",
            "user",
            "authorizing_integration_owners",
            "original_response_message_id",
            "target_message_id",
            "target_user",
            "interacted_message_id",
            "triggering_interaction_metadata"
        }

        self.extra = {
            k: v
            for k, v in data.items()
            if k not in known
        }

    @property
    def is_application_command(self):
        return self.target_message_id is not None \
            or self.target_user is not None

    @property
    def is_component(self):
        return self.interacted_message_id is not None

    @property
    def is_modal_submit(self):
        return (
            self.triggering_interaction_metadata
            is not None
        )

    @property
    def is_followup(self):
        return (
            self.original_response_message_id
            is not None
        )

    @property
    def is_unknown(self):
        return (
            not self.is_application_command
            and not self.is_component
            and not self.is_modal_submit
        )

    def get(self, key, default=None):
        return self.extra.get(key, default)

    def __bool__(self):
        return self.id is not None

    def __repr__(self):
        return (
            f"<InteractionMetadata "
            f"id={self.id.value if self.id else None} "
            f"type={self.type}>"
        )
