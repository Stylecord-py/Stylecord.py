from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..types.snowflake import Snowflake

from .assets import Asset

@dataclass(slots=True)
class PartialUser:
    _http_client: object | None = None
    raw_data: dict = {}
    
    id: Snowflake = None
    avatar: Asset = None
    decoration: AvatarDecoration = None
    
    name: str = None
    discriminator: str = None
    global_name: str = None
    avatar_hash: str = None
    flags: int = None

    def __post_init__(self):
        if not isinstance(self.id, Snowflake):
            self.id = Snowflake(self.id)

        if not isinstance(self.avatar, Asset):
            self.avatar = Asset(f"avatars/{str(self.id)}/{self.raw_data}")

    def __repr__(self):
        return (
            f"<{type(self).__name__} "
            f"display_name={self.display_name} "
            f"display_tag={self.display_tag} "
            f"discriminator={self.discriminator}>"
        )
    
    @property
    def display_name(self) -> str:
        return self.global_name or self.name

    @property
    def tag(self) -> str:
        return f"{self.name}#{self.discriminator}"

    @property
    def display_tag(self) -> str:
        return f"{self.display_name}#{self.discriminator or '0000'}"
    
    @classmethod
    def _base_kwargs(cls, data: dict[str, Any], http_client = None) -> dict[str, Any]:
        if not data:
            raise ValueError("Payload was empty or invalid.")

        id = (
            Snowflake(data["id"]) 
            if data.get("id") else None
        )
        avatar = (
            Asset(f"avatars/{str(id)}", http_client=http_client, hash=data['avatar'])
            if data.get("avatar") else None
        )
        decoration = (
            AvatarDecoration(data["avatar_decoration_data"])
            if data.get("avatar_decoration_data") else None
        )
        
        return {
            "_http_client": http_client,
            "raw_data": data,
            
            "id": id,
            "avatar": avatar,
            "decoration": decoration,
        
            "name": data.get("username"),
            "discriminator": data.get("discriminator"),
            "global_name": data.get("global_name"),
            "flags": int(data.get("public_flags", 0)),
        }

    @classmethod
    def from_payload(cls, data: dict[str, Any], http_client = None) -> PartialUser:
        base = cls._base_kwargs(data, http_client)
        return cls(**base)

@dataclass(slots=True)
class User(PartialUser):
    is_bot: bool = False
    is_system: bool = False
    mfa_enabled: bool = False
    
    def __post_init__(self):
        super().__post_init__()

    @classmethod
    def _user_kwargs(self, data: dict[str, Any], http_client = None) -> dict[str, Any]:
        base = cls._base_kwargs(data, http_client)

        banner = (
            Asset(f"banners/{str(base['id'])}", http_client, hash=data['banner_hash'])
            if data.get("banner_hash") else None
        )
        
        return {
            "banner": banner,
            
            "is_bot": bool(data.get("bot", False))
            "is_system": bool(data.get("system", False)),
            "mfa_enabled": bool(data.get("mfa_enabled", False)),
        }

    @classmethod
    def from_payload(self, data: dict[str, Any], http_client = None) -> User:
        user = cls._user_kwargs(data, http_client)
        return cls(**user)