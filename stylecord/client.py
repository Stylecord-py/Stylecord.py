import inspect
from typing import List

from ._connection.shards import ShardManager
from ._shareability import aio, runner
from .errors import errors

from .types.snowflake import Snowflake
from .types.token import Token

from .models.channels import Channel
from .models.client_user import ClientUser
from .models.intents import Intents, AutoIntents
from .models.message import Message
from .models.guild import Guild
from .models.user import Member
from .models.status import Status
from .models.activities import Activity

from .ext.decorators.retry import retry

class Client:
    def __init__(self, intents:Intents | AutoIntents | str | None = "auto", shard_count:int | None = None, shard_ids:List[int] | None = None):
        if isinstance(intents, (Intents, AutoIntents)): 
            self.intents = intents
        elif isinstance(intents, str):
            if intents.lower() == "auto":
                self.intents = AutoIntents()
        else: 
            raise TypeError(f"{intents} is not valid.")
        
        # Basic information
        self.user = None
        self.id = None
        self.username = None
        self.discriminator = None
        self.avatar = None
        self.global_name = None

        # Session
        self._session_id = None
        self.session_type = None
        self.resume_gateway_url = None

        # Guilds and channels
        self.guilds = []
        self.private_channels = []
        self.relationships = []
        self.presences = []

        # Additional settings
        self.latency = None
        self.user_settings = {}
        self.application = None
        self.geo_ordered_rtc_regions = []
        self.game_relationships = []
        self.auth = {}

        # Internal control
        self.events = {}
        self.trace = []
        self.s = None

        # Shards
        self.shards = ShardManager(self, shard_count, shard_ids)

    def event(self, name=None, mode=None):
        if callable(name):                      # @bot.event
            event_name = name.__name__
            self.events[event_name] = name
            
            return name
    
        def decorator(func):                    # @bot.event("on_ready") / @bot.event()
            if mode:
                func._mode = mode
            self.events[name or func.__name__] = func
            return func
        return decorator
    
    async def dispatch(self, event_name, *args, **kwargs):
        handler = self.events.get(event_name)
        if handler:
            runner.spawn_handler(handler, *args, mode=getattr(handler, "_mode", "task"), **kwargs)
                
    def __repr__(self):
        return (
            f"<Client "
            f"username={self.username or 'None'}#{self.discriminator or 'None'} "
            f"id={self.id or 'None'} "
            f"guilds={len(self.guilds) if self.guilds else 0} "
            f"session_id={self._session_id or 'None'} "
            f"seq={self.s or 'None'}>"
        )
        
    #===| HANDLES |===#
    async def handle_connect(self):
        await self.dispatch("on_connect")
    
    async def handle_ready(self, data:dict, shard = None):
        async def _load_guilds(guild_dicts):
            restapi = shard.restapi if shard else self.shards.restapi
            fetch_guilds_dicts = [await restapi.fetch.guild(g["id"]) for g in guild_dicts]
            self.guilds = [await Guild.create(fg) for fg in fetch_guilds_dicts]
            tasks = [restapi.fetch.guild(g["id"]) for g in guild_dicts]
            fetch_guilds_dicts = await aio.gather(*tasks, return_exceptions=True)

            for fg in fetch_guilds_dicts:
                guild = await Guild.create(fg)
                self.guilds.append(guild)
                        
        self.t = data.get("t")
        self.s = data.get("s")
        self.op = data.get("op")
        d = data.get("d", {})

        # Version
        self.v = d.get("v") if d else None

        # User
        user = d.get("user", {})
        self.user = ClientUser(user)
        
        # Session
        if shard is None or shard is self.shards.main:
            self._session_id = d.get("session_id")
            self.session_type = d.get("session_type")
            self.resume_gateway_url = d.get("resume_gateway_url")

        # Structures
        self.user_settings = d.get("user_settings", {})
        self.relationships = d.get("relationships", [])
        self.private_channels = d.get("private_channels", [])
        self.presences = d.get("presences", [])
        guild_dicts = d.get("guilds", [])
        self.guilds = []
        self.guild_join_requests = d.get("guild_join_requests", [])
        self.geo_ordered_rtc_regions = d.get("geo_ordered_rtc_regions", [])
        self.game_relationships = d.get("game_relationships", [])
        self.auth = d.get("auth", {})
        self.application = d.get("application", {})
        self.trace = d.get("_trace", [])

        #asyncio.create_task(_load_guilds(guild_dicts))
        #asyncio.create_task(restapi.client._load_cache(d))
        if shard is None:
            await self.dispatch("on_ready")
            return

        was_ready = all(s.ready for s in self.shards)
        shard.ready = True

        await self.dispatch("on_shard_ready", shard.shard_id)

        if not was_ready and all(s.ready for s in self.shards):
            await self.dispatch("on_ready")

    async def handle_pong(self, ping=None, shard = None):
        self.latency = self.shards.latency if shard else ping
        await self.dispatch("on_pong", ping)

    async def handle_message(self, data, shard = None):
        message = await Message.create(data, self._restapi_of(shard))
        message.shard_id = shard.shard_id if shard else 0
        await self.dispatch("on_message", message)
    
    #===| FUNCTIONS |===#
    # • fetchs • #
    async def fetch_channel(self, channel_id:Snowflake, force:bool = False) -> "Channel":
        if not self.intents._get_flag("guilds"):
            raise errors.MissingIntent("guilds")
        
        return await self.shards.restapi.fetch.channel(str(channel_id), force)

    async def fetch_guild(self, guild_id:Snowflake, force:bool = False) -> "Guild":
        if not self.intents._get_flag("guilds"):
            raise errors.MissingIntent("guilds")
        
        return await self.shards.for_guild(guild_id).restapi.fetch.guild(str(guild_id), force)

    async def fetch_members(self, guild_id:Snowflake, force:bool = False):
        if not self.intents._get_flag("members"):
            raise errors.MissingIntent("members")

        return await self.shards.for_guild(guild_id).restapi.fetch.all_members(str(guild_id), force)

    async def fetch_member(self, guild_id:Snowflake, user_id:Snowflake, force:bool = False):
        if not self.intents._get_flag("members"):
            raise errors.MissingIntent("members")

        return await self.shards.for_guild(guild_id).restapi.fetch.member(str(guild_id), str(user_id), force)

    # • shards • #
    def _restapi_of(self, shard = None):
        if shard:
            return shard.restapi

        return self.shards.restapi if self.shards.shards else None

    @property
    def shard_count(self) -> int | None:
        return self.shards.shard_count

    @property
    def latencies(self) -> list[tuple[int, float | None]]:
        return [(shard.shard_id, shard.latency) for shard in self.shards]

    def get_shard(self, shard_id:int):
        return self.shards.get(shard_id)

    def shard_id_for(self, guild_id:Snowflake) -> int:
        return self.shards.shard_id_for(guild_id)

    # • status • #
    async def set_status(self, activity:Activity, status:Status = Status.online, shard_id:int | None = None):
        await self.shards.set_status([activity], status, shard_id)

    @retry(max_attempts=10, base_delay=1, max_delay=60)
    async def cycle_status(self, activities:List[Activity], next_status:int | float = 12, status:Status = Status.online):
        while True:
            for activity in activities:
                prioritized = self.prioritize_activity(activities, activity)
                await self.shards.set_status(prioritized, status)
                await aio.sleep(next_status)
    
    def prioritize_activity(self, activities:List[Activity], first:Activity) -> list[Activity]:
        activities = [a for a in activities if a.name != first.name]
        return [first] + activities

    # • outhers • #
    async def ping(self, timeout:int = 60, shard_id:int | None = None):
        latency = await self.shards.ping(timeout, shard_id)
        return latency
    
    #===| run |===#
    async def start(self, token:Token | str):
        token = Token(token)

        if isinstance(self.intents, AutoIntents):
            self.intents.load(self.events.keys())

        try:
            async with aio.open_scope():
                if hasattr(self, "setup_hook"):
                    func = getattr(self, "setup_hook")
                    if callable(func) and inspect.iscoroutinefunction(func):
                        await func()
                
                try:
                    await self.shards.start(token, self.intents)
                    await self.shards.stop.wait()

                    if self.shards.error:
                        raise self.shards.error
                finally:
                    await self.shards.close()
        finally:
            runner.shutdown()
        
    def run(self, token):
        token = Token(token)
        try: aio.run(self.start, token)
        except KeyboardInterrupt: pass
        