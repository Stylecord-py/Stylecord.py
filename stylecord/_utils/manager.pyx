import time
from collections import Counter, OrderedDict
from urllib.parse import urlsplit, parse_qs

cdef bint changed(object current, object value):
    if isinstance(current, int) and not isinstance(current, bool) and isinstance(value, str):
        return str(current) != value

    return current != value

cdef int guild_ttl(object guild):
    return 3600 * 6 if getattr(guild, "channels", None) is not None else 900

cdef int channel_ttl(object last_message_id, double now):
    cdef long long snowflake_id

    if last_message_id:
        snowflake_id = int(last_message_id)
        if (now - ((snowflake_id >> 22) + 1420070400000) / 1000.0) < 3600:
            return 14400
        return 1800
    return 900

cdef int role_ttl(bint live):
    return 21600 if live else 900

cdef int author_ttl(object raw_data):
    return 7200 if (raw_data is not None) and ("member" in raw_data or "roles" in raw_data) else 1800

cdef int message_ttl(bint is_pinned, long long snowflake_id, double now):
    if is_pinned:
        return 21600
    if snowflake_id and (now - ((snowflake_id >> 22) + 1420070400000) / 1000.0) < 3600:
        return 14400
    return 1800

cdef int attachment_ttl(object raw_data, double now):
    cdef double expires
    cdef object url = raw_data.get("url") if raw_data else None
    cdef object ex

    if url:
        ex = parse_qs(urlsplit(url).query).get("ex")
        if ex:
            try:
                expires = int(ex[0], 16)
                return min(max(int(expires - now) - 60, 60), 86400)
            except (ValueError, OverflowError):
                return 1800

    return 1800

cdef class StateManager:
    cdef public object guilds
    cdef public int max_guilds

    cdef public object channels
    cdef public int max_channels

    cdef public object authors
    cdef public dict members
    cdef public int max_authors

    cdef public object messages
    cdef public int max_messages

    cdef public object attachments
    cdef public int max_attachments

    cdef public object roles
    cdef public int max_roles
    cdef public bint _roles_live

    cdef public long long _members_total
    cdef public dict _complete
    cdef public object _metrics
    cdef public object restapi
    
    def __init__(self, intents = None):
        self.guilds = OrderedDict()
        self.max_guilds = 2500 if intents._get_flag("guilds") else 1000

        self.channels = OrderedDict()
        self.max_channels = 37500 if intents._get_flag("guilds") else 15000

        self.authors = OrderedDict()
        self.members = {}
        self.max_authors = 450000 if intents._get_flag("guild_members") else 30000

        self.messages = OrderedDict()
        self.max_messages = 50000 if intents._get_flag("message_content") else 10000

        self.attachments = OrderedDict()
        self.max_attachments = 20000 if intents._get_flag("message_content") else 5000

        self.roles = OrderedDict()
        self.max_roles = 25000 if intents._get_flag("guilds") else 10000
        self._roles_live = intents._get_flag("guilds")
        
        self._members_total = 0
        self._complete = {}
        self._metrics = Counter()
        self.restapi = None

    #===| GUILDS |===#
    async def parse_guild(self, dict data):
        from ..models.guild import Guild
        
        cdef long long guild_id = int(data["id"])
        cdef double now = time.time()
        cdef object guild
        cdef double ts

        self._metrics["GUILDS"] += 1

        if guild_id in self.guilds:
            guild, ts = self.guilds[guild_id]

            if (now - ts) > guild_ttl(guild):
                self._metrics["EXPIRED_GUILDS"] += 1
                guild = await Guild.create(data, self.restapi)
    
            if getattr(guild, "raw_data", None) != data:
                if hasattr(guild, "raw_data"):
                    setattr(guild, "raw_data", data)
    
                key_mapping = {}
            
                for key, value in data.items():
                    attr_name = key_mapping.get(key, key)
                
                    if hasattr(guild, attr_name):
                        if getattr(guild, attr_name) != value:
                            setattr(guild, attr_name, value)

        else:
            if len(self.guilds) >= self.max_guilds:
                self.guilds.popitem(last=False)

            guild = await Guild.create(data, self.restapi)

        self.guilds[guild_id] = (guild, now)
        self.guilds.move_to_end(guild_id)

        return guild

    cpdef get_guild(self, long long guild_id):
        item = self.guilds.get(guild_id)
        if not item:
            return None
        
        cdef object guild = item[0]
        cdef double ts = item[1]
        cdef double now = time.time()

        if (now - ts) > guild_ttl(guild):
            self._metrics["EXPIRED_GUILDS"] += 1
            del self.guilds[guild_id]
            return None

        self.guilds.move_to_end(guild_id)

        return guild

    cpdef dict get_all_guilds(self):
        cdef double now = time.time()
        cdef dict valid_guilds = {}
        cdef long long guild_id
        cdef object guild
        cdef double ts

        for guild_id, (guild, ts) in list(self.guilds.items()):
            if (now - ts) > guild_ttl(guild):
                self._metrics["EXPIRED_GUILDS"] += 1
                del self.guilds[guild_id]
            else:
                valid_guilds[guild_id] = guild
                
        return valid_guilds

    #===| CHANNELS |===#
    async def parse_channel(self, dict data):
        from ..models.channels import from_dict
        
        cdef long long channel_id = int(data["id"])
        cdef double now = time.time()
        cdef object channel
        cdef double ts

        self._metrics["CHANNELS"] += 1

        if channel_id not in self.channels and len(self.channels) >= self.max_channels:
            self.channels.popitem(last=False)

        if channel_id in self.channels:
            channel, ts = self.channels[channel_id]

            if (now - ts) > channel_ttl(data.get("last_message_id"), now):
                self._metrics["EXPIRED_CHANNELS"] += 1
                channel = from_dict(data, self.restapi)
    
            if getattr(channel, "raw_data", None) != data:
                if hasattr(channel, "raw_data"):
                    setattr(channel, "raw_data", data)
    
                key_mapping = {}
            
                for key, value in data.items():
                    attr_name = key_mapping.get(key, key)
                
                    if hasattr(channel, attr_name):
                        if changed(getattr(channel, attr_name), value):
                            setattr(channel, attr_name, value)

        else:
            channel = from_dict(data, self.restapi)
                        
        self.channels[channel_id] = (channel, now)
        self.channels.move_to_end(channel_id)

        return channel

    cpdef get_channel(self, long long channel_id):
        item = self.channels.get(channel_id)
        if not item:
            return None
        
        cdef object channel = item[0]
        cdef double ts = item[1]
        cdef double now = time.time()
        cdef object raw_data = getattr(channel, "raw_data", None)
        cdef object last_message_id = raw_data.get("last_message_id") if raw_data else None

        if (now - ts) > channel_ttl(last_message_id, now):
            self._metrics["EXPIRED_CHANNELS"] += 1
            del self.channels[channel_id]
            return None

        self.channels.move_to_end(channel_id)

        return channel

    cpdef dict get_all_channels(self):
        cdef double now = time.time()
        cdef dict valid_channels = {}
        cdef long long channel_id
        cdef object channel
        cdef double ts
        cdef object raw_data
        cdef object last_message_id

        for channel_id, (channel, ts) in list(self.channels.items()):
            raw_data = getattr(channel, "raw_data", None)
            last_message_id = raw_data.get("last_message_id") if raw_data else None

            if (now - ts) > channel_ttl(last_message_id, now):
                self._metrics["EXPIRED_CHANNELS"] += 1
                del self.channels[channel_id]
            else:
                valid_channels[channel_id] = channel
                
        return valid_channels

    #===| AUTHORS |===#
    # guild_id = 0 → user (self.authors) | guild_id > 0 → member daquela guild (self.members[guild_id])
    cdef object _author_store(self, long long guild_id, bint create):
        cdef object store

        if not guild_id:
            return self.authors

        store = self.members.get(guild_id)
        if store is None and create:
            store = self.members[guild_id] = OrderedDict()

        return store

    cpdef int complete_count(self, str kind, long long guild_id, int ttl):
        item = self._complete.get((kind, guild_id))
        if not item or (time.time() - item[0]) > ttl:
            return -1

        return item[1]

    cpdef mark_complete(self, str kind, long long guild_id, int count):
        self._complete[(kind, guild_id)] = (time.time(), count)

    cdef _evict_member(self):
        cdef long long target = max(self.max_authors - self.max_authors // 100 - 1, 0)
        cdef bint removed

        self._members_total = sum(len(store) for store in self.members.values())

        for guild_id, store in list(self.members.items()):
            if self._members_total <= target:
                break

            removed = False

            while store and self._members_total > target:
                store.popitem(last=False)
                self._members_total -= 1
                removed = True

            if removed:
                self._complete.pop(("members", guild_id), None)

    cpdef clear_members(self, long long guild_id):
        store = self.members.pop(guild_id, None)
        if store:
            self._members_total -= len(store)

        self._complete.pop(("members", guild_id), None)

    cpdef list get_guild_members(self, long long guild_id, int count):
        store = self.members.get(guild_id)
        if store is None or len(store) != count:
            return None

        return [item[0] for item in store.values()]

    cpdef clear(self):
        self.guilds.clear()
        self.channels.clear()
        self.authors.clear()
        self.members.clear()
        self.messages.clear()
        self.attachments.clear()
        self.roles.clear()
        self._complete.clear()
        self._members_total = 0

    def parse_authors(self, dict data, long long guild_id = 0):
        from ..models.user import Author

        user_info = data.get("author") or data.get("user") or data
        cdef long long user_id = int(user_info["id"])
        cdef double now = time.time()
        cdef object author
        cdef object store = self._author_store(guild_id, True)
        cdef double ts
        cdef bint has_member = "member" in data or "roles" in data

        self._metrics["AUTHORS"] += 1

        if user_id in store:
            author, ts = store[user_id]

            if (now - ts) > (7200 if has_member else 1800) or (has_member and author.member is None):
                self._metrics["EXPIRED_AUTHORS"] += 1
                author = Author(data, self.restapi)
            else:
                if hasattr(author, "raw_data"):
                    setattr(author, "raw_data", data)
        else:
            if guild_id:
                if self._members_total >= self.max_authors:
                    self._evict_member()

                self._members_total += 1
            elif len(store) >= self.max_authors:
                store.popitem(last=False)

            author = Author(data, self.restapi)

        store[user_id] = (author, now)
        store.move_to_end(user_id)

        return author

    cpdef get_author(self, long long author_id, long long guild_id = 0):
        cdef object store = self._author_store(guild_id, False)
        if store is None:
            return None

        item = store.get(author_id)
        if not item:
            return None

        cdef object author = item[0]
        cdef double ts = item[1]
        cdef double now = time.time()

        if (now - ts) > author_ttl(getattr(author, "raw_data", None)):
            self._metrics["EXPIRED_AUTHORS"] += 1
            del store[author_id]
            if guild_id:
                self._members_total -= 1
            return None

        store.move_to_end(author_id)

        return author

    cpdef dict get_all_authors(self, long long guild_id = 0):
        cdef object store = self._author_store(guild_id, False)
        cdef double now = time.time()
        cdef dict valid_authors = {}
        cdef long long author_id
        cdef object author
        cdef double ts

        if store is None:
            return valid_authors

        for author_id, (author, ts) in list(store.items()):
            if (now - ts) > author_ttl(getattr(author, "raw_data", None)):
                self._metrics["EXPIRED_AUTHORS"] += 1
                del store[author_id]
                if guild_id:
                    self._members_total -= 1
            else:
                valid_authors[author_id] = author
                
        return valid_authors

    #===| MESSAGES |===#
    async def parse_message(self, dict data):
        from ..models.message import Message
        
        cdef long long message_id = int(data["id"])
        cdef double now = time.time()
        cdef object message
        cdef double ts

        self._metrics["MESSAGES"] += 1

        if message_id in self.messages:
            message, ts = self.messages[message_id]

            if (now - ts) > message_ttl(data.get("pinned", False), message_id, now):
                self._metrics["EXPIRED_MESSAGES"] += 1
                message = Message(data, restapi=self.restapi)
    
            if getattr(message, "raw_data", None) != data:
                if hasattr(message, "raw_data"):
                    setattr(message, "raw_data", data)
    
                key_mapping = {}
            
                for key, value in data.items():
                    attr_name = key_mapping.get(key, key)
                
                    if hasattr(message, attr_name):
                        if getattr(message, attr_name) != value:
                            setattr(message, attr_name, value)

        else:
            if len(self.messages) >= self.max_messages:
                self.messages.popitem(last=False)

            message = Message(data, restapi=self.restapi)

        self.messages[message_id] = (message, now)
        self.messages.move_to_end(message_id)

        return message

    cpdef get_message(self, long long message_id):
        item = self.messages.get(message_id)
        if not item:
            return None
        
        cdef object message = item[0]
        cdef double ts = item[1]
        cdef double now = time.time()
        cdef object raw_data = getattr(message, "raw_data", None)
        cdef bint is_pinned = raw_data.get("pinned", False) if raw_data else False
        cdef long long snowflake_id = int(raw_data.get("id", 0)) if raw_data and "id" in raw_data else 0

        if (now - ts) > message_ttl(is_pinned, snowflake_id, now):
            self._metrics["EXPIRED_MESSAGES"] += 1
            del self.messages[message_id]
            return None

        self.messages.move_to_end(message_id)

        return message

    cpdef dict get_all_messages(self):
        cdef double now = time.time()
        cdef dict valid_messages = {}
        cdef long long message_id
        cdef object message
        cdef double ts
        cdef object raw_data
        cdef bint is_pinned
        cdef long long snowflake_id

        for message_id, (message, ts) in list(self.messages.items()):
            raw_data = getattr(message, "raw_data", None)
            is_pinned = raw_data.get("pinned", False) if raw_data else False
            snowflake_id = int(raw_data.get("id", 0)) if raw_data and "id" in raw_data else 0

            if (now - ts) > message_ttl(is_pinned, snowflake_id, now):
                self._metrics["EXPIRED_MESSAGES"] += 1
                del self.messages[message_id]
            else:
                valid_messages[message_id] = message
                
        return valid_messages
    
    #===| ROLES |===#
    def parse_role(self, dict data, long long guild_id = 0):
        from ..models.role import Role
        
        cdef long long role_id = int(data["id"])
        cdef double now = time.time()
        cdef object role
        cdef double ts

        self._metrics["ROLES"] += 1

        if role_id not in self.roles and len(self.roles) >= self.max_roles:
            self.roles.popitem(last=False)

        if role_id in self.roles:
            role, ts = self.roles[role_id]

            if (now - ts) > role_ttl(self._roles_live):
                self._metrics["EXPIRED_ROLES"] += 1
                role = Role(data, self.restapi, guild_id)

            if getattr(role, "raw_data", None) != data:
                if hasattr(role, "raw_data"):
                    setattr(role, "raw_data", data)

                key_mapping = {}
            
                for key, value in data.items():
                    attr_name = key_mapping.get(key, key)

                    if hasattr(role, attr_name):
                        if changed(getattr(role, attr_name), value):
                            setattr(role, attr_name, value)

        else:
            role = Role(data, self.restapi, guild_id)

        self.roles[role_id] = (role, now)
        self.roles.move_to_end(role_id)

        return role

    cpdef get_role(self, long long role_id):
        item = self.roles.get(role_id)
        if not item:
            return None
        
        cdef object role = item[0]
        cdef double ts = item[1]
        cdef double now = time.time()

        if (now - ts) > role_ttl(self._roles_live):
            self._metrics["EXPIRED_ROLES"] += 1
            del self.roles[role_id]
            return None

        self.roles.move_to_end(role_id)

        return role

    cpdef dict get_all_roles(self):
        cdef double now = time.time()
        cdef dict valid_roles = {}
        cdef long long role_id
        cdef object role
        cdef double ts

        for role_id, (role, ts) in list(self.roles.items()):
            if (now - ts) > role_ttl(self._roles_live):
                self._metrics["EXPIRED_ROLES"] += 1
                del self.roles[role_id]
            else:
                valid_roles[role_id] = role
                
        return valid_roles

    cpdef clear_roles(self, long long guild_id):
        cdef long long role_id
        cdef object role
        cdef double ts

        for role_id, (role, ts) in list(self.roles.items()):
            if getattr(role, "guild_id", None) == guild_id:
                del self.roles[role_id]

    #===| ATTACHMENTS |===#
    def parse_attachment(self, dict data):
        from ..models.attachments import Attachment
        
        cdef long long attachment_id = int(data["id"])
        cdef double now = time.time()
        cdef object attachment
        cdef double ts

        self._metrics["ATTACHMENTS"] += 1

        if attachment_id in self.attachments:
            attachment, ts = self.attachments[attachment_id]

            