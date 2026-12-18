import json

try:
    import orjson
except ImportError:
    orjson = None

def _default(obj):
    to_dict = getattr(obj, "to_dict", None)
    if to_dict is not None:
        return to_dict()

    try:
        return int(obj)
    except (TypeError, ValueError):
        raise TypeError(f"Type is not JSON serializable: {type(obj).__name__}")

def dumps(obj) -> bytes:
    if orjson is not None:
        return orjson.dumps(obj, default=_default)

    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, default=_default).encode()

def dumps_str(obj) -> str:
    if orjson is not None:
        return orjson.dumps(obj, default=_default).decode()

    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, default=_default)

def loads(data):
    if isinstance(data, memoryview):
        data = bytes(data)
    
    if orjson is not None:
        return orjson.loads(data)
    
    return json.loads(data)
