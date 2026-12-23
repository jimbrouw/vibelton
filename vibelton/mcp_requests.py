"""Changes an MCP client asks for, held until a person approves them in Vibelton.

Two processes share one folder. The MCP server may only add a request file. The app shows the request, and a
person holds a button to approve it. Only then does the app send it through the Production service, which
checks the working copy, captures the original values and queues the job. A file dropped into the folder by
anything else gets no further than the same card, because the app checks every request again from scratch.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import secrets
import time
import uuid
from pathlib import Path
from typing import Any

from . import errors, production, queue, working_copy

REQUEST_SECONDS = 300        # how long a request waits for a person
RECENT_SECONDS = 600         # how long a decided request stays on show
MAX_WAITING = 5
MAX_ACTIONS = 16
HOLD_SECONDS = 1.5
HOLD_GRACE = 5.0
UNDO_CAPABILITY = "parameter_undo_v1"
SCHEMA = "vibelton.mcp-request/v1"
KEYS = uuid.UUID("5b0f3c0e-6a51-4b0e-9d0c-0a5f3f0b7a11")
UNCERTAIN = "Vibelton could not confirm that the job was queued. Check Live before asking again. It will not be resent."

# Class names of Ableton's own devices, whose control names are the same for everyone. Racks, plug-ins and
# Max devices are left out because the user or a third party named their controls. So is anything unknown.
# Source: the presets and control-surface scripts shipped with Live 12.3.2.
ABLETON_DEVICES = frozenset("""
    Amp AutoFilter AutoFilter2 AutoPan AutoPan2 AutoShift BeatRepeat Cabinet ChannelEq Chorus Chorus2 Collision
    Compressor2 Corpus Delay Drift DrumBuss DrumCell Echo Eq8 Erosion FilterDelay FilterEQ3 Flanger FrequencyShifter
    Gate GlueCompressor GrainDelay Hybrid InstrumentImpulse InstrumentMeld InstrumentVector Limiter Looper LoungeLizard
    MidiArpeggiator MidiChord MidiNoteLength MidiPitcher MidiRandom MidiScale MidiVelocity MultiSampler
    MultibandDynamics Operator OriginalSimpler Overdrive Pedal Phaser PhaserNew Redux Redux2 Resonator Reverb Roar
    Saturator Shifter Spectral SpectrumAnalyzer StereoGain StringStudio Transmute Tube UltraAnalog Vinyl Vocoder
""".split())

_now = time.time
_clock = time.monotonic
_HOLDS: dict[str, tuple[str, str, float]] = {}


def is_ableton_device(track: dict[str, Any], device_index: int) -> bool:
    class_name = track["devices"][device_index].get("class_name")
    return isinstance(class_name, str) and class_name in ABLETON_DEVICES


# --- files --------------------------------------------------------------------------------------------

def _path(folder: str, request_id: str) -> Path:
    try:
        return production.ROOT / "mcp-requests" / folder / (str(uuid.UUID(request_id)) + ".json")
    except (ValueError, TypeError, AttributeError):
        raise ValueError("That request does not exist") from None


def _write_temporary(path: Path, value: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(".%s.%s" % (path.stem, secrets.token_hex(4)))
    temporary.write_text(json.dumps(value, allow_nan=False, sort_keys=True), encoding="utf-8")
    return temporary


def _create(path: Path, value: dict[str, Any]) -> bool:
    """Write a complete new file. False if one is already there, in this process or any other."""
    temporary = _write_temporary(path, value)
    try:
        os.link(temporary, path)
        return True
    except FileExistsError:
        return False
    finally:
        temporary.unlink()


def _read(folder: str, request_id: str) -> dict[str, Any] | None:
    """The file's contents, {} when it is damaged, or None when there is none."""
    try:
        value = production._read(_path(folder, request_id))
    except (OSError, RecursionError, json.JSONDecodeError, UnicodeDecodeError):
        return {}
    return value if value is None or isinstance(value, dict) else {}


def _time(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e12 and math.isfinite(value)


def _load(request_id: str) -> dict[str, Any]:
    """A stored request with every field of the right type. Its changes are checked in ``describe``."""
    record = _read("requests", request_id) or {}
    if (record.get("schema_version") != SCHEMA or record.get("id") != str(uuid.UUID(request_id)) or not isinstance(record.get("actions"), list)
            or not all(isinstance(record.get(k), str) for k in ("preview_id", "session_id", "source_revision", "set_path"))
            or not all(_time(record.get(k)) for k in ("created_at", "expires_at"))):
        raise ValueError("That request does not exist")
    return record


def _decision(request_id: str) -> dict[str, Any] | None:
    """What was decided, or None. A damaged decision still counts as one: the request may have been sent."""
    found = _read("decisions", request_id)
    if found is None:
        return None
    if (found.get("state") not in ("uncertain", "approved", "rejected", "not_sent") or not _time(found.get("decided_at"))
            or (found["state"] == "approved" and not isinstance(found.get("job_id"), str))):
        return {"state": "uncertain", "decided_at": _now()}
    return found


def _all() -> list[dict[str, Any]]:
    found = []
    for path in (production.ROOT / "mcp-requests" / "requests").glob("*.json"):
        try:
            found.append(_load(path.stem))
        except (ValueError, OSError):
            continue
    return sorted(found, key=lambda r: r["created_at"])


# --- checks -------------------------------------------------------------------------------------------

def _pan(value: float) -> str:
    percent = round(value * 100)
    return "centre" if not percent else "%d%% %s" % (abs(percent), "left" if percent < 0 else "right")


def _change(show: Any, now: float, wanted: float) -> str:
    """Old and new value. Shown in full when rounding would make a real change look like none."""
    before, after = show(now), show(wanted)
    if before == after and now != wanted:
        before, after = ("%.9g" % value for value in (now, wanted))
    return "from %s to %s" % (before, after)


def _name(value: Any) -> str:
    text = " ".join(str(value or "").split())
    return "“%s”" % (text if len(text) <= 60 else text[:59] + "…")


def describe(actions: Any, live: dict[str, Any]) -> list[str]:
    """One plain line per change, from the typed change and what Live shows now. Raises if any is out of scope."""
    tracks = production._tracks_by_id(live)
    if not isinstance(actions, list) or not 1 <= len(actions) <= MAX_ACTIONS:
        raise ValueError("A request needs 1 to %d changes" % MAX_ACTIONS)
    lines, seen = [], set()
    for action in actions:
        kind = action.get("type") if isinstance(action, dict) else None
        if kind not in ("set_track_mixer", "set_device_parameter"):
            raise ValueError("Only track pan and device controls can be requested")
        if production._validate_action(action, tracks) != action:
            raise ValueError("A requested change is not in the expected form")
        track = tracks[action["target_track_id"]]
        where = "track %d %s" % (live["tracks"].index(track) + 1, _name(track.get("name")))
        if kind == "set_track_mixer":
            if set(action["values"]) != {"pan"}:
                raise ValueError("Pan is the only mixer value that can be requested")
            target = (track["id"],)
            lines.append("Pan %s %s" % (where, _change(_pan, track["mixer"]["pan"], action["values"]["pan"])))
        else:
            device, index = action["device_index"], action["parameter_index"]
            param = next((p for p in track["devices"][device].get("parameters") or [] if p.get("index") == index), None)
            if param is None or not is_ableton_device(track, device) or not str(param.get("name") or "").strip():
                raise ValueError("Only named controls on Ableton's own devices can be requested")
            target = (track["id"], device, index)
            lines.append("Set %s %s (range %g to %g) on device %d %s, %s" % (
                " ".join(str(param["name"]).split())[:60], _change("{:g}".format, param["value"], action["value"]), param["min"], param["max"], device + 1,
                _name(track["devices"][device].get("name")), where))
        if target in seen:
            raise ValueError("A request cannot change the same control twice")
        seen.add(target)
    return lines


def _review(record: dict[str, Any]) -> tuple[list[str], str]:
    """The lines a person sees and a digest of exactly that. Raises unless the request could be applied right now."""
    if _now() > record["expires_at"]:
        raise ValueError("This request has expired. Ask the assistant to send it again")
    state, live = production._ready_state()
    if (record.get("session_id"), record.get("source_revision"), record.get("set_path")) != (
            state["session_id"], live["revision"], live.get("set_path")):
        raise ValueError("Live project state changed since this was requested. Ask the assistant for a fresh preview")
    working_copy.require(live.get("set_path"))
    if UNDO_CAPABILITY not in state.get("capabilities", []):
        raise ValueError("The Vibelton script in Live cannot give this batch a single Undo")
    try:
        lines = describe(record.get("actions"), live)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError):
        raise ValueError("Vibelton cannot read this request") from None
    shown = [record["id"], record["session_id"], record["source_revision"], record["set_path"], record["actions"], lines]
    return lines, hashlib.sha256(json.dumps(shown, allow_nan=False, sort_keys=True).encode()).hexdigest()


# --- the assistant's side -----------------------------------------------------------------------------

class Conflict(ValueError):
    """The key was already used for a different preview."""


class TooManyWaiting(ValueError):
    pass


def find(key: str) -> dict[str, Any] | None:
    try:
        return _load(str(uuid.uuid5(KEYS, key)))
    except ValueError:
        return None


def submit(key: str, preview_id: str, session_id: str, revision: str, set_path: str, actions: list[dict[str, Any]]) -> dict[str, Any]:
    """Store a request once per key. This is the only thing the MCP process can write."""
    existing = find(key)
    if existing is None:
        if sum(standing(r)["state"] == "waiting_for_approval" for r in _all()) >= MAX_WAITING:
            raise TooManyWaiting("Too many requests are waiting")
        request_id, now = str(uuid.uuid5(KEYS, key)), _now()
        _create(_path("requests", request_id), {
            "schema_version": SCHEMA, "id": request_id, "preview_id": preview_id, "created_at": now, "expires_at": now + REQUEST_SECONDS,
            "session_id": session_id, "source_revision": revision, "set_path": set_path, "actions": actions})
        existing = find(key)
    if existing is None or existing["preview_id"] != preview_id:
        raise Conflict("That key was used for a different preview")
    return existing


def standing(record: dict[str, Any]) -> dict[str, Any]:
    """Where a request has got to. ``approved`` means a job exists, not that Live changed."""
    decision = _decision(record["id"])
    if decision:
        return decision
    if _now() > record["expires_at"]:
        return {"state": "expired"}
    live = (queue.current_state().get("production") or {})
    if live.get("revision") and (live.get("session_id"), live["revision"]) != (record["session_id"], record["source_revision"]):
        return {"state": "stale"}
    return {"state": "waiting_for_approval"}


# --- the person's side, in the app --------------------------------------------------------------------

def _outcome(decision: dict[str, Any]) -> str:
    if decision["state"] == "rejected":
        return "Rejected. Nothing was sent to Live."
    if decision["state"] == "not_sent":
        return "Nothing was sent to Live. %s" % (decision.get("reason") or "")
    if decision["state"] != "approved":
        return UNCERTAIN
    job = production.job_status(decision["job_id"])
    execution = job.get("execution") or {}
    if job["status"] == "Applied":
        if execution.get("no_change"):
            return "Live already had these values, so nothing changed. Undo would reverse something else."
        live = queue.current_state()
        revision = (live.get("production") or {}).get("revision")
        if float(live.get("updated_at") or 0) > float(execution.get("finished_at") or 0) and revision != execution.get("post_revision"):
            return "Applied and read back from Live. Live has changed since, so check before you use Undo."
        return "Applied and read back from Live. " + ("One Undo in Live reverses this batch, if you have done nothing else since."
                                                      if execution.get("undo_grouped") is True else "Undo in Live may reverse more than this batch.")
    if job["status"] == "Queued":
        return "Approved. Waiting for Live to confirm."
    if execution.get("undo_step_open") and execution.get("completed_actions") == len(production.get_plan(job["plan_id"])["actions"]):
        return "All the changes were made, but Undo in Live may reverse more than this batch. Save the working copy and restart Live."
    lead = {"Partial failure": "This was only partly applied. Check Live.", "Interrupted": "Live restarted first. Check Live."}.get(
        job["status"], "Live did not apply this.")
    return "%s %s" % (lead, errors.explain(job.get("error") or execution.get("error"))["title"] + ".")


def overview() -> dict[str, Any]:
    """Requests to show in the app: those waiting, and those decided a short while ago."""
    shown = []
    for record in _all():
        decision = _decision(record["id"])
        card: dict[str, Any] = {"id": record["id"], "set_name": working_copy.set_name(record.get("set_path")), "changes": [],
                                "digest": None, "can_approve": False, "reason": None, "message": None}
        if decision:
            if _now() - float(decision.get("decided_at") or 0) > RECENT_SECONDS:
                continue
            try:
                card.update(state=decision["state"], changes=decision.get("shown") or [], message=_outcome(decision))
            except (ValueError, KeyError, TypeError):
                card.update(state="unknown", message=UNCERTAIN)
        else:
            if _now() > record["expires_at"]:
                continue
            card.update(state="waiting_for_approval", expires_in_seconds=round(record["expires_at"] - _now()))
            try:
                card["changes"], card["digest"] = _review(record)
                card["can_approve"] = True
            except ValueError as exc:
                card["reason"] = str(exc)
        shown.append(card)
    return {"requests": shown, "hold_seconds": HOLD_SECONDS}


def _fields(payload: Any, *names: str) -> list[str]:
    if not isinstance(payload, dict) or set(payload) != set(names) or not all(isinstance(payload[n], str) for n in names):
        raise ValueError("This request must contain only %s" % ", ".join(names))
    return [payload[n] for n in names]


def _checked(request_id: str, digest: str) -> tuple[dict[str, Any], list[str]]:
    record = _load(request_id)
    if _decision(request_id):
        raise ValueError("This request was already decided")
    lines, current = _review(record)
    if not secrets.compare_digest(current.encode(), digest.encode()):
        raise ValueError("This request changed after it was shown. Review it again")
    return record, lines


def begin_hold(payload: dict[str, Any]) -> dict[str, Any]:
    """The button went down. Nothing is approved until it has been held long enough."""
    request_id, digest = _fields(payload, "request_id", "digest")
    with production.LOCK:
        _checked(request_id, digest)
        for old in [k for k, held in _HOLDS.items() if _clock() - held[2] > HOLD_SECONDS + HOLD_GRACE]:
            del _HOLDS[old]
        hold_id = secrets.token_urlsafe(16)
        _HOLDS[hold_id] = (request_id, digest, _clock())
    return {"hold_id": hold_id, "hold_seconds": HOLD_SECONDS}


def approve(payload: dict[str, Any]) -> dict[str, Any]:
    """Send one held request through Production, once."""
    request_id, digest, hold_id = _fields(payload, "request_id", "digest", "hold_id")
    with production.LOCK:
        held = _HOLDS.pop(hold_id, None)
        if held is None or held[:2] != (request_id, digest) or not HOLD_SECONDS <= _clock() - held[2] <= HOLD_SECONDS + HOLD_GRACE:
            raise ValueError("Hold the button until it fills to approve this request")
        record, lines = _checked(request_id, digest)
        path = _path("decisions", request_id)
        decision = {"state": "uncertain", "decided_at": _now(), "approved_by": "hold_in_vibelton", "digest": digest, "shown": lines}
        # Spend the request before sending: if anything stops part-way it must never be sent twice.
        if not _create(path, decision):
            raise ValueError("This request was already decided")

        def record_decision(**changes: Any) -> None:
            os.replace(_write_temporary(path, {**decision, **changes}), path)

        try:
            plan = production.create_plan({"intent": "Requested by an assistant through MCP", "snapshot_name": "Before assistant request",
                                           "actions": record["actions"]})
            if (plan["session_id"], plan["source_revision"], plan["actions"]) != (
                    record["session_id"], record["source_revision"], record["actions"]):
                raise ValueError("Live project state changed while this was being approved")
            job = production.execute({"plan_id": plan["id"], "working_copy_confirmed": True})
        except ValueError as exc:    # Production refuses with ValueError, before anything is queued
            record_decision(state="not_sent", reason=str(exc))
            raise
        except Exception as exc:
            raise ValueError(UNCERTAIN) from exc
        record_decision(state="approved", job_id=job["id"])
    return {"request_id": request_id, "state": "approved", "job_id": job["id"]}


def reject(payload: dict[str, Any]) -> dict[str, Any]:
    request_id, = _fields(payload, "request_id")
    with production.LOCK:
        _load(request_id)
        if not _create(_path("decisions", request_id), {"state": "rejected", "decided_at": _now()}):
            raise ValueError("This request was already decided")
    return {"request_id": request_id, "state": "rejected"}
