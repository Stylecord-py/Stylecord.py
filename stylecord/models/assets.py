from __future__ import annotations

import urllib.parse
from pathlib import Path

from .._shareability.slots import auto_slots

from ..types.snowflake import Snowflake

FORMAT_MAP = {
    1: "png",
    2: "png",
    3: "json",
    4: "gif"
}
FORMATS = ["png", "jpg", "jpeg", "webp",
          "gif", "apng", "json"]

@auto_slots
class Asset:
    BASE = "https://cdn.discordapp.com"
    
    def __init__(
        self,
        restapi,
        path:str,
        format:str | None = None,
        size:int | None = 1024,
        animated:bool = False
    ):
        if size is not None:
            if not (16 <= size <= 4096 and (size & (size - 1)) == 0):
                raise ValueError('size must be a power of 2 between 16 and 4096')

        self._restapi = restapi
        
        self.path:str = path
        self.format:str = format
        self.size:int = size
        self.animated:bool = animated

    @property
    def url(self) -> str | None:
        if not self.path:
            return None
            
        ext = self._create_ext(self.format)
        base_url = f"{self.BASE}/{self.path}.{ext}"

        query_params = self._query_params(self.size)
        if query_string := urllib.parse.urlencode(query_params):
            return f"{base_url}?{query_string}"
            
        return base_url

    def url_as(self, *, size:int = None, format:str = None) -> str | None:
        if not self.path:
            return None

        ext = self._create_ext(format)
        base_url = f"{self.BASE}/{self.path}.{ext}"

        query_params = self._query_params(size)
        if query_string := urllib.parse.urlencode(query_params):
            return f"{base_url}?{query_string}"
            
        return base_url

    def replace(self, *, format:str = None, size:int = None) -> "Asset":
        return self.__class__(
            self.path,
            self._create_ext(format),
            size if size is not None else self.size,
            self.animated
        )

    async def read(self) -> bytes:
        return await self._restapi.get_file_buffer(self.path)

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

    def to_attachment(self, *, format:str = None, size:int = 1024) -> Attachment:
        from .attachments import Attachment
        
        if not (16 <= size <= 4096 and (size & (size - 1)) == 0):
            raise ValueError('size must be a power of 2 between 16 and 4096')

        ext = self._create_ext(format)
        data = {
            "size": size,
            "url": f"{path}.{ext}"
        }
        
        return Attachment(data, restapi)
        
    def __repr__(self):
        return (
            f"<{self.__class__.__name__} "
            f"path={self.path} "
            f"format={self.format} "
            f"size={self.size} "
            f"is_animated={self.animated}>"
        )

    #===| internal functions |===#
    def _create_ext(self, format:str) -> str:
        if format is not None and format in FORMATS:
            ext = format
        else:
            ext = (
                self.format if self.format in FORMATS
                else "gif" if self.animated
                else "png"
            )
    
        return ext

    def _query_params(self, size:int = None) -> dict:
        if size is not None:
            if not (16 <= size <= 4096 and (size & (size - 1)) == 0):
                raise ValueError('size must be a power of 2 between 16 and 4096')
            return {"size": size}
        
        return {}

class GuildAssets: pass
class StickerAssets: pass
class UserAssets: pass
"""
@auto_slots
class EmojiAsset(Asset):
    def __init__(self, restapi, data:dict):
        super().__init__(
            restapi,
            f"emojis/{data.get('id')}",
            "gif" if data.get("animated") else "png",
            None,
            data.get("animated")
        )

        self.id:int = (
            Snowflake(data["id"])
            if data.get("id")
            else None
        )
        self.name:str = data.get("name")
        self.roles:"Roles" = "in development"
        self.user:"ParcialUser" = "in development"
        self.require_colons:bool = data.get("require_colons", True)
        self.managed:bool = data.get("managed", False)
"""