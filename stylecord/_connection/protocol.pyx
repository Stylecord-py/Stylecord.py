import platform, time

cdef class Route:
    cdef readonly str path
    cdef readonly str key

    def __init__(self, str template, major=None, **params):
        self.path = template.format(**params)
        self.key = template.format(**{k: (v if k == major else "{id}") for k, v in params.items()})

cdef class Payloads:
    @staticmethod
    def heartbeat(sequencial):
        return {
            "op": 1, 
            "d": sequencial
        }
    
    @staticmethod
    def identify(token, intents, shard=None):
        payload = {
            "op": 2,
            "d": {
                "token": token,
                "intents": int(intents),
                "properties": {
                    "$os": platform.system().lower() or "custom_gateway",
                    "$browser": "stylecord.py",
                    "$device": platform.machine() or "custom_gateway"
                }
            }
        }

        if shard is not None:
            payload["d"]["shard"] = [shard.shard_id, shard.shard_count]

        return payload

    @staticmethod
    def status(activities, status):
        return {
            "op": 3,
            "d": {
                "since": int(time.time() * 1000), # timestamp
                "activities": [a.to_dict() for a in activities],
                "status": status.value,
                "afk": status.afk
            }
        }
    
    @staticmethod
    def resume(token, session_id, sequencial):
        return {
            "op": 6,
            "d": {
                "token": token,
                "session_id": session_id,
                "seq": sequencial
            }
        }


cdef class Header:
    cdef public dict authorization
    
    def __init__(self, str token):
        self.authorization = {
            "Authorization": f"Bot {token}",
            #"Content-Type": "application/json",
            "User-Agent": "Styelcord (https://www.github.com/Stylecord-py/Stylecord.py, v0.1.3)"
        }