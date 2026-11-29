from .exceptions import DiscordException

def match_error(code):
    match code:
        case 403:
            raise Forbidden("Unknown or without permission.")
        
        case 404:
            raise NotFound("Nothing was found.")

        case 429:
            raise TooManyRequests("Timeout reached, too many requests.")

class Forbidden(DiscordException):
    def __init__(self, msg=None):
        super().__init__(msg, code=403)
        
class NotFound(DiscordException):
    def __init__(self, msg=None):
        super().__init__(msg, code=404)

class TooManyRequests(DiscordException):
    def __init__(self, msg=None):
        super().__init__(msg, code=429)