import json

import pytest

from stylecord._connection import protocol
from stylecord.models.activity import Activity, ActivityType
from stylecord.models.intents import Intents
from stylecord.models.status import Status


def test_heartbeat_payload():
    assert protocol.Payloads.heartbeat(42) == {"op": 1, "d": 42}
    assert protocol.Payloads.heartbeat(None) == {"op": 1, "d": None}


def test_identify_payload_uses_int_of_intents():
    payload = protocol.Payloads.identify("tok", Intents(guilds=True, messages=True))
    assert payload["op"] == 2
    assert payload["d"]["token"] == "tok"
    assert payload["d"]["intents"] == (1 << 0) | (1 << 9)
    assert set(payload["d"]["properties"]) == {"$os", "$browser", "$device"}
    assert payload["d"]["properties"]["$browser"] == "stylecord.py"
    json.dumps(payload)


def test_identify_accepts_plain_int():
    assert protocol.Payloads.identify("t", 513)["d"]["intents"] == 513


def test_resume_payload():
    assert protocol.Payloads.resume("t", "sess", 7) == {"op": 6, "d": {"token": "t", "session_id": "sess", "seq": 7}}


def test_status_payload():
    payload = protocol.Payloads.status([Activity("hi", ActivityType.watching)], Status.idle)
    assert payload["op"] == 3
    assert payload["d"]["status"] == "idle"
    assert payload["d"]["afk"] is False
    assert payload["d"]["activities"] == [{"name": "hi", "type": 3}]
    assert isinstance(payload["d"]["since"], int)
    json.dumps(payload)


def test_status_payload_custom_activity():
    payload = protocol.Payloads.status([Activity("oi", ActivityType.custom)], Status.online)
    assert payload["d"]["activities"] == [{"type": 4, "name": "Custom Status", "state": "oi"}]


def test_status_without_type_sends_null_status():
    assert protocol.Payloads.status([], Status())["d"]["status"] is None


def test_payload_methods_work_on_instances_too():
    assert protocol.Payloads().heartbeat(1) == {"op": 1, "d": 1}


def test_route_path_and_rate_limit_key():
    route = protocol.Route("/channels/{channel_id}/messages/{message_id}", major="channel_id", channel_id=1, message_id=2)
    assert route.path == "/channels/1/messages/2"
    assert route.key == "/channels/1/messages/{id}"


def test_header_authorization():
    header = protocol.Header("abc")
    assert header.authorization["Authorization"] == "Bot abc"
    assert "User-Agent" in header.authorization


def test_header_requires_str_token():
    with pytest.raises(TypeError):
        protocol.Header(123)


def test_auto_slots_is_a_noop_for_every_class():
    """Python assigns instance.attr through type(instance).__setattr__, never through an
    instance attribute named __setattr__, so nothing is ever detected: the class comes back
    untouched. Documents current behaviour (no __slots__ gets generated)."""

    class Sample:
        def __init__(self, a, b):
            self.a = a
            self.b = b

    assert protocol.auto_slots(Sample) is Sample
    assert "__slots__" not in Sample.__dict__


@pytest.mark.xfail(strict=True, reason="auto_slots never generates __slots__ (instance-level __setattr__ is ignored by Python)")
def test_auto_slots_generates_slots():
    class Sample:
        def __init__(self, a, b):
            self.a = a
            self.b = b

    Slotted = protocol.auto_slots(Sample)
    assert set(Slotted.__slots__) == {"a", "b"}
