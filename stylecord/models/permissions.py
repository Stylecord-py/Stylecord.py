class Permissions:
    FLAGS = {
        "create_instant_invite":       1 << 0,
        "kick_members":                1 << 1,
        "ban_members":                 1 << 2,
        "administrator":               1 << 3,
        "manage_channels":             1 << 4,
        "manage_guild":                1 << 5,
        "add_reactions":               1 << 6,
        "view_audit_log":              1 << 7,
        "priority_speaker":            1 << 8,
        "stream":                      1 << 9,
        "read_messages":               1 << 10,
        "send_messages":               1 << 11,
        "send_tts_messages":           1 << 12,
        "manage_messages":             1 << 13,
        "embed_links":                 1 << 14,
        "attach_files":                1 << 15,
        "read_message_history":        1 << 16,
        "mention_everyone":            1 << 17,
        "use_external_emojis":         1 << 18,
        "view_guild_insights":         1 << 19,
        "connect":                     1 << 20,
        "speak":                       1 << 21,
        "mute_members":                1 << 22,
        "deafen_members":              1 << 23,
        "move_members":                1 << 24,
        "use_vad":                     1 << 25,
        "change_nickname":             1 << 26,
        "manage_nicknames":            1 << 27,
        "manage_roles":                1 << 28,
        "manage_webhooks":             1 << 29,
        "manage_expressions":          1 << 30,
        "use_application_commands":    1 << 31,
        "request_to_speak":            1 << 32,
        "manage_events":               1 << 33,
        "manage_threads":              1 << 34,
        "create_public_threads":       1 << 35,
        "create_private_threads":      1 << 36,
        "use_external_sounds":         1 << 37,
        "send_voice_messages":         1 << 38,
        "send_polls":                  1 << 39,
        "use_external_apps":           1 << 40,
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
                raise ValueError(f"The permission '{key}' does not exist.")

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
            "create_instant_invite", "add_reactions", "read_messages", 
            "send_messages", "send_tts_messages", "embed_links", 
            "attach_files", "read_message_history", "mention_everyone", 
            "use_external_emojis", "connect", "speak", "use_vad", 
            "change_nickname", "use_application_commands", 
            "create_public_threads", "create_private_threads", 
            "send_voice_messages", "send_polls", "use_external_sounds"
        ]
        val = 0
        for f in keys:
            val |= cls.FLAGS[f]
        return cls(value=val)

    @classmethod
    def general(cls):
        keys = [
            "create_instant_invite", "kick_members", "ban_members", 
            "administrator", "manage_channels", "manage_guild", 
            "view_audit_log", "change_nickname", "manage_nicknames", 
            "manage_roles", "manage_webhooks"
        ]
        val = 0
        for f in keys:
            val |= cls.FLAGS[f]
        return cls(value=val)

    @classmethod
    def text(cls):
        keys = [
            "add_reactions", "read_messages", "send_messages", 
            "send_tts_messages", "manage_messages", "embed_links", 
            "attach_files", "read_message_history", "mention_everyone", 
            "use_external_emojis", "manage_threads", "create_public_threads", 
            "create_private_threads", "send_voice_messages", "send_polls", 
            "use_application_commands", "use_external_apps"
        ]
        val = 0
        for f in keys:
            val |= cls.FLAGS[f]
        return cls(value=val)

    @classmethod
    def voice(cls):
        keys = [
            "priority_speaker", "stream", "connect", "speak", 
            "mute_members", "deafen_members", "move_members", 
            "use_vad", "request_to_speak", "use_external_sounds"
        ]
        val = 0
        for f in keys:
            val |= cls.FLAGS[f]
        return cls(value=val)

    #===| utilities |===#
    def is_subset(self, other: "Permissions") -> bool:
        return (self.value & other.value) == self.value

    def is_superset(self, other: "Permissions") -> bool:
        return (self.value & other.value) == other.value

    #===| funcs |===#
    def __int__(self):
        return self.value

    def __or__(self, other):
        if isinstance(other, Permissions):
            return Permissions(value=self.value | other.value)
        return NotImplemented

    def __add__(self, other):
        return self.__or__(other)

    def __sub__(self, other):
        if isinstance(other, Permissions):
            return Permissions(value=self.value & ~other.value)
        return NotImplemented

    def __and__(self, other):
        if isinstance(other, Permissions):
            return Permissions(value=self.value & other.value)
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
        if name != "administrator" and (self.value & self.FLAGS.get("administrator", 0)):
            return True
        return bool(self.value & self.FLAGS[name])

    def _set_flag(self, name, value):
        if not isinstance(value, bool):
            raise TypeError(f"The value of '{name}' must be bool, not {type(value).__name__}.")
        if value:
            self.value |= self.FLAGS[name]
        else:
            self.value &= ~self.FLAGS[name]

for flag in Permissions.FLAGS:
    setattr(
        Permissions, 
        flag,
        property(
            lambda self, f=flag: self._get_flag(f),
            lambda self, val, f=flag: self._set_flag(f, val)
        )
    )

class PermissionOverwrite:
    __slots__ = ("allow", "deny")

    def __init__(self, *, pair=None, **kwargs):
        if pair is not None:
            self.allow = Permissions(value=pair[0])
            self.deny = Permissions(value=pair[1])
        else:
            self.allow = Permissions.none()
            self.deny = Permissions.none()

        for key, val in kwargs.items():
            if key not in Permissions.FLAGS:
                raise ValueError(f"The permission '{key}' does not exist.")
            
            if val is True:
                setattr(self.allow, key, True)
                setattr(self.deny, key, False)
            elif val is False:
                setattr(self.allow, key, False)
                setattr(self.deny, key, True)
            elif val is None:
                setattr(self.allow, key, False)
                setattr(self.deny, key, False)
            else:
                raise TypeError(f"The value of '{key}' must be bool or None, not {type(val).__name__}.")

    def to_pair(self) -> tuple[int, int]:
        return self.allow.value, self.deny.value

    def is_empty(self) -> bool:
        return self.allow.value == 0 and self.deny.value == 0

    def __repr__(self):
        allows = [k for k in Permissions.FLAGS if getattr(self.allow, k)]
        denies = [k for k in Permissions.FLAGS if getattr(self.deny, k)]
        return (
            f"<{self.__class__.__name__} "
            f"allow={allows} "
            f"deny={denies}>"
        )

