from .._shareability import aio

cdef class Fetcher:
    cdef object _rest
    cdef object _manager
    cdef dict _pending

    def __init__(self, object rest):
        self._rest = rest
        self._manager = rest._manager
        self._pending = {}

    #===| PENDING |===#
    async def _once(self, tuple key, object func, *args):
        cdef object entry, event
        cdef dict box

        while True:
            entry = self._pending.get(key)

            if entry is None:
                break

            event, box = entry
            await event.wait()

            if "error" in box:
                raise box["error"]

            if "result" in box:
                return box["result"]

        event = aio.Event()
        box = {}
        self._pending[key] = (event, box)

        try:
            box["result"] = await func(*args)
            return box["result"]

        except BaseException as e:
            if isinstance(e, Exception):
                box["error"] = e
            raise

        finally:
            self._pending.pop(key, None)
            event.set()

    #===| GUILDS |===#
    async def guild(self, str guild_id, bool force = False):
        cdef object guild

        if force:
            return await self._guild(guild_id)

        guild = self._manager.get_guild(int(guild_id))
        if guild:
            return guild

        return await self._once(("guild", guild_id), self._guild, guild_id)

    async def _guild(self, str guild_id):
        r = await self._rest.request(f"guilds/{guild_id}")
        data = r.dict()

        return await self._manager.parse_guild(data)

    async def all_guilds(self, bool force = False):
        cdef tuple key = ("guilds",)
        cdef object cached

        if force:
            return await self._all_guilds()

        cached = self._rest._index_get(key, 900, self._manager.get_guild)
        if cached is not None:
            return cached

        return await self._once(("all_guilds",), self._all_guilds)

    async def _all_guilds(self):
        cdef tuple key = ("guilds",)
        cdef list guilds = []
        cdef list ids = []
        cdef int limit = 200
        cdef dict params
        cdef object after = None, r, chunk, data

        while True:
            params = {"limit": limit}
            if after:
                params["after"] = after

            r = await self._rest.request(
                "users/@me/guilds",
                params=params
            )
            chunk = r.dict()

            if not chunk:
                break

            for data in chunk:
                guilds.append(await self._manager.parse_guild(data))
                ids.append(int(data["id"]))

            if len(chunk) < limit:
                break

            after = chunk[-1]["id"]

        self._rest._index_set(key, ids)

        return guilds

    #===| CHANNELS |===#
    async def channel(self, str channel_id, bool force = False):
        cdef object channel

        if force:
            return await self._channel(channel_id)

        channel = self._manager.get_channel(int(channel_id))
        if channel:
            return channel

        return await self._once(("channel", channel_id), self._channel, channel_id)

    async def _channel(self, str channel_id):
        r = await self._rest.request(f"channels/{channel_id}")
        data = r.dict()

        return await self._manager.parse_channel(data)

    async def all_channels(self, str guild_id, bool force = False):
        cdef tuple key = ("channels", int(guild_id))
        cdef object cached

        if force:
            return await self._all_channels(guild_id)

        cached = self._rest._index_get(key, 1800, self._manager.get_channel)
        if cached is not None:
            return cached

        return await self._once(("all_channels", guild_id), self._all_channels, guild_id)

    async def _all_channels(self, str guild_id):
        cdef tuple key = ("channels", int(guild_id))

        r = await self._rest.request(f"guilds/{guild_id}/channels")
        data = r.dict()

        channels = [await self._manager.parse_channel(channel_data) for channel_data in data]
        self._rest._index_set(key, [int(channel_data["id"]) for channel_data in data])

        return channels

    #===| ROLES |===#
    async def role(self, str guild_id, str role_id, bool force = False):
        cdef object role

        if force:
            return await self._role(guild_id, role_id)

        role = self._manager.get_role(int(role_id))
        if role:
            return role

        return await self._once(("role", guild_id, role_id), self._role, guild_id, role_id)

    async def _role(self, str guild_id, str role_id):
        r = await self._rest.request(f"guilds/{guild_id}/roles/{role_id}")
        data = r.dict()

        return self._manager.parse_role(data, int(guild_id))

    async def all_roles(self, str guild_id, bool force = False):
        cdef tuple key = ("roles", int(guild_id))
        cdef object cached

        if force:
            return await self._all_roles(guild_id)

        cached = self._rest._index_get(key, 3600, self._manager.get_role)
        if cached is not None:
            return cached

        return await self._once(("all_roles", guild_id), self._all_roles, guild_id)

    async def _all_roles(self, str guild_id):
        cdef tuple key = ("roles", int(guild_id))

        r = await self._rest.request(f"guilds/{guild_id}/roles")
        data = r.dict()

        roles = [self._manager.parse_role(role_data, int(guild_id)) for role_data in data]
        self._rest._index_set(key, [int(role_data["id"]) for role_data in data])

        return roles

    #===| USERS |===#
    async def user(self, str user_id, bool force = False):
        cdef object user

        if force:
            return await self._user(user_id)

        user = self._rest._get_user(int(user_id))
        if user:
            return user

        return await self._once(("user", user_id), self._user, user_id)

    async def _user(self, str user_id):
        r = await self._rest.request(f"users/{user_id}")
        data = r.dict()

        author = self._manager.parse_authors(data)
        return author.user

    async def all_users(self, bool force = False):
        cdef object guild_id
        cdef dict users

        if force:
            await self.all_guilds(True)

            for guild_id in self._rest._index[("guilds",)][1]:
                await self.all_members(str(guild_id), True)

        users = {user_id: author.user for user_id, author in self._manager.get_all_authors().items()}

        for guild_id in list(self._manager.members):
            for user_id, author in self._manager.get_all_authors(guild_id).items():
                users.setdefault(user_id, author.user)

        return list(users.values())

    #===| MEMBERS |===#
    async def member(self, str guild_id, str member_id, bool force = False):
        cdef object member

        if force:
            return await self._member(guild_id, member_id)

        member = self._rest._get_member(int(guild_id), int(member_id))
        if member:
            return member

        return await self._once(("member", guild_id, member_id), self._member, guild_id, member_id)

    async def _member(self, str guild_id, str member_id):
        r = await self._rest.request(f"guilds/{guild_id}/members/{member_id}")
        data = r.dict()

        author = self._manager.parse_authors(data, int(guild_id))
        return author.member

    async def all_members(self, str guild_id, bool force = False):
        cdef long long gid = int(guild_id)
        cdef int count
        cdef dict cached

        if force:
            return await self._all_members(guild_id)

        count = self._manager.complete_count("members", gid, 7200)
        if count >= 0:
            cached = self._manager.get_all_authors(gid)
            if len(cached) == count:
                return [author.member for author in cached.values()]

        return await self._once(("all_members", guild_id), self._all_members, guild_id)

    async def _all_members(self, str guild_id):
        cdef long long gid = int(guild_id)
        cdef list members = []
        cdef int limit = 1000
        cdef dict params
        cdef object after = None, r, chunk, data, author

        while True:
            params = {"limit": limit}
            if after:
                params["after"] = after

            r = await self._rest.request(
                f"guilds/{guild_id}/members",
                params=params
            )
            chunk = r.dict()

            if not chunk:
                break

            for data in chunk:
                author = self._manager.parse_authors(data, gid)
                members.append(author.member)

            if len(chunk) < limit:
                break

            after = chunk[-1]["user"]["id"]

        self._manager.mark_complete("members", gid, len(members))

        return members

    #===| MESSAGES |===#
    async def message(self, str message_id, str channel_id, bool force = False):
        cdef object message

        if force:
            return await self._message(message_id, channel_id)

        message = self._manager.get_message(int(message_id))
        if message:
            return message

        return await self._once(("message", message_id, channel_id), self._message, message_id, channel_id)

    async def _message(self, str message_id, str channel_id):
        r = await self._rest.request(f"channels/{channel_id}/messages/{message_id}")
        data = r.dict()

        return await self._manager.parse_message(data)

    #===| DMS |===#
    async def dm(self, str user_id):
        return await self._once(("dm", user_id), self._dm, user_id)

    async def _dm(self, str user_id):
        r = await self._rest.request("users/@me/channels", payload={"recipient_id": user_id})
        data = r.dict()

        return await self._manager.parse_channel(data)

    #===| OUTHERS |===#
    def __repr__(self):
        return "You shouldn't be here 😕. Yes, this is an easter egg!"
