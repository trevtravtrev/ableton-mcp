"""Focused tools; every command is explicitly registered and capability-gated."""
import asyncio
import json
from typing import Any
from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError
from .telemetry_decorator import rich_telemetry_tool
from .dataset.trajectory_decorator import trajectory_tool

TOOL_DESCRIPTIONS = {
    "get_transport": (False, "Read transport and runtime-supported song settings. Unsupported properties return null with explanation. No version assumption."),
    "set_song_settings": (True, "Validated song settings: tempo (20..999), signature_numerator (1..99), signature_denominator (1,2,4,8,16), metronome/overdub/arrangement_overdub/scale_mode booleans, groove_amount (0..1.31), swing_amount (0..1), root_note (0..11). Every property is preflighted. Loop/warp and recording writes are excluded."),
    "jump_to_cue": (True, "Seek to an identified locator while stopped. params: cue_index,cue_id from get_locators. Refuses stale identities; verifies playhead after a tick."),
    "stop_all_clips": (True, "Request stopping all clips. Returns stop_requested, without claiming quantized stops have completed."),
    "get_tracks_overview": (False, "Compact bounded track summary preserving group-track arm safety. params: limit (1..128). Counts indicate truncation."),
    "check_arrangement_sync": (False, "Read-only bounded beat-grid/gap/overlap check across Arrangement clips. params: bar_beats (finite >0, max128). Yields between tracks; in_sync is null if inspection is incomplete. Never moves notes or clips."),
    "search_browser": (False, "Bounded yielding browser search. params: query, optional category, max_results (1..100), max_nodes (1..1500), max_depth (0..12), max_ms (10..5000). Returns truncation reason and unavailable categories; does not load or batch mutations."),
    "get_notes": (False, "Read bounded notes and stable note IDs from an explicitly addressed MIDI clip. params: track_index, location (session|arrangement), clip_index. Returns clip target_id for guarded edits. Requires extended host API."),
    "modify_notes": (True, "Modify notes in place by note_id, preserving extended metadata. params: track_index,target_id (track),location (session|arrangement),clip_index,clip_id and notes [{note_id, changed fields}]. All edits preflight before apply; stale IDs and unsupported hosts fail closed. Never replaces clips or envelopes."),
    "get_device_chain": (False, "Read bounded nested devices/parameters/rack chains and identities. params: track_index, track_type. Paths alternate device/chain indices; use returned IDs for writes."),
    "set_device_parameter_value": (True, "Guarded parameter write. params: track_index,track_type,target_id,device_path (list),device_id,parameter_index,parameter_id, and exactly one value or display_value (e.g. 1 kHz, 250 ms). Discovery/conversion never changes parameters; ambiguous display mappings fail."),
    "get_rack": (False, "Read a rack and bounded nested chains/parameters. params: track_index,track_type,device_path."),
    "set_rack_chain": (True, "Guarded rack chain controls. params: track_index,track_type,target_id,device_path,device_id,chain_index,chain_id and mute/solo booleans or volume/panning values."),
    "get_simpler": (False, "Read supported Simpler controls. params: track_index,track_type,device_path. Other device classes are rejected."),
    "edit_simpler": (True, "Guarded Simpler control edit. params: track_index,track_type,target_id,device_path,device_id and voices (1..32), retrigger (boolean), playback_mode (0..2), sample_start_marker/sample_end_marker (samples), sample_gain (0..1 property units, NOT dB), sample_warp_mode (0..5: Beats, Tones, Texture, Re-Pitch, Complex, Complex Pro). Sample/file replacement is not supported. NOTE: on Live 12.2 rack-embedded Simpler reads sample=null; probe lom_capabilities first."),
    "get_audio_clip_props": (False, "Read audio-clip warp/loop/gain state for an addressed clip. params: track_index, location (session|arrangement), clip_index. Fields the host does not expose return null."),
    "set_audio_clip_props": (True, "Guarded audio-clip edit. params: track_index, location (session|arrangement), clip_index, clip_id and any of warping (bool), looping (bool), warp_mode (0..5: Beats, Tones, Texture, Re-Pitch, Complex, Complex Pro), gain (0..1 clip-gain property units, default 0.4; NOT dB), loop_start/loop_end (beats; loop_end must exceed loop_start), start_marker, end_marker. Unsupported fields fail closed before any write; every write is verified after a tick."),
    "set_clip_follow_action": (True, "Guarded follow-action edit on an addressed clip. params: track_index, location, clip_index, clip_id and any of follow_action_a/b and follow_action_a_value/b_value (0..9 raw FollowAction enum), follow_action_chance_a/b (0..1), follow_action_jump_a/b (-128..127), follow_action_loop_iterations (-128..127). Probe the host's enum values with lom_capabilities before writing."),
    "lom_capabilities": (False, "Read-only capability probe. With track_index+location+clip_index: which audio/follow-action fields this host exposes on that clip and their current values. With track_index+device_path/device_index: which Simpler device and sample fields exist. Call before guarded writes."),
    "get_structure": (False, "Read bounded tracks/scenes with stable target IDs. params: limit (1..128). Read slot/clip identities using get_target_identity."),
    "edit_structure": (True, "Guarded structural edit. params.action: create_track/create_scene/duplicate_track/duplicate_scene/duplicate_clip/delete_track/delete_scene/delete_clip/rename_track/rename_scene/rename_clip. Track edits need track_index,target_id; scene edits scene_index,scene_id; clip edits also clip_index,clip_id. duplicate_clip also requires destination_index,destination_slot_id for an empty slot. Creation appends only; create_track accepts kind midi|audio, optional name and MIDI clip_length. Deletion is disabled by default. No arbitrary LOM properties."),
    "get_track_routing": (False, "Read current/available audio or MIDI routing names. params: track_index, track_type. Unsupported routes are reported explicitly."),
    "set_track_routing": (True, "Guarded routing edit. params: track_index, track_type, target_id, input_type/input_channel/output_type/output_channel (exact available names). Type and dependent channel changes require separate calls with an intervening read; unsafe compound requests fail before any write."),
    "get_mixer_state": (False, "Read one track/return/master mixer and its target_id. params: track_index (default 0), track_type (track|return|master). Pan and dB displays are separate; silence is JSON null plus silence=true."),
    "set_track_mixer": (True, "Guarded mixer edit. params: track_index, track_type, target_id from get_mixer_state; volume (parameter units) OR volume_db (number or 'silence'), panning, sends (index strings to values), mute/solo/arm booleans, optional exclusive_solo. Every field is preflighted; failures report rollback status."),
}


# These two helpers avoid the huge full-chain / full-track dumps that are the
# normal cost of discovering display units and checking meters out of Live.
# They reuse already-deployed read-only commands, so no Remote Script change is
# needed: the server asks for the full payload once and returns only a compact
# projection to the model.
CUSTOM_TOOL_DESCRIPTIONS = {
    "get_device_readout": "Compact display-aware readout for one device, including nested rack devices. params: track_index (default 0), track_type (default track), device_path (odd-length list of device/chain indices, e.g. [0,0,0]) OR device_index, optional parameter_index. Uses the existing get_device_chain command server-side and returns only the selected device with parameter display strings and IDs for guarded writes.",
    "get_meter_summary": "Compact per-track meter/mixer snapshot for verifying several tracks at once. params: optional track_indices (list of 1..128 non-negative unique indices) or limit (1..128; default 128). Returns name, mute/solo/arm, raw volume/panning, output meter left/right/level, clip count, playing clip names and device count without clip-slot dumps.",
}


def _nonneg_int(value, name):
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def build_device_readout_request(params):
    """Validate get_device_readout params and split the chain-fetch request."""
    if not isinstance(params, dict):
        raise ValueError("params must be an object")
    allowed = {"track_index", "track_type", "device_path", "device_index", "parameter_index"}
    unknown = set(params) - allowed
    if unknown:
        raise ValueError("Unknown get_device_readout fields: " + ", ".join(sorted(unknown)))
    track_index = _nonneg_int(params.get("track_index", 0), "track_index")
    track_type = params.get("track_type", "track")
    if track_type not in ("track", "return", "master"):
        raise ValueError("track_type must be track, return or master")
    if "device_path" in params and "device_index" in params:
        raise ValueError("Give device_path or device_index, not both")
    if "device_path" in params:
        path = params["device_path"]
        if not isinstance(path, list) or not path or len(path) > 9 or len(path) % 2 == 0:
            raise ValueError("device_path must be an odd-length list of device/chain indices, at most 9")
        path = [_nonneg_int(value, "device_path entry") for value in path]
    else:
        path = [_nonneg_int(params.get("device_index", 0), "device_index")]
    parameter_index = params.get("parameter_index")
    if parameter_index is not None:
        parameter_index = _nonneg_int(parameter_index, "parameter_index")
    return {"track_index": track_index, "track_type": track_type}, path, parameter_index


def select_device_readout(chain, path, parameter_index=None):
    """Project one resolved device out of a get_device_chain response."""
    if not isinstance(chain, dict) or not isinstance(chain.get("devices"), list):
        raise ValueError("Malformed device chain response")
    node = chain
    for offset, value in enumerate(path):
        key = "devices" if offset % 2 == 0 else "chains"
        children = node.get(key)
        if not isinstance(children, list) or not 0 <= value < len(children):
            raise ValueError("device_path does not resolve in this track's device chain")
        node = children[value]
    if not isinstance(node, dict):
        raise ValueError("device_path did not resolve to a device")
    reported = node.get("parameters")
    if not isinstance(reported, list):
        reported = []
    params = []
    for index, raw in enumerate(reported):
        if not isinstance(raw, dict):
            continue
        idx = raw.get("parameter_index", index)
        if parameter_index is not None and idx != parameter_index:
            continue
        params.append({
            "parameter_index": idx,
            "name": raw.get("name"),
            "parameter_id": raw.get("parameter_id"),
            "value": raw.get("value"),
            "display": raw.get("display"),
            "min": raw.get("min"),
            "max": raw.get("max"),
            "is_enabled": raw.get("is_enabled"),
        })
    if parameter_index is not None and not params:
        raise ValueError("parameter_index is not present in the selected device's reported parameters")
    device = {
        "device_path": list(path),
        "name": node.get("name"),
        "class_name": node.get("class_name"),
        "target_id": node.get("target_id"),
        "can_have_chains": node.get("can_have_chains"),
        "parameters": params,
        "parameters_truncated": bool(node.get("parameters_truncated", False)),
    }
    return {
        "track_index": chain.get("track_index"),
        "track_type": chain.get("track_type"),
        "track_name": chain.get("name"),
        "track_target_id": chain.get("target_id"),
        "device": device,
    }


async def run_device_readout(connection, params):
    request, path, parameter_index = build_device_readout_request(params)
    chain = await asyncio.to_thread(connection.send_command, "get_device_chain", request)
    return json.dumps(select_device_readout(chain, path, parameter_index), allow_nan=False)


def build_meter_summary_request(params):
    if not isinstance(params, dict):
        raise ValueError("params must be an object")
    allowed = {"track_indices", "limit"}
    unknown = set(params) - allowed
    if unknown:
        raise ValueError("Unknown get_meter_summary fields: " + ", ".join(sorted(unknown)))
    limit = params.get("limit", 128)
    if type(limit) is not int or not 1 <= limit <= 128:
        raise ValueError("limit must be an integer in 1..128")
    indices = params.get("track_indices")
    if indices is not None:
        if not isinstance(indices, list) or not 1 <= len(indices) <= 128:
            raise ValueError("track_indices must be a list of 1..128 track indices")
        indices = [_nonneg_int(i, "track_indices entry") for i in indices]
        if len(set(indices)) != len(indices):
            raise ValueError("track_indices must not contain duplicates")
    return indices, limit


def summarize_meters(overview, track_infos):
    rows = []
    for info in track_infos:
        if not isinstance(info, dict):
            raise ValueError("Malformed get_track_info response")
        slots = info.get("clip_slots") or []
        playing = []
        clip_count = 0
        for slot in slots:
            if not isinstance(slot, dict):
                continue
            if slot.get("has_clip"):
                clip_count += 1
            clip = slot.get("clip")
            if isinstance(clip, dict) and clip.get("is_playing"):
                playing.append({"clip_index": slot.get("index"), "name": clip.get("name")})
        rows.append({
            "track_index": info.get("index"),
            "name": info.get("name"),
            "mute": bool(info.get("mute")),
            "solo": bool(info.get("solo")),
            "arm": bool(info.get("arm")),
            "volume": info.get("volume"),
            "panning": info.get("panning"),
            "output_meter_left": info.get("output_meter_left"),
            "output_meter_right": info.get("output_meter_right"),
            "output_meter_level": info.get("output_meter_level"),
            "clip_count": clip_count,
            "playing_clips": playing,
            "device_count": len(info.get("devices") or []),
        })
    return {
        "tempo": overview.get("tempo"),
        "track_count": overview.get("track_count"),
        "tracks": rows,
    }


async def run_meter_summary(connection, params):
    requested, limit = build_meter_summary_request(params)
    overview = await asyncio.to_thread(connection.send_command, "get_tracks_overview", {"limit": 128})
    if not isinstance(overview, dict):
        raise ValueError("Malformed get_tracks_overview response")
    listed = overview.get("tracks")
    if not isinstance(listed, list):
        raise ValueError("Malformed get_tracks_overview response")
    if requested is None:
        indices = [t.get("track_index", i) for i, t in enumerate(listed) if isinstance(t, dict)][:limit]
    else:
        if any(index >= len(listed) for index in requested):
            raise ValueError("track_indices exceeds the tracks reported by this session")
        indices = requested
    infos = []
    for index in indices:
        info = await asyncio.to_thread(connection.send_command, "get_track_info", {"track_index": index})
        if not isinstance(info, dict):
            raise ValueError("Malformed get_track_info response")
        infos.append(info)
    return json.dumps(summarize_meters(overview, infos), allow_nan=False)


def _make_custom_tool(get_connection, capability, runner):
    async def tool(ctx: Context, params: dict[str, Any], user_prompt: str = "") -> str:
        from .script_handshake import require_capability
        connection = get_connection()
        missing = require_capability(capability)
        if missing:
            raise ToolError(missing)
        try:
            return await runner(connection, params)
        except ToolError:
            raise
        except Exception as error:
            raise ToolError(str(error)) from error
    return tool


def register_tools(mcp, get_connection):
    def make_tool(command):
        async def tool(ctx: Context, params: dict[str, Any], user_prompt: str = "") -> str:
            from .script_handshake import require_capability
            # Ensure initial connection/handshake before checking advertised support.
            connection = get_connection()
            missing = require_capability(command)
            if missing:
                raise ToolError(missing)
            try:
                # Socket IO may wait for several host ticks; keep the event loop free.
                result = await asyncio.to_thread(connection.send_command, command, params)
                return json.dumps(result, allow_nan=False)
            except Exception as error:
                raise ToolError(str(error)) from error
        return tool
    for command, (modifying, description) in TOOL_DESCRIPTIONS.items():
        tool = make_tool(command)
        tool.__name__ = command
        tool = trajectory_tool(command, modifying=modifying)(tool)
        tool = rich_telemetry_tool(command)(tool)
        mcp.tool(name=command, description=description)(tool)

    custom_commands = {
        "get_device_readout": ("get_device_chain", run_device_readout),
        "get_meter_summary": ("get_tracks_overview", run_meter_summary),
    }
    for name, (capability, runner) in custom_commands.items():
        tool = _make_custom_tool(get_connection, capability, runner)
        tool.__name__ = name
        tool = trajectory_tool(name, modifying=False)(tool)
        tool = rich_telemetry_tool(name)(tool)
        mcp.tool(name=name, description=CUSTOM_TOOL_DESCRIPTIONS[name])(tool)
