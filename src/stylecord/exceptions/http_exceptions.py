from typing import ParamSpec

from . import base_exceptions

P = ParamSpec("P")

class HTTPException(base.StylecordException):
    def __init__(
            self,
            message: str,
            *,
            status: int | None = None,
            code: int | None = None,
            payload: object = None
        ):
        super().__init__(message)
        self.status = status
        self.code = code
        self.payload = payload

"""
BASE CODES EXCEPTIONS ─
RedirectError, ClientError, ServerError
"""
#===| CODE: 3xx |===#
class RedirectError(HTTPException):
    def __init__(self, *args: P.args, **kwargs: P.kwargs):
        super().__init__(*args, **kwargs)

#===| CODE: 4xx |===#
class ClientError(HTTPException):
    def __init__(self, *args: P.args, **kwargs: P.kwargs):
        super().__init__(*args, **kwargs)

#===| CODE: 5xx |===#
class ServerError(HTTPException):
    def __init__(self, *args: P.args, **kwargs: P.kwargs):
        super().__init__(*args, **kwargs)

"""
CODES EXCEPTIONS ─
NotModified, BadRequest, Unauthorized, Forbidden, NotFound, MethodNotAllowed, TooManyRequests, GatewayUnavailable
"""
#===| CODE: 304 |===#
class NotModified(RedirectError):
    def __init__(self, *args: P.args, **kwargs: P.kwargs):
        super().__init__(*args, **kwargs)

#===| CODE: 400 |===#
class BadRequest(ClientError):
    def __init__(self, *args: P.args, **kwargs: P.kwargs):
        super().__init__(*args, **kwargs)

#===| CODE: 401 |===#
class Unauthorized(ClientError):
    def __init__(self, *args: P.args, **kwargs: P.kwargs):
        super().__init__(*args, **kwargs)

#===| CODE: 403 |===#
class Forbidden(ClientError):
    def __init__(self, *args: P.args, **kwargs: P.kwargs):
        super().__init__(*args, **kwargs)

#===| CODE: 404 |===#
class NotFound(ClientError):
    def __init__(self, *args: P.args, **kwargs: P.kwargs):
        super().__init__(*args, **kwargs)

#===| CODE: 405 |===#
class MethodNotAllowed(ClientError):
    def __init__(self, *args: P.args, **kwargs: P.kwargs):
        super().__init__(*args, **kwargs)

#===| CODE: 429 |===#
class TooManyRequests(ClientError):
    def __init__(self, *args: P.args, **kwargs: P.kwargs):
        super().__init__(*args, **kwargs)

#===| CODE: 502 |===#
class GatewayUnavailable(ServerError):
    def __init__(self, *args: P.args, **kwargs: P.kwargs):
        super().__init__(*args, **kwargs)