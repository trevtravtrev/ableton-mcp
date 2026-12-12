"""Audio clip props, follow actions, Simpler sample edits and the LOM probe.

Covers the trevo fork expansion (script 1.10.0): fail-closed validation before
any write, identity-guarded addressing for session and arrangement clips, and
the transaction verify/report path against fake Live objects.
"""
import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class FakeAudioClip(object):
    DEFAULTS = dict(name="Break", is_midi_clip=False, is_audio_clip=True, length=8.0,
                    warping=False, warp_mode=4, gain=0.0, loop_start=0.0, loop_end=8.0,
                    start_marker=0.0, end_marker=8.0, looping=True,
                    follow_action_a=0, follow_action_b=0, follow_action_a_value=0,
                    follow_action_b_value=0, follow_action_chance_a=1.0,
                    follow_action_chance_b=0.0, follow_action_jump_a=0,
                    follow_action_jump_b=0, follow_action_loop_iterations=0)

    def __init__(self, missing=()):
        fields = dict(self.DEFAULTS)
        for key in missing:
            fields.pop(key, None)
        self.__dict__.update(fields)


class FakeMidiClip(object):
    DEFAULTS = dict(name="Chords", is_midi_clip=True, is_audio_clip=False, length=4.0,
                    follow_action_a=0, follow_action_chance_a=0.5)

    def __init__(self, missing=()):
        fields = dict(self.DEFAULTS)
        for key in missing:
            fields.pop(key, None)
        self.__dict__.update(fields)


def make_setup(clip):
    rs = _load_script_module()
    inst = make_instance(rs)
    track = types.SimpleNamespace(
        name="T", devices=[],
        clip_slots=[types.SimpleNamespace(has_clip=True, clip=clip)],
        arrangement_clips=[])
    inst._song = types.SimpleNamespace(tracks=[track], master_track=types.SimpleNamespace(name="Master", clip_slots=[]))
    params = {"track_index": 0, "target_id": inst._identity_for(track),
              "location": "session", "clip_index": 0,
              "clip_id": inst._identity_for(clip)}
    return rs, inst, clip, params


# ---------------------------------------------------------------- read path

def test_get_audio_clip_props_reports_all_fields():
    rs, inst, clip, params = make_setup(FakeAudioClip())
    record = inst._cmd_get_audio_clip_props(dict(params))
    assert record["warping"] is False and record["warping"] is not None
    assert record["warp_mode"] == 4 and record["gain"] == 0.0
    assert record["loop_end"] == 8.0 and record["length"] == 8.0
    assert record["location"] == "session" and record["clip_index"] == 0


def test_get_audio_clip_props_arrangement():
    rs, inst, _, _ = make_setup(FakeAudioClip())
    arrangement = FakeAudioClip()
    arrangement.warping = True
    inst._song.tracks[0].arrangement_clips.append(arrangement)
    record = inst._cmd_get_audio_clip_props(
        {"track_index": 0, "location": "arrangement", "clip_index": 0,
         "clip_id": inst._identity_for(arrangement)})
    assert record["warping"] is True


def test_get_requires_explicit_location_and_regular_track():
    rs, inst, clip, params = make_setup(FakeAudioClip())
    with pytest.raises(ValueError, match="explicit location"):
        inst._cmd_get_audio_clip_props({"track_index": 0, "clip_index": 0})
    with pytest.raises(ValueError, match="regular track"):
        inst._cmd_get_audio_clip_props({"track_index": 0, "track_type": "master",
                                        "location": "session", "clip_index": 0})


def test_get_rejects_midi_clip_and_reports_missing_fields():
    rs, inst, clip, params = make_setup(FakeMidiClip())
    with pytest.raises(ValueError, match="not audio"):
        inst._cmd_get_audio_clip_props(dict(params))


def test_get_fields_host_does_not_expose_come_back_null():
    rs, inst, clip, params = make_setup(FakeAudioClip(missing=("warp_mode", "gain")))
    record = inst._cmd_get_audio_clip_props(dict(params))
    assert record["warp_mode"] is None and record["gain"] is None
    assert record["warping"] is False


# ---------------------------------------------------------------- write path

def test_set_warp_gain_and_mode_verified_after_tick():
    rs, inst, clip, params = make_setup(FakeAudioClip())
    op = inst._cmd_set_audio_clip_props(dict(params, warping=True, gain=-3.0, warp_mode=0))
    record = op.poll(); op.close()
    assert clip.warping is True and clip.gain == -3.0 and clip.warp_mode == 0
    assert record["warping"] is True and record["gain"] == -3.0 and record["warp_mode"] == 0


def test_set_loop_points_and_marker():
    rs, inst, clip, params = make_setup(FakeAudioClip())
    op = inst._cmd_set_audio_clip_props(dict(params, loop_start=1.0, loop_end=7.5, start_marker=1.0))
    op.poll(); op.close()
    assert (clip.loop_start, clip.loop_end, clip.start_marker) == (1.0, 7.5, 1.0)


def test_set_arrangement_audio_clip():
    rs, inst, _, _ = make_setup(FakeAudioClip())
    arrangement = FakeAudioClip()
    inst._song.tracks[0].arrangement_clips.append(arrangement)
    op = inst._cmd_set_audio_clip_props(
        {"track_index": 0, "target_id": inst._identity_for(inst._song.tracks[0]),
         "location": "arrangement", "clip_index": 0,
         "clip_id": inst._identity_for(arrangement), "warping": True})
    op.poll(); op.close()
    assert arrangement.warping is True


def test_set_unknown_field_fails_closed():
    rs, inst, clip, params = make_setup(FakeAudioClip())
    with pytest.raises(ValueError, match="Unknown audio clip field"):
        inst._cmd_set_audio_clip_props(dict(params, nope=1))
    assert clip.warping is False


def test_set_unsupported_field_fails_closed_before_any_write():
    rs, inst, clip, params = make_setup(FakeAudioClip(missing=("warp_mode",)))
    with pytest.raises(ValueError, match="unsupported on this host"):
        inst._cmd_set_audio_clip_props(dict(params, warp_mode=0, warping=True))
    assert clip.warping is False  # the supported field was never touched either


@pytest.mark.parametrize("params_over", [
    {"warp_mode": 6}, {"warp_mode": True}, {"gain": 30.0}, {"gain": -25.0},
    {"loop_end": 0.0}, {"looping": "yes"}, {"warping": 1},
])
def test_set_validates_every_field(params_over):
    rs, inst, clip, params = make_setup(FakeAudioClip())
    with pytest.raises(ValueError):
        inst._cmd_set_audio_clip_props(dict(params, **params_over))
    assert clip.warping is False and clip.gain == 0.0 and clip.warp_mode == 4


def test_set_requires_at_least_one_change():
    rs, inst, clip, params = make_setup(FakeAudioClip())
    with pytest.raises(ValueError, match="No audio clip change"):
        inst._cmd_set_audio_clip_props(dict(params))
    with pytest.raises(ValueError, match="greater than loop_start"):
        inst._cmd_set_audio_clip_props(dict(params, loop_start=2.0, loop_end=1.0))


# ------------------------------------------------------------ follow actions

def test_follow_action_write_verified():
    rs, inst, clip, params = make_setup(FakeAudioClip())
    op = inst._cmd_set_clip_follow_action(dict(
        params, follow_action_a=1, follow_action_chance_a=0.75, follow_action_jump_a=4))
    record = op.poll(); op.close()
    assert (clip.follow_action_a, clip.follow_action_chance_a, clip.follow_action_jump_a) == (1, 0.75, 4)
    assert record["follow_action_chance_a"] == 0.75


def test_follow_action_works_on_midi_clips():
    rs, inst, clip, params = make_setup(FakeMidiClip())
    op = inst._cmd_set_clip_follow_action(dict(params, follow_action_chance_a=0.9))
    op.poll(); op.close()
    assert clip.follow_action_chance_a == 0.9


def test_follow_action_ranges_fail_closed():
    rs, inst, clip, params = make_setup(FakeAudioClip())
    for over in ({"follow_action_a": 10}, {"follow_action_chance_a": 1.5},
                 {"follow_action_chance_a": -0.1}, {"follow_action_jump_a": 200},
                 {"follow_action_b_value": True}):
        with pytest.raises(ValueError):
            inst._cmd_set_clip_follow_action(dict(params, **over))
    assert clip.follow_action_a == 0


def test_follow_action_unsupported_field_fails_closed():
    rs, inst, clip, params = make_setup(FakeAudioClip(missing=("follow_action_loop_iterations",)))
    with pytest.raises(ValueError, match="unsupported on this host"):
        inst._cmd_set_clip_follow_action(dict(params, follow_action_loop_iterations=2))


# ------------------------------------------------------------- lom probe

def test_lom_capabilities_clip_probe():
    rs, inst, clip, params = make_setup(FakeMidiClip(missing=("follow_action_b",)))
    record = inst._cmd_lom_capabilities(dict(params))
    assert record["kind"] == "midi_clip"
    assert "follow_action_a" in record["present"]
    assert "follow_action_b" not in record["present"]
    assert record["values"]["follow_action_chance_a"] == 0.5


def test_lom_capabilities_device_probe_reports_simpler_surfaces():
    rs, inst, clip, _ = make_setup(FakeAudioClip())
    device = types.SimpleNamespace(class_name="OriginalSimpler", voices=1, retrigger=False,
                                   playback_mode=0,
                                   sample=types.SimpleNamespace(
                                       start_marker=0, end_marker=48000, gain=0.0,
                                       warp_mode=4, length=48000, sample_rate=44100))
    inst._song.tracks[0].devices.append(device)
    record = inst._cmd_lom_capabilities({"track_index": 0, "device_path": [0]})
    assert record["kind"] == "OriginalSimpler"
    assert set(record["sample_present"]) == {"start_marker", "end_marker", "gain", "warp_mode"}
    assert record["device_present"] == ["voices", "retrigger", "playback_mode"]


# ------------------------------------------------- Simpler sample editing

def make_simpler_setup(rs, inst):
    device = types.SimpleNamespace(class_name="OriginalSimpler", voices=8, retrigger=False,
                                   playback_mode=0,
                                   sample=types.SimpleNamespace(
                                       start_marker=0, end_marker=48000, gain=0.0,
                                       warp_mode=4, length=48000, sample_rate=44100))
    inst._song.tracks[0].devices.append(device)
    params = {"track_index": 0, "target_id": inst._identity_for(inst._song.tracks[0]),
              "device_path": [0], "device_id": inst._identity_for(device)}
    return params


def test_edit_simpler_sample_gain_and_warp_mode():
    rs, inst, clip, _ = make_setup(FakeAudioClip())
    params = make_simpler_setup(rs, inst)
    op = inst._cmd_edit_simpler(dict(params, sample_gain=-6.0, sample_warp_mode=0))
    record = op.poll(); op.close()
    sample = inst._song.tracks[0].devices[0].sample
    assert sample.gain == -6.0 and sample.warp_mode == 0
    assert record["sample"]["gain"] == -6.0 and record["sample"]["warp_mode"] == 0


def test_edit_simpler_sample_markers_and_ranges():
    rs, inst, clip, _ = make_setup(FakeAudioClip())
    params = make_simpler_setup(rs, inst)
    op = inst._cmd_edit_simpler(dict(params, sample_start_marker=100, sample_end_marker=40000))
    op.poll(); op.close()
    sample = inst._song.tracks[0].devices[0].sample
    assert (sample.start_marker, sample.end_marker) == (100, 40000)
    for over in ({"sample_gain": 25.0}, {"sample_warp_mode": 7},
                 {"sample_start_marker": -1}, {"sample_warp_mode": True}):
        with pytest.raises(ValueError):
            inst._cmd_edit_simpler(dict(params, **over))


def test_edit_simpler_without_sample_fails_closed():
    rs, inst, clip, _ = make_setup(FakeAudioClip())
    device = types.SimpleNamespace(class_name="OriginalSimpler", voices=8, retrigger=False,
                                   playback_mode=0, sample=None)
    inst._song.tracks[0].devices.append(device)
    params = {"track_index": 0, "target_id": inst._identity_for(inst._song.tracks[0]),
              "device_path": [0], "device_id": inst._identity_for(device)}
    with pytest.raises(ValueError, match="no sample loaded"):
        inst._cmd_edit_simpler(dict(params, sample_gain=-3.0))
    with pytest.raises(ValueError, match="Unsupported Simpler edit field"):
        inst._cmd_edit_simpler(dict(params, sample_nope=1))


def test_get_simpler_reports_sample_fields():
    rs, inst, clip, _ = make_setup(FakeAudioClip())
    params = make_simpler_setup(rs, inst)
    record = inst._cmd_get_simpler(dict(params))
    assert record["sample"]["start_marker"] == 0
    assert record["sample"]["end_marker"] == 48000
    assert record["sample"]["gain"] == 0.0 and record["sample"]["warp_mode"] == 4
