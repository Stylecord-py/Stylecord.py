import asyncio
import warnings

import httpx
import pytest

from stylecord.errors import discord_errors, errors, exceptions
from stylecord.errors.exceptions import DiscordException, StylecordException
from stylecord.models.colors import Colors
from stylecord.types import color as color_mod
from stylecord.types import colors as colors_mod
from stylecord.types.exponential_backoff import ExponentialBackoff
from stylecord.types.ranges import TupleRange
from stylecord.types.snowflake import Snowflake
from stylecord.types.token import Token

DOC_EXAMPLE = 175928847299117063  # Discord docs: timestamp 41944705796, worker 1, process 0, increment 7


def run(coro):
    return asyncio.run(coro)


#===| Snowflake |===#
def test_snowflake_from_int_and_str():
    assert Snowflake("123") == Snowflake(123) == 123
    assert str(Snowflake(5)) == "5"
    assert Snowflake(5).value == 5
    assert isinstance(Snowflake(5), int)


def test_snowflake_rejects_garbage():
    with pytest.raises(ValueError):
        Snowflake("abc")
    with pytest.raises(TypeError):
        Snowflake(None)


def test_snowflake_fields_match_discord_documentation_example():
    s = Snowflake(DOC_EXAMPLE)
    assert int(s) >> 22 == 41944705796
    assert s.timestamp == (41944705796 + 1420070400000) / 1000
    assert s.worker_id == 1
    assert s.process_id == 0
    assert s.increment == 7


def test_snowflake_datetime_is_the_documented_creation_moment():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        moment = Snowflake(DOC_EXAMPLE).datetime
    assert (moment.year, moment.month, moment.day, moment.hour, moment.minute, moment.second) == (2016, 4, 30, 11, 18, 25)


def test_snowflake_datetime_uses_a_deprecated_api():
    """datetime.utcfromtimestamp is deprecated since Python 3.12."""
    import sys

    if sys.version_info < (3, 12):
        pytest.skip("deprecated only from 3.12")
    with pytest.warns(DeprecationWarning):
        Snowflake(DOC_EXAMPLE).datetime


def test_snowflake_convert_extracts_id_from_text():
    assert run(Snowflake.convert(None, "<@175928847299117063>")) == DOC_EXAMPLE


@pytest.mark.xfail(strict=True, raises=NameError, reason="Snowflake.convert formats an undefined name 'argument' instead of 'value'; ValueError is never raised")
def test_snowflake_convert_rejects_text_without_id():
    with pytest.raises(ValueError):
        run(Snowflake.convert(None, "hello"))


#===| ExponentialBackoff |===#
def test_backoff_doubles_until_cap():
    b = ExponentialBackoff(base_delay=1, max_delay=5, factor=2, jitter=False)
    assert [b.next_delay() for _ in range(5)] == [1, 2, 4, 5, 5]
    assert b.attempts == 5


def test_backoff_jitter_stays_in_range():
    b = ExponentialBackoff(base_delay=2, max_delay=2, jitter=True)
    for _ in range(50):
        assert 0 <= b.next_delay() <= 2


def test_backoff_stops_at_max_attempts_and_resets():
    b = ExponentialBackoff(max_attempts=2, jitter=False)
    b.next_delay()
    b.next_delay()
    with pytest.raises(RuntimeError):
        b.next_delay()
    b.reset()
    assert b.next_delay() == 1.0


#===| TupleRange |===#
def test_tuple_range_basics():
    r = TupleRange(1, 5)
    assert tuple(r) == (1, 5) and r.start == 1 and r.maximum == 5
    assert TupleRange((2, 9)).maximum == 9
    assert "start=1" in repr(r)


@pytest.mark.parametrize("args", [(-1, 3), (5, 2), ("a", 2), (1, None), (1.5, 2)])
def test_tuple_range_rejects_invalid(args):
    with pytest.raises((TypeError, ValueError)):
        TupleRange(*args)


def test_tuple_range_next_delay_grows_linearly():
    r = TupleRange(1, 31)
    assert r.next_delay(1, 3) == 1
    assert r.next_delay(2, 3) == 21
    assert r.next_delay(3, 3) == 31
    assert r.next_delay(9, 3) == 31


#===| Color |===#
@pytest.fixture(params=[color_mod, colors_mod], ids=["color.py", "colors.py"])
def Color(request):
    return request.param.Color


def test_color_from_int_hex_and_rgb(Color):
    a, b, c = Color(0xFF8000), Color("#ff8000"), Color((255, 128, 0))
    assert a == b == c == "#FF8000"
    assert a.rgb == (255, 128, 0)
    assert a.int24 == int(a) == 0xFF8000
    assert a.hex == "#FF8000"
    assert str(a) == "0xFF8000"
    assert a.bytes == bytes((255, 128, 0))


def test_color_brightness(Color):
    assert Color(0x000000).is_dark and not Color(0xFFFFFF).is_dark
    assert Color(0xFFFFFF).brightness == pytest.approx(255)


def test_color_repr(Color):
    assert "hex=#FF0000" in repr(Color(0xFF0000))


@pytest.mark.parametrize("bad", ["#12345", (1, 2), (300, 0, 0), -1, 0x1000000, 1.5, None])
@pytest.mark.xfail(strict=True, reason="types.color raises errors.ColorsError, which does not exist in errors/errors.py (AttributeError)")
def test_color_rejects_invalid_values_with_a_color_error(Color, bad):
    with pytest.raises(errors.ColorsError):
        Color(bad)


@pytest.mark.parametrize("bad", ["#12345", (1, 2), (300, 0, 0), -1, 0x1000000, 1.5, None])
def test_color_rejects_invalid_values_somehow(Color, bad):
    with pytest.raises(Exception):
        Color(bad)


def test_color_name_requires_webcolors(Color):
    try:
        import webcolors  # noqa: F401
    except ImportError:
        with pytest.raises(errors.NotInstaledError):
            Color(0xFF0000).name
    else:
        assert Color(0xFF0000).name == "red"


def test_color_modules_are_exact_duplicates():
    import pathlib

    here = pathlib.Path(color_mod.__file__).parent
    assert (here / "color.py").read_text() == (here / "colors.py").read_text()


def test_color_themes():
    assert Colors.red == "#FF0000" and Colors.RED == "#FF0000"
    with pytest.raises(AttributeError):
        Colors.nope


def test_color_add_theme_validation():
    Colors.add_theme(" Brand ", color_mod.Color("#123456"))
    assert Colors.brand == "#123456"
    for bad in ("", "  ", "has space", "1x"):
        with pytest.raises(ValueError):
            Colors.add_theme(bad, color_mod.Color(1))
    with pytest.raises(TypeError):
        Colors.add_theme("x", "#000000")
    Colors._themes.pop("brand")


@pytest.mark.xfail(strict=True, reason="models.colors uses types.color.Color, types.colors.Color is a different class: add_theme rejects it")
def test_both_color_classes_are_interchangeable():
    Colors.add_theme("dup", colors_mod.Color(1))


#===| Errors |===#
def test_discord_exception_message_and_code():
    exc = discord_errors.NotFound("gone")
    assert exc.code == 404
    assert "gone" in str(exc) and "404" in str(exc)
    assert isinstance(exc, DiscordException)


def test_exception_without_message_or_code():
    assert "Discord Exception" in str(DiscordException())
    assert "Stylecord Exception" in str(StylecordException(reason="why"))
    assert "why" in str(StylecordException(reason="why"))


def test_discord_error_classes_and_codes():
    assert discord_errors.Forbidden().code == 403
    assert discord_errors.TooManyRequests().code == 429
    assert discord_errors.NotFound().code == 404


@pytest.mark.parametrize("code,exc", [(403, discord_errors.Forbidden), (404, discord_errors.NotFound), (429, discord_errors.TooManyRequests)])
def test_match_error_raises_matching_exception(code, exc):
    with pytest.raises(exc):
        discord_errors.match_error(code)


def test_match_error_ignores_other_codes():
    assert discord_errors.match_error(200) is None


def test_library_errors():
    assert errors.InvalidTokenError("x").code == 401
    assert errors.MissingIntent("members").code == 403
    assert "members" in str(errors.MissingIntent("members"))
    assert errors.NotInstaledError("webcolors").code == 404
    bad = errors.BadArgument("oops", reason="r")
    assert bad.message == "oops" and bad.code == 400


def test_renamed_error_identifiers_are_in_place():
    assert hasattr(discord_errors, "Forbidden") and not hasattr(discord_errors, "Forbiden")
    assert hasattr(discord_errors, "match_error") and not hasattr(discord_errors, "match_errror")


def test_warning_helper_is_inert():
    from stylecord.errors import warnings as w

    assert isinstance(w.NotInstaledWarning("x"), w.StylecordWarnings)


#===| Token |===#
GOOD = "A" * 59


@pytest.fixture
def discord_says(monkeypatch):
    seen = []

    def install(status):
        real = httpx.Client

        def handler(request):
            seen.append(request)
            return httpx.Response(status)

        monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
        return seen

    return install


def test_token_accepted_when_discord_returns_200(discord_says):
    seen = discord_says(200)
    token = Token.validate(GOOD, None)
    assert token == GOOD and isinstance(token, Token)
    assert seen[0].headers["Authorization"] == f"Bot {GOOD}"
    assert seen[0].url.path == "/api/v10/users/@me"


def test_token_rejected_when_discord_returns_401(discord_says):
    discord_says(401)
    with pytest.raises(errors.InvalidTokenError):
        Token.validate(GOOD, None)


@pytest.mark.parametrize("value", ["", "short", "x" * 101])
def test_token_size_is_checked_before_any_request(value, discord_says):
    seen = discord_says(200)
    with pytest.raises(errors.InvalidTokenError):
        Token.validate(value, None)
    assert seen == []


def test_token_must_be_a_string():
    with pytest.raises(errors.InvalidTokenError):
        Token.validate(123, None)


def test_token_network_failure_counts_as_invalid(monkeypatch):
    real = httpx.Client

    def boom(request):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(boom), **kw))
    with pytest.raises(errors.InvalidTokenError):
        Token.validate(GOOD, None)


def test_token_works_as_pydantic_annotation(discord_says):
    from pydantic import validate_call

    discord_says(200)

    @validate_call
    def f(token: Token):
        return token

    assert f(GOOD) == GOOD
