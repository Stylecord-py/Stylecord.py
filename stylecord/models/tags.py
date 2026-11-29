from __future__ import annotations

from ..types.snowflake import Snowflake

from .emojis import Emoji

class ForumTag:
    def __init__(self, data:dict, restapi=None):
        self.raw_data = data
        self._restapi = restapi
        
        self.id:Snowflake | None = (
            Snowflake(data["id"]) if data.get("id")
            else None
        )

        emoji_data = {"id": data.get("emoji_id"), "name": data.get("emoji_name")}
        self.emoji:Emoji | None = (
            Emoji(emoji_data, restapi) if data.get("emoji_id") or data.get("emoji_name")
            else None
        )
        self.name:str = data.get("name")
        self.is_moderated:bool = data.get("moderated", False)