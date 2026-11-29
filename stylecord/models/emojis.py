from __future__ import annotations

from ..types.snowflake import Snowflake

from .._utils.convert import EMOJI_MENTION, RAW_ID, require_guild, fail

from .assets import Asset

class Emoji:
    def __init__(self, data:dict, restapi):
        self.id:int = (
            Snowflake(data["id"])
            if data.get("id")
            else None
        )
        
        self.roles:Roles = "in development"
        self.user:ParcialUser = "in development"
        self.name = data.get("name")
        
        self.is_require_colons = data.get("require_colons", True)
        self.is_managed = data.get("managed", False)
        self.is_animated = data.get("animated", False)
        self.is_available = data.get("available", False)

    @property
    def url(self) -> str | None:
        if not self.id:
            return None
        extension = "gif" if self.animated else "png"
        return f"https://cdn.discordapp.com/emojis/{self.id.value}.{extension}"

    @property
    def asset(self) -> Asset | None:
        if not self.id or not self._restapi:
            return None
        return Asset(self._restapi, self.url)
    
    @staticmethod
    async def convert(ctx, value:str) -> "Emoji":
        value = value.strip()

        m = EMOJI_MENTION.match(value)
        if m:
            return Emoji({
                "id": m.group(3),
                "name": m.group(2),
                "animated": bool(m.group(1)),
                "require_colons": True,
                "available": True,
            })

        guild = require_guild(ctx, "Emoji")
        if RAW_ID.match(value):
            for emoji in guild.emojis:
                if str(emoji.id) == value:
                    return emoji
        else:
            name = value.strip(":").lower()
            for emoji in guild.emojis:
                if (emoji.name or "").lower() == name:
                    return emoji

        raise fail("Emoji", value)

    def __str__(self) -> str:
        if self.id:
            prefix = "a:" if self.animated else ""
            return f"<{prefix}{self.name}:{self.id.value}>"
        return self.name or ""
    
    def __repr__(self):
        return (
            f"<{self.__class__.__name__} "
            f"id={self.id.value} "
            f"name={self.name} "
            f"is_animated={self.is_animated}>"
        )