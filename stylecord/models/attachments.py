from __future__ import annotations

import base64
from pathlib import Path

from .assets import Asset

from ..types.snowflake import Snowflake, is_discord_snowflake

from .._shareability.slots import auto_slots

@auto_slots
class Attachment:
    def __init__(self, data:dict, restapi):
        self._restapi = restapi
        self.raw_data = data
        self.flags = data.get("flags", 0)

        self.id:Snowflake | int = (
            Snowflake(data["id"])
            if data.get("id")
            else None
        ) if is_discord_snowflake(data.get("id")) else int(data.get("id"))
        
        self.filename:str = data.get("filename")
        self.title:str = data.get("title")
        self.description:str = data.get("description")
        self.content_type:str = data.get("content_type")
        self.size:int = data.get("size", 1024)
        self.url:str = data.get("url")
        self.proxy_url:str = data.get("proxy_url")
        self.ephemeral:bool = data.get("ephemeral", False)
        
    @property
    def height(self) -> int:
        return self.raw_data.get("height")

    @property
    def width(self) -> int:
        return self.raw_data.get("width")
        
    @property
    def placeholder(self) -> str | Asset:
        return (
            Asset(self.raw_data["placeholder"])
            if self.raw_data.get("placeholder")
            else self.raw_data.get("placeholder")
        )

    @property
    def placeholder_version(self) -> int:
        return self.raw_data.get("placeholder_version")

    @property
    def duration_secs(self) -> float:
        return self.raw_data.get("duration_secs")

    @property
    def waveform(self) -> bytearray:
        return bytearray(base64.b64decode(self.raw_data.get("waveform")))

    @property
    def spoiler(self) -> bool:
        if self.raw_data.get("spoiler"):
            return True
    
        SPOLIER_FLAG = 1 << 3
        flags = self.flags or 0
        if (flags & SPOLIER_FLAG) != 0:
            return True
        
        if self.filename.startswith("SPOILER_"):
            return True
    
        return False

    async def read(self) -> bytes:
        return await self._restapi.get_file_buffer(self.url)

    async def save(self, destination:str | path, *, seek_begin:bool = True):
        data = await self.read()
        path = Path(destination)

        if path.is_dir():
            path = path / (self.filename or "unknown_file")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            return len(data)

        if isinstance(destination, str) or isinstance(destination, Path):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            return len(data)

        written = destination.write(data)
        if seek_begin:
            destination.seek(0)
        return written

    def __repr__(self):
        return (
            f"<{self.__class__.__name__} "
            f"id={int(self.id)} "
            f"flags={self.flags} "
            f"filename={self.filename} "
            f"size={self.size} "
            f"is_spoiler={self.spoiler}>"
        )
        