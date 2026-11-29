import pytest

from stylecord._shareability import jsonlib

SAMPLES = [
    {"op": 1, "d": None},
    {"op": 2, "d": {"token": "x", "intents": 3276799, "properties": {"$os": "linux", "$browser": "stylecord.py", "$device": "x86_64"}}},
    {"op": 3, "d": {"since": 1700000000000, "activities": [{"name": "olá ✓", "type": 0}], "status": "online", "afk": False}},
    {"op": 6, "d": {"token": "t", "session_id": "abc", "seq": 42}},
    [1, 2.5, "ç", None, True],
]

class Activity:
    def to_dict(self):
        return {"name": "game", "type": 0}

class Flags:
    def __int__(self):
        return 513

@pytest.fixture(params=["json", "orjson"])
def backend(request, monkeypatch):
    if request.param == "json":
        monkeypatch.setattr(jsonlib, "orjson", None)
    else:
        orjson = pytest.importorskip("orjson")
        monkeypatch.setattr(jsonlib, "orjson", orjson)

    return request.param

@pytest.mark.parametrize("sample", SAMPLES)
def test_roundtrip(backend, sample):
    assert jsonlib.loads(jsonlib.dumps(sample)) == sample

def test_dumps_is_bytes_and_compact(backend):
    data = jsonlib.dumps({"op": 1, "d": None})

    assert isinstance(data, bytes)
    assert data == b'{"op":1,"d":null}'

def test_dumps_does_not_escape_utf8(backend):
    assert jsonlib.dumps({"n": "olá"}) == '{"n":"olá"}'.encode()

def test_dumps_str(backend):
    assert jsonlib.dumps_str({"op": 1}) == '{"op":1}'

INPUTS = {
    "str": lambda text: text,
    "bytes": lambda text: text.encode(),
    "bytearray": lambda text: bytearray(text.encode()),
    "memoryview": lambda text: memoryview(text.encode()),
}

@pytest.mark.parametrize("kind", list(INPUTS))
def test_loads_accepts_all_input_types(backend, kind):
    data = INPUTS[kind]('{"op":10,"d":{"heartbeat_interval":41250}}')

    assert jsonlib.loads(data) == {"op": 10, "d": {"heartbeat_interval": 41250}}

def test_default_uses_to_dict_and_int(backend):
    payload = {"activities": [Activity()], "intents": Flags()}

    assert jsonlib.loads(jsonlib.dumps(payload)) == {"activities": [{"name": "game", "type": 0}], "intents": 513}

def test_unserializable_raises_type_error(backend):
    with pytest.raises(TypeError):
        jsonlib.dumps({"x": object()})

def test_invalid_json_raises_value_error(backend):
    with pytest.raises(ValueError):
        jsonlib.loads(b"{not json")

def test_both_backends_produce_same_bytes(monkeypatch):
    orjson = pytest.importorskip("orjson")

    for sample in SAMPLES:
        monkeypatch.setattr(jsonlib, "orjson", orjson)
        fast = jsonlib.dumps(sample)
        monkeypatch.setattr(jsonlib, "orjson", None)

        assert jsonlib.dumps(sample) == fast
