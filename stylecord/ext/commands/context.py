from __future__ import annotations

from typing import ParamSpec

from ...models.message import Message

P = ParamSpec("P")

class Context(Message):
    def __init__(self, data:dict | Message, restapi = None):
        if isinstance(data, Message):
            super().__init__(data.raw_data, channel=data.channel, guild=data.guild, restapi=data._restapi)
            self.shard_id = data.shard_id
        else:
            super().__init__(data, restapi=restapi)

    async def send(self, *args:P.args, **kwargs:P.kwargs):
        return await self.channel.send(*args, **kwargs)
    
    def typing(self):
        return self.channel.typing()