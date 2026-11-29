import re
from binascii import a2b_base64, Error as _Base64Error

from ..errors import errors

# <id in base64>.<timestamp>.<hmac>
_TOKEN = re.compile(r"([\w-]{18,32})\.[\w-]{5,10}\.[\w-]{20,60}", re.ASCII)

def _user_id(part:str) -> str | None:
    try:
        return a2b_base64(part + "=" * (-len(part) % 4)).decode("ascii")
    except (_Base64Error, UnicodeDecodeError):
        return None

class Token(str):
    MIN_LENGTH = 50
    MAX_LENGTH = 100

    def __new__(cls, value):
        return super().__new__(cls, cls.validate(value))

    @classmethod
    def validate(cls, value) -> str:
        if not isinstance(value, str):
            raise errors.InvalidTokenError("A token must be a string.")

        value = value.removeprefix("Bot ").strip()

        if not (cls.MIN_LENGTH <= len(value) <= cls.MAX_LENGTH):
            raise errors.InvalidTokenError("Token with invalid size.")

        match = _TOKEN.fullmatch(value)
        if not match:
            raise errors.InvalidTokenError("Token with invalid format.")

        user_id = _user_id(match.group(1))
        if user_id is None or not user_id.isdigit():
            raise errors.InvalidTokenError("Token with invalid format.")

        return value

    @staticmethod
    async def verify(restapi) -> bool:
        try:
            await restapi.fetch_gateway_bot()
        except errors.InvalidTokenError:
            return False

        return True
