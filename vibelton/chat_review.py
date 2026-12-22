"""Review step for chat: a message drafts changes, only Apply queues them.

Mirrors the Production workflow (``create_plan`` then ``execute``). Drafts live in
memory only, so a server restart throws them away.
"""
from __future__ import annotations

import copy
import math
import re
import threading
import uuid
from collections import OrderedDict
from typing import Any

from . import production
from . import queue
from . import working_copy

# What chat may ask Live to do: the bridge's actions, minus the internal ones that have their own gates
# (production_apply, composition_apply, audio_import, phase3b_arrangement_spike).
CHAT_ACTION_TYPES = frozenset((
    "set_tempo", "set_song_position", "start_playback", "stop_playback",
    "create_midi_track", "create_audio_track", "create_scene", "set_scene_name",
    "create_midi_clip", "duplicate_track", "mute_track", "copy_session_to_arrangement",
    "load_stock_instruments", "load_user_vst_instruments", "route_midi",
    "rename_tracks_from_devices", "set_track_volume", "set_track_pan", "set_send",
))

MAX_DRAFTS = 50
UNREADABLE = "The planner returned an action Vibelton cannot read, so nothing in this proposal can be applied."
UNCERTAIN = ("The result is uncertain: Vibelton could not confirm that the changes were queued. "
             "Check Live before you ask again. Vibelton will not resend them.")

LOCK = threading.Lock()
_DRAFTS: "OrderedDict[str, dict[str, Any]]" = OrderedDict()


def honest_reply(reply: Any) -> str:
    """The planner words its replies as if it queued them. Nothing is queued until Apply."""
    text = re.sub(r"\bQueued\b", "Drafted", str(reply or ""))
    return re.sub(r"\bqueued\b", "drafted", text)


def _text(value: Any) -> str:
    """A name from the planner, safe to show on one line."""
    if not isinstance(value, str):
        raise ValueError("Expected a name")
    line = " ".join(value.split())
    if not line:
        raise ValueError("Expected a name")
    return "“%s”" % (line if len(line) <= 60 else line[:59] + "…")


def _number(value: Any) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Expected a finite number")
    return number


def _plugins(action: dict[str, Any]) -> str:
    tracks = action.get("tracks")
    if not isinstance(tracks, dict) or not tracks:
        raise ValueError("Expected tracks")
    parts = []
    for track, queries in tracks.items():
        if not isinstance(queries, list) or not queries:
            raise ValueError("Expected instrument names")
        parts.append("%s on %s" % (_text(queries[0]), _text(track)))
    return ", ".join(parts)


def summarise(action: dict[str, Any]) -> str:
    """One plain-English line. Reads the same fields, with the same defaults, as the bridge."""
    kind = action["type"]
    if kind == "set_tempo":
        return "Set the tempo to %g BPM" % _number(action["bpm"]) if "bpm" in action else "Keep the current tempo"
    if kind == "set_song_position":
        return "Move the playhead to beat %g" % _number(action.get("beat", 0))
    if kind == "start_playback":
        beat = action.get("beat", action.get("start_beat"))
        return "Start playback" if beat is None else "Start Arrangement playback from beat %g" % _number(beat)
    if kind == "stop_playback":
        return "Stop playback"
    if kind == "create_midi_track":
        return "Add a MIDI track %s, or reuse one with that name" % _text(action.get("name", "AI MIDI"))
    if kind == "create_audio_track":
        return "Add an audio track %s, or reuse one with that name" % _text(action.get("name", "AI Audio"))
    if kind == "create_scene":
        return "Add a scene %s" % _text(action.get("name", "AI Scene"))
    if kind == "set_scene_name":
        return "Name scene %d %s" % (int(action.get("scene_index", 0)) + 1, _text(action.get("name", "AI Scene")))
    if kind == "create_midi_clip":
        notes = action.get("notes", [])
        if not isinstance(notes, list):
            raise ValueError("Expected a list of notes")
        return "Write a MIDI clip %s on track %s, scene %d (%d notes, %g beats)" % (
            _text(action.get("clip_name") or "Generated MIDI"), _text(action.get("track_name") or "AI MIDI"),
            int(action.get("scene_index", 0)) + 1, len(notes), _number(action.get("length_beats", 16)))
    if kind == "duplicate_track":
        return "Duplicate track %s" % _text(action.get("track_name"))
    if kind == "mute_track":
        return "Mute track %s" % _text(action.get("track_name"))
    if kind == "copy_session_to_arrangement":
        sections = action.get("sections", [])
        if not isinstance(sections, list):
            raise ValueError("Expected a list of sections")
        return "Copy Session clips into the Arrangement (%d sections). This may replace clips already there" % len(sections)
    if kind == "load_stock_instruments":
        return "Load Ableton instruments: %s" % _plugins(action)
    if kind == "load_user_vst_instruments":
        return "Load your plug-ins: %s" % _plugins(action)
    if kind == "route_midi":
        return "Send MIDI from track %s to track %s" % (
            _text(action.get("source_track")), _text(action.get("target_track")))
    if kind == "rename_tracks_from_devices":
        return "Rename generically named tracks after their devices"
    if kind == "set_track_volume":
        return "Set the volume of %s to %g dB" % (_text(action.get("track_name")), _number(action.get("db", 0)))
    if kind == "set_track_pan":
        pan = round(max(-1.0, min(1.0, _number(action.get("pan", 0)))) * 100)
        where = "centre" if not pan else "%d%% %s" % (abs(pan), "left" if pan < 0 else "right")
        return "Pan %s to %s" % (_text(action.get("track_name")), where)
    if kind == "set_send":
        level = max(0.0, min(1.0, _number(action.get("value", 0))))
        return "Set send %d of %s to %d%%" % (
            int(action.get("send_index", 0)) + 1, _text(action.get("track_name")), round(level * 100))
    raise ValueError("No summary for this action")


def _review(actions: Any) -> tuple[list[str], str | None]:
    """Summaries for every action, and why the proposal can never be applied (None if it can)."""
    if not isinstance(actions, list):
        return [], UNREADABLE
    summaries, reason = [], None
    for action in actions:
        kind = action.get("type") if isinstance(action, dict) else None
        if not isinstance(kind, str):
            summaries.append("An action Vibelton cannot read")
            reason = reason or UNREADABLE
            continue
        name = " ".join(kind.split())[:60]
        if kind not in CHAT_ACTION_TYPES:
            summaries.append("Not possible from chat: %s" % name)
            reason = reason or ("Chat cannot do “%s”, so nothing in this proposal can be applied." % name)
            continue
        try:
            summaries.append(summarise(action))
        except (ValueError, TypeError, KeyError, OverflowError):
            summaries.append("An action Vibelton cannot read: %s" % name)
            reason = reason or UNREADABLE
    return summaries, reason


def draft(actions: Any, reply: Any) -> dict[str, Any] | None:
    """A reviewable record of what chat proposes. Queues nothing. None when there is nothing to apply."""
    if not actions:
        return None
    summaries, reason = _review(actions)
    session_id = revision = set_name = None
    try:
        state, live = production._ready_state()
        session_id, revision = state.get("session_id"), live["revision"]
        set_name = working_copy.set_name(live.get("set_path")) or None
        working_copy.require(live.get("set_path"))
    except Exception as exc:
        problem = str(exc) if isinstance(exc, ValueError) else "Vibelton could not read the state Live reported"
        # A proposal is fixed when drafted, so the way forward is always to ask again.
        reason = reason or "%s. Then send the message again." % problem.rstrip(".")
    record = {
        "id": str(uuid.uuid4()),
        "reply": honest_reply(reply),
        "actions": copy.deepcopy(actions) if isinstance(actions, list) else [],
        "summaries": summaries,
        "session_id": session_id,
        "source_revision": revision,
        "set_name": set_name,
        "can_apply": reason is None,
        "reason": reason,
    }
    with LOCK:
        _DRAFTS[record["id"]] = {"status": "Draft", "record": copy.deepcopy(record)}
        while len(_DRAFTS) > MAX_DRAFTS:
            _DRAFTS.popitem(last=False)
    return record


def apply(payload: dict[str, Any]) -> dict[str, Any]:
    """Queue a stored draft exactly once, against the same Live state it was drafted from."""
    if not isinstance(payload, dict) or set(payload) != {"draft_id", "working_copy_confirmed"}:
        raise ValueError("Apply input must contain only draft_id and working_copy_confirmed")
    if payload["working_copy_confirmed"] is not True:
        raise ValueError("Save a working copy of your Live Set, then confirm it before applying")
    draft_id = payload["draft_id"]
    with LOCK:
        entry = _DRAFTS.get(draft_id) if isinstance(draft_id, str) else None
        if entry is None:
            raise ValueError("This proposal is no longer available. Send the message again.")
        if entry["status"] == "Uncertain":
            raise ValueError(UNCERTAIN)
        if entry["status"] != "Draft":
            raise ValueError("This proposal has already been submitted")
        record = entry["record"]
        if not record["can_apply"]:
            raise ValueError(record["reason"])
        state, live = production._ready_state()
        working_copy.require(live.get("set_path"))
        if state.get("session_id") != record["session_id"] or live["revision"] != record["source_revision"]:
            raise ValueError("Live project state changed; send the message again")
        actions = record["actions"]
        if any(action.get("type") not in CHAT_ACTION_TYPES for action in actions):
            raise ValueError(UNREADABLE)
        # Spend the draft before sending: if enqueue fails part-way it must never be sent twice.
        entry["status"] = "Uncertain"
        try:
            command = queue.enqueue(copy.deepcopy(actions), source="chat")
        except Exception as exc:
            raise ValueError(UNCERTAIN) from exc
        entry["status"] = "Queued"
    return {"draft_id": draft_id, "status": "Queued", "command_id": command["id"], "action_count": len(actions)}
