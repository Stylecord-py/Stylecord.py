from typing import ParamSpec

P = ParamSpec("P")

class Intents:
    FLAGS = {
        "guilds":                        1 << 0,
        "guild_members":                 1 << 1,
        "guild_moderation":              1 << 2,
        "guild_emojis_and_stickers":     1 << 3,
        "guild_integrations":            1 << 4,
        "guild_webhooks":                1 << 5,
        "guild_invites":                 1 << 6,
        "guild_voice_states":            1 << 7,
        "guild_presences":               1 << 8,
        "guild_messages":                1 << 9,
        "guild_message_reactions":       1 << 10,
        "guild_message_typing":          1 << 11,
        "direct_messages":               1 << 12,
        "direct_message_reactions":      1 << 13,
        "direct_message_typing":         1 << 14,
        "message_content":               1 << 15,
        "guild_scheduled_events":        1 << 16,
        "auto_moderation_configuration": 1 << 20,
        "auto_moderation_execution":     1 << 21,
        "guild_message_polls":           1 << 24,
        "direct_message_polls":          1 << 25,
    }
    
    __slots__ = ("value",)

    def __init__(self, value: int = None, **kwargs):
        self.value = value or 0
        
        for key, val in kwargs.items():
            if not isinstance(val, bool):
                raise TypeError(f"The value of '{key}' must be bool, not {type(val).__name__}.")
            
            if key in self.FLAGS:
                if val:
                    self.value |= self.FLAGS[key]
                else:
                    self.value &= ~self.FLAGS[key]
            else:
                raise ValueError(f"The intent '{key}' does not exist.")

    #===| factory classmethods |===#
    @classmethod
    def all(cls):
        val = 0
        for flag in cls.FLAGS.values():
            val |= flag
        return cls(value=val)

    @classmethod
    def none(cls):
        return cls(value=0)

    @classmethod
    def default(cls):
        keys = [
            "guilds", "guild_moderation", "guild_emojis_and_stickers", 
            "guild_integrations", "guild_webhooks", "guild_invites", 
            "guild_voice_states", "guild_messages", "guild_message_reactions", 
            "guild_message_typing", "direct_messages", "direct_message_reactions", 
            "direct_message_typing"
        ]
        val = 0
        for f in keys:
            val |= cls.FLAGS[f]
        return cls(value=val)

    @classmethod
    def guild(cls):
        keys = [
            "guilds", "guild_members", "guild_moderation", 
            "guild_emojis_and_stickers", "guild_integrations", 
            "guild_webhooks", "guild_invites", "guild_voice_states", 
            "guild_presences"
        ]
        val = 0
        for f in keys:
            val |= cls.FLAGS[f]
        return cls(value=val)

    @classmethod
    def messages(cls):
        keys = [
            "guild_messages", "guild_message_reactions", 
            "guild_message_typing", "message_content"
        ]
        val = 0
        for f in keys:
            val |= cls.FLAGS[f]
        return cls(value=val)

    @classmethod
    def direct(cls):
        keys = [
            "direct_messages", "direct_message_reactions", 
            "direct_message_typing"
        ]
        val = 0
        for f in keys:
            val |= cls.FLAGS[f]
        return cls(value=val)

    #===| utils |===#
    def is_subset(self, other: "Intents") -> bool:
        return (self.value & other.value) == self.value

    def is_superset(self, other: "Intents") -> bool:
        return (self.value & other.value) == other.value

    #===| funcs |===#
    def __int__(self):
        return self.value

    def __or__(self, other):
        if isinstance(other, Intents):
            return Intents(value=self.value | other.value)
        return NotImplemented

    def __add__(self, other):
        return self.__or__(other)

    def __sub__(self, other):
        if isinstance(other, Intents):
            return Intents(value=self.value & ~other.value)
        return NotImplemented

    def __and__(self, other):
        if isinstance(other, Intents):
            return Intents(value=self.value & other.value)
        return NotImplemented

    def __repr__(self):
        actives = [k for k, v in self.FLAGS.items() if self.value & v]
        return (
            f"<{self.__class__.__name__} "
            f"actives={actives} "
            f"value={self.value}>"
        )

    #===| getters e setters |===#
    def _get_flag(self, name):
        return bool(self.value & self.FLAGS[name])

    def _set_flag(self, name, value):
        if not isinstance(value, bool):
            raise TypeError(f"The value of '{name}' must be bool, not {type(value).__name__}.")
        if value:
            self.value |= self.FLAGS[name]
        else:
            self.value &= ~self.FLAGS[name]

for flag in Intents.FLAGS:
    setattr(
        Intents, 
        flag,
        property(
            lambda self, f=flag: self._get_flag(f),
            lambda self, val, f=flag: self._set_flag(f, val)
        )
    )

class AutoIntents(Intents):
    EVENT_TO_INTENT = {
        "on_message": ["guild_messages", "message_content", "direct_messages"]
    }
    
    def __init__(self, value:int = None, **kwargs):
        if value is None and not kwargs:
            base_default = super().default()
            value = base_default.value
            
            super().__init__(value=value)
        else:
            super().__init__(value=value, **kwargs)

    def load(self, events:str | list[str]):
        if not events:
            return
    
        if isinstance(events, str):
            events = [events]
    
        for event in events:
            name = event.__name__ if callable(event) else event
            required = self.EVENT_TO_INTENT.get(name)

            if not required:
                continue
                
            if isinstance(required, list):
                for intent in required:
                    setattr(self, intent, True)
            else:
                setattr(self, required, True)
                
    def reset(self, **kwargs):
        base = Intents.default()
        self.value = base.value
        
        for key, val in kwargs.items():
            setattr(self, key, val)