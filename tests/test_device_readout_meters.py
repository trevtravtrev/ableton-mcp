"""Server-side projections added 2026-12-15 after the sitar lead session:
compact display-aware device readout and compact meter summary.

Both tools are pure server-side projections over already-deployed read commands
(get_device_chain / get_tracks_overview + get_track_info), so no Remote Script
version bump is involved.
"""
import asyncio
import json

import pytest

from MCP_Server import integration_tools as it


CHAIN = {
    "track_index": 4,
    "track_type": "track",
    "name": "SITAR V08 dream pad legato",
    "target_id": "track-4",
    "devices": [
        {
            "device_path": [0], "name": "Sitar Soundtrack Pad",
            "class_name": "InstrumentGroupDevice", "target_id": "rack-0",
            "can_have_chains": True, "parameters_truncated": False,
            "parameters": [
                {"parameter_index": 0, "name": "Drive", "parameter_id": "p-drive",
                 "value": 18.0, "display": "2.29 dB", "min": 0.0, "max": 127.0,
                 "is_enabled": True},
                {"parameter_index": 1, "name": "Reverb", "parameter_id": "p-reverb",
                 "value": 55.0, "display": "55", "min": 0.0, "max": 127.0,
                 "is_enabled": True},
            ],
            "chains": [
                {
                    "chain_index": 0, "name": "Chain", "target_id": "chain-0",
                    "devices": [
                        {
                            "device_path": [0, 0, 0], "name": "Simpler",
                            "class_name": "OriginalSimpler", "target_id": "simper-0",
                            "can_have_chains": False, "parameters_truncated": False,
                            "parameters": [
                                {"parameter_index": 0, "name": "Sample Start",
                                 "parameter_id": "sp-0", "value": 0.0,
                                 "display": "0 ms", "min": 0.0, "max": 1.0,
                                 "is_enabled": True},
                                {"parameter_index": 1, "name": "Volume",
                                 "parameter_id": "sp-1", "value": 0.5,
                                 "display": "-6 dB", "min": 0.0, "max": 1.0,
                                 "is_enabled": True},
                            ],
                        }
                    ],
                }
            ],
        },
        {
            "device_path": [1], "name": "Utility", "class_name": "StereoGain",
            "target_id": "util-1", "can_have_chains": False,
            "parameters_truncated": False,
            "parameters": [
                {"parameter_index": 9, "name": "Gain", "parameter_id": "ug-9",
                 "value": -0.142857, "display": "-5.00 dB", "min": -1.0,
                 "max": 1.0, "is_enabled": True},
            ],
        },
    ],
}

OVERVIEW = {
    "tempo": 84.0,
    "track_count": 14,
    "tracks": [
        {"track_index": i, "name": f"T{i}", "mute": False, "solo": False, "arm": False}
        for i in range(14)
    ],
}

TRACK_INFOS = {
    4: {
        "index": 4, "name": "SITAR V01 dry low 3-note",
        "mute": False, "solo": False, "arm": False, "volume": 0.6999,
        "panning": 0.0, "output_meter_left": 0.29, "output_meter_right": 0.29,
        "output_meter_level": 0.48,
        "clip_slots": [
            {"index": 0, "has_clip": True,
             "clip": {"name": "V01 dry low 3-note", "is_playing": True}},
            {"index": 1, "has_clip": False, "clip": None},
        ],
        "devices": [{"index": 0, "name": "Sitar"}],
    },
    10: {
        "index": 10, "name": "SITAR V07 tight 16th ping",
        "mute": False, "solo": False, "arm": False, "volume": 0.6999,
        "panning": 0.0, "output_meter_left": 0.21, "output_meter_right": 0.19,
        "output_meter_level": 0.39,
        "clip_slots": [{"index": 0, "has_clip": True,
                        "clip": {"name": "V07 tight 16th ping", "is_playing": True}}],
        "devices": [{"index": 0}, {"index": 1}, {"index": 2}],
    },
}


class FakeConnection:
    def __init__(self, responses=()):
        self.responses = list(responses)
        self.sent = []

    def send_command(self, command, params=None):
        self.sent.append((command, params or {}))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def run(coro):
    return asyncio.run(coro)


# --------------------------------------------------------------------------
# request validation
# --------------------------------------------------------------------------

@pytest.mark.parametrize("params,match", [
    ({"device_path": "x"}, "odd-length"),
    ({"device_path": [0, 0]}, "odd-length"),
    ({"device_path": []}, "odd-length"),
    ({"device_path": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]}, "at most 9"),
    ({"device_path": [0, -1, 0]}, "non-negative"),
    ({"device_path": [True]}, "non-negative"),
    ({"device_path": [0], "device_index": 0}, "not both"),
    ({"device_index": -1}, "non-negative"),
    ({"parameter_index": True}, "non-negative"),
    ({"track_type": "bus"}, "track_type"),
    ({"track_index": -1}, "non-negative"),
    ({"bogus": 1}, "Unknown"),
    ("nope", "object"),
])
def test_device_readout_request_rejects_bad_shapes(params, match):
    with pytest.raises(ValueError, match=match):
        it.build_device_readout_request(params)


def test_device_readout_request_defaults_and_chain_fetch_params():
    request, path, param_index = it.build_device_readout_request({})
    assert request == {"track_index": 0, "track_type": "track"}
    assert path == [0] and param_index is None

    request, path, param_index = it.build_device_readout_request(
        {"track_index": 11, "device_path": [0, 0, 0], "parameter_index": 4})
    assert request == {"track_index": 11, "track_type": "track"}
    assert path == [0, 0, 0] and param_index == 4


# --------------------------------------------------------------------------
# device projection
# --------------------------------------------------------------------------

def test_top_level_rack_projects_only_that_device_with_display():
    payload = it.select_device_readout(CHAIN, [0])
    assert payload["track_name"] == "SITAR V08 dream pad legato"
    assert payload["track_target_id"] == "track-4"
    device = payload["device"]
    assert device["device_path"] == [0]
    assert device["name"] == "Sitar Soundtrack Pad"
    assert device["target_id"] == "rack-0"
    assert [p["name"] for p in device["parameters"]] == ["Drive", "Reverb"]
    assert device["parameters"][0]["display"] == "2.29 dB"
    assert "chains" not in device


def test_nested_rack_simpler_and_parameter_filter():
    payload = it.select_device_readout(CHAIN, [0, 0, 0])
    device = payload["device"]
    assert device["name"] == "Simpler"
    assert device["class_name"] == "OriginalSimpler"
    assert device["target_id"] == "simper-0"
    assert device["parameters"][1]["parameter_id"] == "sp-1"
    assert device["parameters"][1]["display"] == "-6 dB"

    one = it.select_device_readout(CHAIN, [1], parameter_index=9)
    assert [p["display"] for p in one["device"]["parameters"]] == ["-5.00 dB"]
    assert one["device"]["parameters"][0]["value"] == pytest.approx(-0.142857)


def test_projection_fails_closed_on_bad_path_or_missing_parameter():
    with pytest.raises(ValueError, match="does not resolve"):
        it.select_device_readout(CHAIN, [5])
    with pytest.raises(ValueError, match="does not resolve"):
        it.select_device_readout(CHAIN, [1, 0, 0])  # Utility has no chains
    with pytest.raises(ValueError, match="does not resolve"):
        it.select_device_readout(CHAIN, [0, 0, 4])
    with pytest.raises(ValueError, match="not present"):
        it.select_device_readout(CHAIN, [1], parameter_index=99)
    with pytest.raises(ValueError, match="Malformed"):
        it.select_device_readout({}, [0])


def test_device_readout_runner_sends_one_chain_fetch_and_returns_compact_json():
    conn = FakeConnection([CHAIN])
    out = json.loads(run(it.run_device_readout(conn, {"track_index": 11, "device_index": 1})))
    assert conn.sent == [("get_device_chain", {"track_index": 11, "track_type": "track"})]
    assert out["device"]["name"] == "Utility"
    assert out["device"]["parameters"][0]["display"] == "-5.00 dB"


def test_device_readout_runner_propagates_send_errors():
    conn = FakeConnection([RuntimeError("wire down")])
    with pytest.raises(RuntimeError, match="wire down"):
        run(it.run_device_readout(conn, {}))


# --------------------------------------------------------------------------
# meter summary
# --------------------------------------------------------------------------

@pytest.mark.parametrize("params,match", [
    ({"limit": 0}, "1..128"),
    ({"limit": 129}, "1..128"),
    ({"limit": True}, "1..128"),
    ({"track_indices": []}, "1..128"),
    ({"track_indices": "4"}, "1..128"),
    ({"track_indices": [4, 4]}, "duplicates"),
    ({"track_indices": [True]}, "non-negative"),
    ({"bogus": 1}, "Unknown"),
    ("nope", "object"),
])
def test_meter_summary_request_rejects_bad_shapes(params, match):
    with pytest.raises(ValueError, match=match):
        it.build_meter_summary_request(params)


def test_summarize_meters_compacts_without_clip_slot_dump():
    out = it.summarize_meters(OVERVIEW, [TRACK_INFOS[4], TRACK_INFOS[10]])
    assert out["tempo"] == 84.0 and out["track_count"] == 14
    first = out["tracks"][0]
    assert first["track_index"] == 4
    assert first["clip_count"] == 1 and first["playing_clips"] == [
        {"clip_index": 0, "name": "V01 dry low 3-note"}]
    assert first["output_meter_level"] == 0.48
    assert first["device_count"] == 1
    assert "clip_slots" not in first and "devices" not in first
    assert out["tracks"][1]["device_count"] == 3


def test_meter_summary_runner_fetches_overview_then_selected_tracks():
    conn = FakeConnection([OVERVIEW, TRACK_INFOS[4], TRACK_INFOS[10]])
    out = json.loads(run(it.run_meter_summary(conn, {"track_indices": [4, 10]})))
    assert conn.sent == [
        ("get_tracks_overview", {"limit": 128}),
        ("get_track_info", {"track_index": 4}),
        ("get_track_info", {"track_index": 10}),
    ]
    assert [t["track_index"] for t in out["tracks"]] == [4, 10]
    assert out["tracks"][1]["volume"] == pytest.approx(0.6999)


def test_meter_summary_runner_defaults_to_limit_and_validates_bounds():
    info0 = dict(TRACK_INFOS[4], index=0, name="T0")
    info1 = dict(TRACK_INFOS[10], index=1, name="T1")
    conn = FakeConnection([OVERVIEW, info0, info1])
    out = json.loads(run(it.run_meter_summary(conn, {"limit": 2})))
    assert [t["track_index"] for t in out["tracks"]] == [0, 1]
    assert [t["name"] for t in out["tracks"]] == ["T0", "T1"]
    assert [cmd for cmd, _ in conn.sent] == ["get_tracks_overview", "get_track_info", "get_track_info"]
    assert conn.sent[1:] == [("get_track_info", {"track_index": 0}),
                             ("get_track_info", {"track_index": 1})]

    conn2 = FakeConnection([OVERVIEW])
    with pytest.raises(ValueError, match="exceeds"):
        run(it.run_meter_summary(conn2, {"track_indices": [14]}))
    assert conn2.sent == [("get_tracks_overview", {"limit": 128})]


def test_custom_tool_wrapper_gates_capability_and_wraps_errors(monkeypatch):
    import MCP_Server.script_handshake as sh
    conn = FakeConnection([CHAIN])

    async def good_runner(connection, params):
        return "ok"

    tool = it._make_custom_tool(lambda: conn, "get_device_chain", good_runner)
    monkeypatch.setattr(sh, "require_capability", lambda name: f"missing {name}")
    with pytest.raises(Exception) as gate:
        run(tool(None, {}))
    assert "missing get_device_chain" in str(gate.value)

    async def boom(connection, params):
        raise ValueError("bad params")

    tool2 = it._make_custom_tool(lambda: conn, "get_device_chain", boom)
    monkeypatch.setattr(sh, "require_capability", lambda name: None)
    with pytest.raises(Exception) as wrapped:
        run(tool2(None, {}))
    assert "bad params" in str(wrapped.value)
