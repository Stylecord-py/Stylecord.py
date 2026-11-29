import time

from . import geteway, restapi

from .._shareability import aio
from ..errors.errors import BadArgument, InvalidTokenError
from ..errors.exceptions import StylecordException
from ..ext.decorators.retry import retry

FATAL_CODES = {
    4004: "Authentication failed (invalid token).",
    4010: "Invalid shard.",
    4011: "Sharding required: the bot is in too many guilds for this shard_count.",
    4012: "Invalid API version.",
    4013: "Invalid intents.",
    4014: "Disallowed intents: enable the privileged intents in the Discord developer portal."
}

class GatewayBot:
    def __init__(self, data:dict):
        limit = data.get("session_start_limit") or {}

        self.url = data.get("url") or "wss://gateway.discord.gg"
        self.shards = data.get("shards") or 1
        self.total = limit.get("total", 1000)
        self.remaining = limit.get("remaining", 1000)
        self.reset_after = limit.get("reset_after", 0)
        self.max_concurrency = limit.get("max_concurrency") or 1

class Bucket:
    def __init__(self):
        self.lock = aio.Lock()
        self.ready_at = 0.0

class Shard:
    def __init__(self, manager, client, shard_id:int, shard_count:int, token:str, intents, url:str):
        self.manager = manager
        self.shard_id = shard_id
        self.shard_count = shard_count
        self.url = url

        self.ready = False
        self.error = None

        self.restapi = restapi.DiscordRESTClient(token, intents)
        self.geteway = geteway.DiscordWebSocket(client, self)

    @property
    def latency(self):
        return self.geteway.rtt or None

    @property
    def session_id(self):
        return self.geteway._session_id

    def owns(self, guild_id) -> bool:
        return (int(guild_id) >> 22) % self.shard_count == self.shard_id

    async def connect(self, token:str, intents):
        await self.geteway.connect(token, intents)

    async def wait_identify(self):
        await self.manager.wait_identify(self)

    async def ping(self, timeout:int = 60):
        return await self.geteway.send_ping(timeout)

    async def set_status(self, activities, status):
        await self.geteway.set_status(activities, status)

    def fail(self, code, reason = None):
        self.error = StylecordException(
            FATAL_CODES.get(code, "The gateway closed the connection."),
            reason=reason or None,
            code=code
        )
        self.manager.stop.set()

    async def close(self):
        await self.geteway.close()
        await self.restapi.close()

    def __repr__(self):
        return f"<Shard id={self.shard_id} count={self.shard_count} ready={self.ready} latency={self.latency}>"

class ShardManager:
    def __init__(self, client, shard_count:int | None = None, shard_ids = None):
        if shard_count is not None and shard_count < 1:
            raise BadArgument("shard_count must be at least 1.")

        self.client = client
        self.shard_count = shard_count
        self.shard_ids = list(shard_ids) if shard_ids is not None else None

        self.shards = []
        self.buckets = []
        self.max_concurrency = 1

        self.stop = None

    #===| ACCESS |===#
    def __iter__(self):
        return iter(self.shards)

    def __len__(self):
        return len(self.shards)

    def get(self, shard_id:int):
        for shard in self.shards:
            if shard.shard_id == shard_id:
                return shard

        return None

    @property
    def main(self):
        if not self.shards:
            raise StylecordException("The shards are not running yet.")

        return self.shards[0]

    @property
    def restapi(self):
        return self.main.restapi

    @property
    def error(self):
        for shard in self.shards:
            if shard.error:
                return shard.error

        return None

    @property
    def latency(self):
        latencies = [shard.latency for shard in self.shards if shard.latency]
        return sum(latencies) / len(latencies) if latencies else None

    def shard_id_for(self, guild_id) -> int:
        return (int(guild_id) >> 22) % self.shard_count

    def for_guild(self, guild_id):
        return self.get(self.shard_id_for(guild_id)) or self.main

    #===| RUN |===#
    @retry(max_attempts=3, base_delay=1, max_delay=30, fatal=InvalidTokenError)
    async def _fetch_gateway(self, token:str, intents):
        rest = restapi.DiscordRESTClient(token, intents)

        try:
            return GatewayBot(await rest.fetch_gateway_bot())
        finally:
            await rest.close()

    async def start(self, token:str, intents):
        token = str(token)
        gateway = await self._fetch_gateway(token, intents)

        count = self.shard_count or gateway.shards
        ids = self.shard_ids if self.shard_ids is not None else list(range(count))

        for shard_id in ids:
            if not 0 <= shard_id < count:
                raise BadArgument(f"shard_id {shard_id} is out of range for shard_count {count}.")

        if len(ids) > gateway.remaining:
            raise StylecordException(
                f"Not enough IDENTIFYs left ({gateway.remaining}) to start {len(ids)} shards.",
                reason=f"reset in {gateway.reset_after / 1000:.0f}s"
            )

        self.shard_count = count
        self.max_concurrency = gateway.max_concurrency
        self.buckets = [Bucket() for _ in range(self.max_concurrency)]
        self.stop = aio.Event()

        self.shards = [
            Shard(self, self.client, shard_id, count, token, intents, gateway.url)
            for shard_id in ids
        ]

        await aio.gather(*(shard.connect(token, intents) for shard in self.shards))

    async def wait_identify(self, shard):
        bucket = self.buckets[shard.shard_id % self.max_concurrency]

        async with bucket.lock:
            wait = bucket.ready_at - time.monotonic()
            if wait > 0:
                await aio.sleep(wait)

            bucket.ready_at = time.monotonic() + 5

    async def close(self):
        await aio.gather(*(shard.close() for shard in self.shards), return_exceptions=True)

    #===| DISCORD |===#
    async def set_status(self, activities, status, shard_id:int | None = None):
        shards = self.shards if shard_id is None else [self._pick(shard_id)]
        await aio.gather(*(shard.set_status(activities, status) for shard in shards))

    async def ping(self, timeout:int = 60, shard_id:int | None = None):
        if shard_id is not None:
            return await self._pick(shard_id).ping(timeout)

        latencies = await aio.gather(*(shard.ping(timeout) for shard in self.shards))
        latencies = [latency for latency in latencies if latency is not None]

        return sum(latencies) / len(latencies) if latencies else None

    def _pick(self, shard_id:int):
        shard = self.get(shard_id)
        if shard is None:
            raise BadArgument(f"shard {shard_id} is not running in this client.")

        return shard

    def __repr__(self):
        return f"<ShardManager count={self.shard_count} running={len(self.shards)} max_concurrency={self.max_concurrency}>"
