"""The tools offered to an MCP client (Codex, Claude Code): seven that only read, and ``request_apply``.

Rules every tool follows:

* Nothing here can queue a command or call a cloud planner. ``seal`` also disables those functions for the
  whole server process. ``request_apply`` writes one request file, which does nothing until a person
  approves it in the Vibelton app. See ``mcp_requests``.
* A client may forward results to its AI provider, so results hold only opaque IDs, numbers, fixed words
  and the control names of Ableton's own devices. Never a track, clip, section, Set or device name, a rack
  macro or plug-in control name, a path, a note or a raw error message.
* A result says "verified" only when the bridge's latest reading of Live was taken after the job finished
  and shows everything the job asked for.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import secrets
import struct
import time
from collections import Counter, OrderedDict
from pathlib import Path
from typing import Any

from . import composition, composition_service, errors, mcp_requests, music_theory, planner, production, queue, samples, working_copy
from .chat_review import CHAT_ACTION_TYPES
from .mcp_requests import ABLETON_DEVICES, is_ableton_device as _names_shown  # noqa: F401 (the list is part of this module's contract)

TOOLS: list[dict[str, Any]] = json.loads(Path(__file__).with_name("mcp_tools.json").read_text(encoding="utf-8"))["tools"]
SALT = secrets.token_bytes(16)
INTERNAL = "_internal"      # the typed Production action. Holds real IDs, so it is removed before any reply
TOLERANCE = 1e-6            # the bridge's own readback tolerance
MAX_LISTED = 64
MAX_RECENT_JOBS = 5
MAX_PREVIEWS = 50
PREVIEW_SECONDS = 600
PREVIEWS: "OrderedDict[str, dict[str, Any]]" = OrderedDict()    # what request_apply may refer to
ROLES = frozenset(composition.ROLES)
EMPTY_VERDICT = {"live_now_checked": False, "matches_live_now": None}


class ToolError(Exception):
    """A refusal that is safe to show the client: fixed text only."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _refused(*_args: Any, **_kwargs: Any) -> Any:
    raise RuntimeError("The MCP server cannot change Live or approve a change")


def seal() -> None:
    """Turn off every queue, file and cloud write in this process. Called once, by the server only."""
    queue.enqueue = queue.write_event = _refused
    queue.ensure_queue = lambda: None
    production._write = production._append_operation = _refused
    composition_service.write = samples.write = _refused
    planner.openai_plan = planner.plan = _refused
    mcp_requests.begin_hold = mcp_requests.approve = mcp_requests.reject = _refused


# --- helpers ------------------------------------------------------------------------------------------

def handle(prefix: str, *parts: Any) -> str:
    """An ID that means nothing outside this server process."""
    text = "|".join(str(p) for p in parts)
    return "%s_%s" % (prefix, hmac.new(SALT, text.encode(), hashlib.sha256).hexdigest()[:20])


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def _safe_error(exc: Exception) -> ToolError:
    """Service messages can quote names, so only the catalogue's fixed code and title leave this process."""
    found = errors.explain(str(exc))
    return ToolError(found["code"], found["title"])


def _live() -> tuple[dict[str, Any], dict[str, Any]]:
    for attempt in range(3):   # the bridge may be part-way through writing the state file
        try:
            return production._ready_state()
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            failure = exc
            if attempt < 2:
                time.sleep(0.05)
    raise _safe_error(failure)


def _live_or_none() -> tuple[dict[str, Any], dict[str, Any]] | None:
    try:
        return _live()
    except ToolError:
        return None


def _track_ids(live: dict[str, Any]) -> dict[str, str]:
    return {handle("t", track["id"]): track["id"] for track in live["tracks"]}


def _snapshot_id(live: dict[str, Any]) -> str:
    return handle("s", live["session_id"], live["revision"])


def _working_copy(live: dict[str, Any]) -> dict[str, Any]:
    verdict = working_copy.check(live.get("set_path"))
    return {"named_as_working_copy": verdict["allowed"], "reason": verdict["reason"]}


def _parameters(track: dict[str, Any], device_index: int) -> list[dict[str, Any]]:
    devices = track.get("devices") or []
    if not 0 <= device_index < len(devices):
        return []
    return [p for p in devices[device_index].get("parameters") or [] if isinstance(p, dict) and "index" in p]


def _parameter(track: dict[str, Any], device_index: int, parameter_index: int) -> dict[str, Any] | None:
    return next((p for p in _parameters(track, device_index) if p["index"] == parameter_index), None)


def _control_name(track: dict[str, Any], device_index: int, param: dict[str, Any], key: str) -> dict[str, str]:
    """The control's name under ``key``, or nothing. The only place a name read from Live may leave."""
    name = param.get("name")
    return {key: name} if isinstance(name, str) and name.strip() and _names_shown(track, device_index) else {}


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    a, b = _number(a), _number(b)
    return a is not None and b is not None and abs(a - b) <= TOLERANCE


# --- tools --------------------------------------------------------------------------------------------

def _can_undo(state: dict[str, Any]) -> bool:
    """Whether the running bridge can give a batch its own Undo step."""
    return mcp_requests.UNDO_CAPABILITY in (state.get("capabilities") or [])


def _recent_jobs() -> list[dict[str, str]]:
    found = []
    for kind, folder in _job_folders():
        found += [(path.stat().st_mtime, kind, path.stem) for path in folder.glob("*.json")] if folder.exists() else []
    return [{"job_id": job_id, "kind": kind} for _when, kind, job_id in sorted(found, reverse=True)[:MAX_RECENT_JOBS]]


def live_status() -> dict[str, Any]:
    paths = composition_service.revisions()
    result: dict[str, Any] = {
        "live": "connected", "writes_enabled": False, "recent_jobs": _recent_jobs(),
        "latest_composition_revision": int(paths[-1].stem) if paths else None,
    }
    try:
        state, live = _live()
    except ToolError as exc:
        # Old values are not status. Report the problem and nothing that looks current.
        return {**result, "live": "unavailable", "snapshot_id": None, "problem": {"code": exc.code, "message": str(exc)}}
    tracks = []
    for position, track in enumerate(live["tracks"], 1):
        devices = [{"device_index": index, "names_shown": _names_shown(track, index), "parameters": [
            {"parameter_index": p["index"], **_control_name(track, index, p, "name"), "value": _number(p.get("value")), "min": _number(p.get("min")),
             "max": _number(p.get("max")), "stepped": bool(p.get("is_quantized"))} for p in _parameters(track, index)]}
            for index in range(len(track.get("devices") or []))]
        tracks.append({
            "track_id": handle("t", track["id"]), "position": position,
            "type": track.get("type") if track.get("type") in ("midi", "audio") else "other",
            "is_group": bool(track.get("is_group")), "role_guess": planner.classify_track_role(str(track.get("name", ""))),
            "pan": _number((track.get("mixer") or {}).get("pan")),
            "session_clips": len(track.get("session_clips") or []),
            "arrangement_clips": len(track.get("arrangement_clips") or []), "devices": devices})
    return {**result, "snapshot_id": _snapshot_id(live), "heartbeat_age_seconds": round(max(0.0, time.time() - state["updated_at"]), 1),
            "tempo": _number(state.get("tempo")), "metre": [int(n) for n in state.get("metre") or []],
            "arrangement_end_beat": _number(state.get("arrangement_end")), "scene_count": int(state.get("scene_count") or 0), "writes_enabled": _can_undo(state),
            "capabilities": sorted(c for c in state.get("capabilities") or [] if re.fullmatch(r"[a-z0-9_]{1,40}", str(c))),
            "working_copy": _working_copy(live), "tracks": tracks,
            "note": "Mute and visible Live state cannot be read. role_guess comes from the track name and may be wrong."}


def theory_card(root: str, mode: str, vibe: str = "") -> dict[str, Any]:
    try:
        return json.loads(json.dumps(music_theory.producer_theory_card(root, mode, vibe=vibe)))
    except (ValueError, KeyError):
        raise ToolError("unknown_key", "Vibelton has no theory card for that key") from None


def _plan_step(action: dict[str, Any]) -> dict[str, Any]:
    kind = action.get("type")
    known = isinstance(kind, str) and kind in CHAT_ACTION_TYPES
    step: dict[str, Any] = {"type": kind if known else "unsupported", "supported_by_app": known}
    if not known:
        return step
    name = action.get("track_name") or action.get("name")
    if name and kind not in ("create_scene", "set_scene_name"):
        step["role_guess"] = planner.classify_track_role(str(name))
    for key in ("bpm", "beat", "db", "pan", "value", "send_index", "scene_index", "length_beats"):
        if _number(action.get(key)) is not None:
            step[key] = action[key]
    for key, label in (("notes", "note_count"), ("sections", "section_count"), ("tracks", "track_count")):
        if isinstance(action.get(key), (list, dict)):
            step[label] = len(action[key])
    return step


def plan_local(brief: str) -> dict[str, Any]:
    if not brief.strip():
        raise ToolError("empty_brief", "Describe what you want to make")
    # The planner's own local path. plan() can call a paid API, so it is never used here.
    planned = planner.local_plan(brief, vst_map={})
    actions = planner.enrich_actions(brief, planned.get("actions", []), vst_map={})
    steps = [_plan_step(action) for action in actions]
    return {"route": "local", "cloud_call": False, "sent_to_live": False, "can_apply": False, "blocked_by": ["proposal_only"],
            "step_count": len(steps), "all_steps_supported": all(s["supported_by_app"] for s in steps), "steps": steps,
            "theory": json.loads(json.dumps(planned["theory"])) if planned.get("theory") else None,
            "note": "A proposal from fixed local rules, not a check of the open Set. To use it, the person sends the same "
                    "brief in the Vibelton app and reviews it there."}


def composition_compile(revision: int, section_id: str | None = None) -> dict[str, Any]:
    try:
        saved = composition_service.get_revision(revision)
    except ValueError:
        raise ToolError("revision_not_found", "That composition revision does not exist") from None
    document = saved["composition"]
    if section_id is not None and section_id not in [s["id"] for s in document["sections"]]:
        raise ToolError("section_not_found", "That section does not exist in this revision")
    compiled = composition.compile_score(document, section_id)
    source = {s["id"]: s for s in document["sections"]}
    sections = []
    for number, item in enumerate(compiled["sections"], 1):
        section = source[item["id"]]
        sections.append({
            "section_id": item["id"] if re.fullmatch(r"[A-Za-z0-9_-]{1,128}", item["id"]) else None, "position": number,
            "metre": item["metre"], "grouping": item["grouping"], "bars": item["bars"], "start_beat": item["start_beat"],
            "length_beats": item["length_beats"], "seconds": item["seconds"],
            "active_parts": [r for r in item["active_parts"] if r in ROLES], "locked": bool(section.get("locked")),
            "locked_parts": sorted(r for r, part in (section.get("parts") or {}).items() if r in ROLES and part.get("locked"))})
    return {"revision": saved["revision"], "bpm": document["bpm"], "sections": sections, "sent_to_live": False,
            **{k: compiled[k] for k in ("total_beats", "seconds", "target_seconds", "difference_seconds")}}


def _preview_copies(plan_id: str, live: dict[str, Any]) -> dict[str, Any]:
    try:
        plan = production.get_plan(plan_id)
    except ValueError:
        raise ToolError("plan_not_found", "That arrangement plan does not exist") from None
    if [a["type"] for a in plan["actions"]] != ["apply_arrangement_copies"]:
        raise ToolError("not_an_arrangement_plan", "That plan is not an arrangement-copy plan")
    if plan.get("status") != "Draft":
        raise ToolError("plan_already_submitted", "That plan was already submitted")
    if plan["session_id"] != live["session_id"] or plan["source_revision"] != live["revision"]:
        raise ToolError("stale_plan", "Live changed since that plan was made")
    copies = plan["actions"][0]["copies"]
    handles = {real: shown for shown, real in _track_ids(live).items()}
    return {"copies": len(copies), "end_beat": plan["actions"][0]["expected_end_beat"],
            "tracks": sorted({handles[c["source_track_id"]] for c in copies if c["source_track_id"] in handles})}


def _preview_action(action: dict[str, Any], state: dict[str, Any], live: dict[str, Any]) -> dict[str, Any]:
    kind = action["type"]
    if kind == "set_tempo":
        return {"now": _number(state.get("tempo")), "requested": action["bpm"], "warnings": ["no_recorded_rollback_for_tempo"], "blocked_because": "change_type_not_enabled"}
    if kind == "apply_arrangement_copies":
        return {**_preview_copies(action["plan_id"], live), "blocked_because": "change_type_not_enabled"}
    real = _track_ids(live).get(action["track_id"])
    if real is None:
        raise ToolError("unknown_track", "That track ID is not in the current snapshot")
    track = next(t for t in live["tracks"] if t["id"] == real)
    if kind == "set_track_mixer":
        now, wanted, named = _number((track.get("mixer") or {}).get("pan")), action["pan"], {}
        if now is None:
            raise ToolError("value_not_readable", "Live does not report that value, so it could not be restored")
        internal = {"type": kind, "target_track_id": real, "values": {"pan": wanted}}
    else:
        param = _parameter(track, action["device_index"], action["parameter_index"])
        if param is None:
            raise ToolError("unknown_parameter", "That device or parameter is not in the current snapshot")
        now, wanted, low, high = _number(param.get("value")), action["value"], _number(param.get("min")), _number(param.get("max"))
        if now is None or low is None or high is None:
            raise ToolError("value_not_readable", "Live does not report that value, so it could not be restored")
        if not low <= wanted <= high:
            raise ToolError("out_of_range", "That value is outside the parameter's range")
        if param.get("is_quantized") and not float(wanted).is_integer():
            raise ToolError("stepped_parameter", "That parameter moves in whole steps, so Live would not hold this value")
        named = _control_name(track, action["device_index"], param, "parameter_name")
        internal = {"type": kind, "target_track_id": real, "device_index": action["device_index"],
                    "parameter_index": action["parameter_index"], "value": wanted}
    try:
        internal = production._validate_action(internal, production._tracks_by_id(live))
    except (ValueError, KeyError, TypeError) as exc:
        raise _safe_error(exc) from None
    # Live stores 32-bit values. The bridge rejects a write whose readback is further than TOLERANCE away.
    held = struct.unpack("f", struct.pack("f", wanted))[0]
    change = {**named, "now": now, "requested": wanted, "warnings": [], INTERNAL: internal}
    if abs(held - wanted) > TOLERANCE:
        change.update(warnings=["live_may_round_this_value_and_reject_it"], nearest_value=held, blocked_because="value_live_cannot_hold")
    if kind == "set_device_parameter" and not named:
        change["blocked_because"] = "control_not_named"
    return change


def _target(action: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(action.get(k) for k in ("type", "track_id", "device_index", "parameter_index", "plan_id"))


def preview_batch(snapshot_id: str, actions: list[dict[str, Any]]) -> dict[str, Any]:
    state, live = _live()
    if not hmac.compare_digest(snapshot_id, _snapshot_id(live)):
        raise ToolError("stale_snapshot", "Live changed, or this snapshot is from another session. Call live_status again")
    changes, seen = [], set()
    for position, action in enumerate(actions, 1):
        change: dict[str, Any] = {"position": position, "type": action["type"], "valid": True,
                                  **{k: action[k] for k in ("track_id", "device_index", "parameter_index", "plan_id") if k in action}}
        try:
            if _target(action) in seen:
                raise ToolError("duplicate_target", "This batch changes the same target twice")
            seen.add(_target(action))
            change.update(_preview_action(action, state, live))
        except ToolError as exc:
            change.update(valid=False, problem={"code": exc.code, "message": str(exc)})
        changes.append(change)
    internal = [change.pop(INTERNAL, None) for change in changes]
    gate, valid = _working_copy(live), all(c["valid"] for c in changes)
    blocked = [] if valid else ["invalid_changes"]
    blocked += sorted({c["blocked_because"] for c in changes if "blocked_because" in c})
    if not blocked and all(_same(c["now"], c["requested"]) for c in changes):
        blocked.append("nothing_to_change")
    blocked += [] if gate["named_as_working_copy"] else ["not_a_working_copy"]
    blocked += [] if _can_undo(state) else ["single_undo_unavailable"]
    preview_id = handle("p", snapshot_id, json.dumps(actions, sort_keys=True))
    PREVIEWS.pop(preview_id, None)
    PREVIEWS[preview_id] = {"at": mcp_requests._now(), "blocked": blocked, "actions": internal, "session_id": live["session_id"],
                            "revision": live["revision"], "set_path": live.get("set_path")}
    while len(PREVIEWS) > MAX_PREVIEWS:
        PREVIEWS.popitem(last=False)
    return {"preview_id": preview_id, "snapshot_id": snapshot_id, "all_changes_valid": valid, "changes": changes, "working_copy": gate,
            "can_apply": not blocked, "blocked_by": blocked, "needs_approval_in_vibelton": True, "sent_to_live": False}


def request_apply(preview_id: str, idempotency_key: str) -> dict[str, Any]:
    """File the previewed batch for a person to approve in Vibelton. Queues nothing."""
    # A repeat reports the first request, whatever has happened to the preview or Live since.
    known = mcp_requests.find(idempotency_key)
    if known is None or known.get("preview_id") != preview_id:
        preview = PREVIEWS.get(preview_id)
        if preview is None or mcp_requests._now() - preview["at"] > PREVIEW_SECONDS:
            raise ToolError("preview_not_found", "That preview does not exist or has expired. Call preview_batch again")
        if preview["blocked"]:
            raise ToolError("preview_blocked", "That preview cannot be applied. Its blocked_by list says why")
        _state, live = _live()
        if (preview["session_id"], preview["revision"]) != (live["session_id"], live["revision"]):
            raise ToolError("stale_snapshot", "Live changed since that preview. Call live_status and preview_batch again")
        try:
            known = mcp_requests.submit(idempotency_key, preview_id, preview["session_id"], preview["revision"], preview["set_path"],
                                        preview["actions"])
        except mcp_requests.Conflict:
            raise ToolError("idempotency_conflict", "That idempotency key was used for a different preview. Use a new key") from None
        except mcp_requests.TooManyWaiting:
            raise ToolError("too_many_waiting", "Several requests already wait for approval in Vibelton. Wait for those first") from None
    return job_status(known["id"])


def _job_folders() -> list[tuple[str, Path]]:
    return [("production", production.ROOT / "jobs"), ("composition", composition_service.ROOT / "jobs"), ("samples", samples.ROOT)]


def _find_job(job_id: str) -> tuple[str, dict[str, Any]]:
    kind = next((k for k, folder in _job_folders() if (folder / (job_id + ".json")).is_file()), None)
    if kind is None:
        raise ToolError("job_not_found", "No Vibelton job has that ID")
    try:
        if kind == "production":
            return kind, production.job_status(job_id, persist=False)
        return kind, (composition_service if kind == "composition" else samples).job_status(job_id)
    except (ValueError, KeyError, TypeError) as exc:
        raise _safe_error(exc) from None


def _field(track: dict[str, Any], key: str, wanted: Any) -> Any:
    mixer = track.get("mixer") or {}
    if key == "sends":   # a job may set only the first few sends
        return (mixer.get("sends") or [])[:len(wanted)]
    if key.startswith("send_"):
        sends, index = mixer.get("sends") or [], int(key[5:])
        return sends[index] if index < len(sends) else None
    return mixer.get(key)


def _value_changes(plan: dict[str, Any], execution: dict[str, Any], live: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Requested, recorded and current value for each mixer or parameter write in the plan."""
    tracks = {t["id"]: t for t in live["tracks"]} if live else {}
    recorded = {when: execution.get(when) if isinstance(execution.get(when), list) else [] for when in ("before", "after")}
    changes = []
    for index, action in enumerate(plan["actions"]):
        track = tracks.get(action["target_track_id"])
        base = {"track_id": handle("t", action["target_track_id"])}
        entry = {when: rows[index] if index < len(rows) and isinstance(rows[index], dict) else {} for when, rows in recorded.items()}
        if action["type"] == "set_device_parameter":
            place = {"device_index": action["device_index"], "parameter_index": action["parameter_index"]}
            param = _parameter(track, **place) if track else None
            rows = [({**base, **place}, action["value"], entry["before"].get("value"), entry["after"].get("value"),
                     param.get("value") if param else None)]
        else:
            rows = [({**base, "field": key}, wanted, (entry["before"].get("values") or {}).get(key),
                     (entry["after"].get("values") or {}).get(key), _field(track, key, wanted) if track else None)
                    for key, wanted in action["values"].items()]
        changes += [{**where, "requested": wanted, "before": before, "read_back": after, "live_now": now,
                     "matches_live_now": _same(wanted, now) if track else None} for where, wanted, before, after, now in rows]
    return changes


def _present(copies: list[dict[str, Any]], live: dict[str, Any]) -> int:
    """How many recorded clip copies sit exactly where they were placed, unedited."""
    tracks = {t["id"]: t.get("arrangement_clips") or [] for t in live["tracks"]}
    return sum(any(_same(c.get("start_beat"), copy["destination_beat"]) and c.get("fingerprint") == copy["source_fingerprint"]
                   for c in tracks.get(copy.get("source_track_id") or copy.get("track_id"), [])) for copy in copies)


def _cues_present(cues: list[dict[str, Any]], live: dict[str, Any]) -> int:
    seen = live.get("locators") or []
    return sum(any(_same(s.get("time"), cue["time"]) and s.get("name") == cue["name"] for s in seen) for cue in cues)


def _production_evidence(job: dict[str, Any], live: dict[str, Any] | None) -> dict[str, Any]:
    plan = production.get_plan(job["plan_id"])
    execution = job.get("execution") or {}
    kinds = {a["type"] for a in plan["actions"]}
    if kinds <= {"set_track_mixer", "set_device_parameter"}:
        changes = _value_changes(plan, execution, live)
        verdicts = [c["matches_live_now"] for c in changes]
        return {"changes": changes, "live_now_checked": live is not None,
                "matches_live_now": None if None in verdicts or not verdicts else all(verdicts)}
    if len(plan["actions"]) != 1:
        return dict(EMPTY_VERDICT)
    action = plan["actions"][0]
    copies, cues = action.get("copies") or [], action.get("locators") or []
    if kinds <= {"apply_arrangement_copies", "apply_session_to_arrangement_copies"}:
        placed = execution.get("created_copies") or []
        clips_now, cues_now = (_present(placed, live), _cues_present(cues, live)) if live else (None, None)
        deferred = len(action.get("locator_definitions") or []) if action.get("locators_deferred") else 0
        return {"clips": {"requested": len(copies), "read_back": len(placed), "unchanged_in_live_now": clips_now},
                "markers": {"requested": len(cues), "in_live_now": cues_now, "deferred": deferred}, "live_now_checked": live is not None,
                "matches_live_now": (clips_now, cues_now) == (len(copies), len(cues)) if live and (copies or cues) else None}
    if kinds <= {"rollback_arrangement_copies", "rollback_session_to_arrangement_copies"}:
        clips_left, cues_left = (_present(copies, live), _cues_present(cues, live)) if live else (None, None)
        return {"clips": {"requested_removals": len(copies), "read_back_removals": int(execution.get("deleted_copies") or 0),
                          "still_in_live_now": clips_left},
                "markers": {"requested_removals": len(cues), "still_in_live_now": cues_left}, "live_now_checked": live is not None,
                "matches_live_now": clips_left + cues_left == 0 if live and (copies or cues) else None}
    return dict(EMPTY_VERDICT)


def _composition_evidence(job: dict[str, Any], live: dict[str, Any] | None) -> dict[str, Any]:
    execution = job.get("execution") or {}
    planned = len(job["compiled"]["sections"])
    placed = [c for c in execution.get("clips") or [] if isinstance(c, dict)]
    result: dict[str, Any] = {"metre_markers": "confirmed_by_a_person" if job.get("markers_verified") else "not_confirmed",
                              "bridge_checked_notes": bool(execution.get("readback_verified"))}
    if live is None:
        return {**result, "clips": {"sections": planned, "read_back": len(placed), "in_live_now": None}, **EMPTY_VERDICT}
    seen = [(c.get("name"), c.get("start_beat"), c.get("end_beat")) for t in live["tracks"] for c in t.get("arrangement_clips") or []]
    now = sum(any(name == c.get("name") and _same(start, c.get("start_beat")) and _same(end, c.get("end_beat")) for name, start, end in seen)
              for c in placed)
    # Position and length only. A later edit to the notes would not show here, so this never counts as verified.
    return {**result, "clips": {"sections": planned, "read_back": len(placed), "in_live_now": now}, "live_now_checked": True,
            "matches_live_now": False if now < len(placed) or not placed else None}


BRIDGE_STATUS = {"Queued": "queued", "Applied": "applied", "Verified": "applied", "Partial failure": "partial", "Failed": "failed",
                 "Interrupted": "interrupted"}


def _undo(execution: dict[str, Any], unchanged: bool | None) -> str | None:
    """What one Undo in Live would do now for a finished pan or device-control job."""
    if "undo_grouped" not in execution or execution.get("status") not in ("Applied", "Partial failure"):
        return None
    if execution.get("no_change"):
        return "nothing_changed"
    if execution["undo_grouped"] is not True:
        return "not_grouped"
    return {True: "one_undo", False: "live_changed_since", None: "not_checked"}[unchanged]


def job_status(job_id: str) -> dict[str, Any]:
    try:
        request = mcp_requests._load(job_id)
    except ValueError:
        return _job_status(job_id)
    standing = mcp_requests.standing(request)
    if standing["state"] == "approved":
        return {"request_id": request["id"], **_job_status(standing["job_id"])}
    waiting = standing["state"] == "waiting_for_approval"
    out = {"request_id": request["id"], "kind": "request", "result": "unknown" if standing["state"] == "uncertain" else standing["state"],
           "change_count": len(request["actions"]), "sent_to_live": None if standing["state"] == "uncertain" else False}
    if waiting:
        out.update(expires_in_seconds=max(0, round(request["expires_at"] - mcp_requests._now())),
                   next_step="The person must open Vibelton and hold the approve button. Nothing has changed in Live.")
    return out


def _job_status(job_id: str) -> dict[str, Any]:
    kind, job = _find_job(job_id)
    current = _live_or_none()
    live = current[1] if current else None
    # Track identities last only for one Live session, so an older job cannot be compared with what is open now.
    same_session = live is not None and job.get("session_id") == live["session_id"]
    execution = job.get("execution") or {}
    # The bridge exports its state about once a second, so the latest reading can be older than the job.
    finished, reading = _number(execution.get("finished_at")), current[0]["updated_at"] if current else None
    read_since = finished is not None and reading is not None and reading > finished
    comparable = live if same_session and read_since else None
    try:
        evidence = {"production": _production_evidence, "composition": _composition_evidence}[kind](job, comparable) \
            if kind in ("production", "composition") else dict(EMPTY_VERDICT)
    except (ValueError, KeyError, TypeError, IndexError):
        evidence = {**EMPTY_VERDICT, "problem": "job_record_unreadable"}
    status, matches = BRIDGE_STATUS.get(job.get("status"), "unknown"), evidence["matches_live_now"]
    result = {"applied": {True: "verified", False: "differs_from_live_now", None: "applied_but_not_verified_now"}[matches]}.get(status, status)
    unchanged = live["revision"] == execution["post_revision"] if comparable and execution.get("post_revision") else None
    out = {"job_id": job_id, "kind": kind, "is_rollback": bool(job.get("rollback_of")), "result": result, "bridge_status": status,
           "bridge_has_answered": bool(execution), "undo": _undo(execution, unchanged), "unresolved_write": any(execution.get(k) for k in ("attempt", "restore_errors", "unverified_fields")),
           "set_unchanged_since_job": unchanged,
           "reading_age_seconds": round(max(0.0, time.time() - reading), 1) if reading is not None else None, **evidence}
    if kind == "production" and "undo_grouped" in execution:
        out.update(changes_completed=execution.get("completed_actions"), changes_requested=len(production.get_plan(job["plan_id"])["actions"]))
    if live is None:
        out["not_checked_because"] = "live_unavailable"
    elif not same_session:
        out["not_checked_because"] = "different_live_session"
    elif execution and not read_since:
        out["not_checked_because"] = "no_reading_since_job"
    failure = job.get("error") or execution.get("error")
    if failure:
        found = errors.explain(failure)
        out["error"] = {"code": found["code"], "message": found["title"]}
    return out


def preview_rollback(job_id: str) -> dict[str, Any]:
    kind, job = _find_job(job_id)
    base = {"job_id": job_id, "kind": kind, "can_roll_back": False, "sent_to_live": False}
    if kind != "production":
        return {**base, "available": False, "blocked_by": ["no_recorded_rollback_for_this_kind"]}
    _state, live = _live()
    try:
        dry = production.rollback({"job_id": job_id, "working_copy_confirmed": False, "dry_run": True})
    except (ValueError, KeyError, TypeError) as exc:
        refused = _safe_error(exc)
        return {**base, "available": False, "blocked_by": [refused.code], "problem": {"code": refused.code, "message": str(refused)}}
    gate, markers = _working_copy(live), len(dry.get("locators_to_remove", []))
    result = {**base, "available": bool(dry["removable_count"] or markers), "markers_to_remove": markers, "total": dry["total"], "would_change": dry["removable_count"],
              "skipped": [{"reason": reason, "count": count} for reason, count in sorted(Counter(s["reason"] for s in dry["skipped"]).items())],
              "working_copy": gate, "blocked_by": ["rollback_not_enabled", *([] if gate["named_as_working_copy"] else ["not_a_working_copy"])]}
    if dry["would_remove"]:
        result["would_remove"] = [{"track_id": handle("t", r["track_id"]), "start_beat": r["destination_beat"], "end_beat": r.get("end_beat")}
                                  for r in dry["would_remove"][:MAX_LISTED]]
        result["list_truncated"] = len(dry["would_remove"]) > MAX_LISTED
        return result
    # Undoing these jobs deletes whole tracks or scenes, so say so instead of giving a bare count.
    for key, noun in (("created_tracks", "tracks"), ("created_track_ids", "tracks"), ("created_scenes", "scenes")):
        if (job.get("execution") or {}).get(key):
            return {**result, "would_delete": {"kind": noun, "count": len(job["execution"][key])}}
    evidence = _production_evidence(job, live)
    if "changes" not in evidence:
        result["not_itemised"] = dry["removable_count"] > 0
    else:
        # Only writes the bridge recorded can be reversed. An unrecorded one is left out, as the real rollback does.
        result["would_restore"] = [{**{k: c[k] for k in ("track_id", "device_index", "parameter_index", "field") if k in c},
                                    "live_now": c["live_now"], "restore_to": c["before"]} for c in evidence["changes"] if c["before"] is not None]
    return result


HANDLERS = {f.__name__: f for f in (live_status, theory_card, plan_local, composition_compile, preview_batch, request_apply, job_status, preview_rollback)}
