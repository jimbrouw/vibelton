#!/usr/bin/env python3
"""Real-Live probes for the Step 1 safety fixes and CE-06 to CE-09, run through the bridge queue only.

Writes to one named disposable Set and refuses anything else. Each stage logs its expected result before
sending, stops at the first mismatch and never resends. Plans, jobs and revisions go under --out, so the
real ~/.vibelton stores stay untouched. Never imports the server: no .env.local and no cloud planner.

    python3 scripts/live_step1_probe.py --set "<path to .als>" --session <id> --out output/step1/live STAGE
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vibelton import chat_review, composition, composition_service, mcp_tools, production, queue, samples, working_copy  # noqa: E402

ARGS = None
KNOWN = {"1-MIDI", "3-Audio", "4-Audio"}
COLLISION, DUP, DEVICE = "1-MIDI Copy", "Step1 Dup", "Step1 Synth"
KICK, BASS, OTHER = "Kick", "Bass", "Step1 Unrelated"


class Mismatch(Exception):
    pass


def label(name):
    """Long unexpected names (CE-05 clipboard text) are only ever shown as a hash."""
    return name if len(name) <= 40 else "sha256:" + hashlib.sha256(name.encode()).hexdigest()[:12]


def log(kind, **data):
    row = {"at": round(time.time(), 3), "stage": ARGS.stage, "kind": kind, **data}
    with (Path(ARGS.out) / "evidence.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, sort_keys=True) + "\n")
    print(kind.upper(), json.dumps(data, sort_keys=True)[:1500])


def expect(text, ok, **observed):
    log("pass" if ok else "MISMATCH", check=text, observed=observed)
    if not ok:
        raise Mismatch(text)


def live(after=0.0, timeout=60.0):
    """A fresh state from the one approved Set and session, or stop."""
    deadline = time.time() + timeout
    while True:
        state = queue.current_state()
        if state.get("connected") and time.time() - float(state.get("updated_at") or 0) < 5 and state["updated_at"] > after:
            break
        if time.time() > deadline:
            raise Mismatch("Live heartbeat is stale")
        time.sleep(0.2)
    if state.get("set_path") != ARGS.set or state.get("session_id") != ARGS.session:
        raise Mismatch("Live is not on the approved disposable Set and session")
    working_copy.require(state["set_path"])
    return state


def tracks(state):
    return state["production"]["tracks"]


def track(state, name):
    found = [t for t in tracks(state) if t["name"] == name]
    if len(found) != 1:
        raise Mismatch("Expected exactly one track %s" % name)
    return found[0]


def shape(state):
    """Everything the bridge exposes about the Set. Track mute is NOT exposed."""
    return production._observable_rollback_revision(state["production"])


def events_after(offset):
    with queue.EVENTS_FILE.open("rb") as handle:
        handle.seek(offset)
        return [json.loads(line) for line in handle.read().decode().splitlines() if line.strip()]


def settle(offset, command_id, timeout=120.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        rows = events_after(offset)
        done = [e for e in rows if e["type"] in ("command_complete", "error") and e["data"].get("command_id") == command_id]
        if done:
            return live(after=done[-1]["created_at"], timeout=60), rows, done
        time.sleep(0.2)
    raise Mismatch("No bridge verdict for command %s; not resending" % command_id)


def send(actions, expected):
    live()
    log("expected", actions=[a["type"] for a in actions], expected=expected)
    offset = queue.EVENTS_FILE.stat().st_size
    command = queue.enqueue(actions, source="step1-live-probe")
    state, rows, done = settle(offset, command["id"])
    log("verdict", command_id=command["id"], events=[[e["type"], e["message"][:200]] for e in rows if e["type"] != "debug"])
    return state, [e["type"] for e in done], done[-1]["message"]


def refused(actions, expected, contains):
    before = live()
    state, kinds, message = send(actions, expected)
    expect("command-specific error and no command_complete", kinds == ["error"], kinds=kinds, message=message)
    expect("error names the cause", contains in message, message=message)
    expect("no exported Set state changed", shape(before) == shape(state),
           tracks=[label(t["name"]) for t in tracks(state)], tempo=state["tempo"])
    return state


def steady(state, seconds=3.0, timeout=30.0):
    """Live fills in some fields (a new track's routing label) a moment later; plan only once that stops."""
    since, deadline = time.time(), time.time() + timeout
    while time.time() - since < seconds:
        if time.time() > deadline:
            raise Mismatch("Set state never settled")
        time.sleep(0.3)
        fresh = live()
        if fresh["production"]["revision"] != state["production"]["revision"]:
            since = time.time()
        state = fresh
    return state


def accepted(actions, expected):
    state, kinds, message = send(actions, expected)
    expect("command completed", kinds == ["command_complete"], kinds=kinds, message=message)
    return steady(state)


def run_job(submit, expected, status="Applied"):
    live()
    log("expected", expected=expected)
    offset = queue.EVENTS_FILE.stat().st_size
    job = submit()
    state, _rows, done = settle(offset, job["command_id"])
    service = production if "plan_id" in job else composition_service
    job = service.job_status(job["id"])
    execution = job.get("execution", {})
    log("job", id=job["id"], status=job["status"], events=[e["type"] for e in done],
        completed=execution.get("completed_actions", execution.get("completed_clips")), error=execution.get("error"),
        before=execution.get("before"), after=execution.get("after"))
    expect("execution file reports %s" % status, job["status"] == status, status=job["status"], error=execution.get("error"))
    return job, live(after=done[-1]["created_at"])


def execute(plan):
    return lambda: production.execute({"plan_id": plan["id"], "working_copy_confirmed": True})


def roll_back(job, removable, baseline):
    before = live()
    dry = production.rollback({"job_id": job["id"], "working_copy_confirmed": True, "dry_run": True})
    expect("dry run previews %d item(s)" % removable, dry["removable_count"] == removable and not dry["skipped"], summary=dry["summary"])
    expect("dry run changed nothing", shape(live(after=time.time())) == shape(before))
    undone, state = run_job(lambda: production.rollback({"job_id": job["id"], "working_copy_confirmed": True}),
                            "rollback restores the exact exported state from before the job")
    expect("exported state equals the pre-job state", shape(state) == baseline)
    return undone, state


def notes(state, name, scene):
    found = next(t for t in state["tracks"] if t["name"] == name)
    return found["session_clip_summaries"][str(scene)]["notes_preview"]


def clip(name, clip_name, pitches, length=16, scene=0, step=1.0):
    return {"type": "create_midi_clip", "track_name": name, "scene_index": scene, "length_beats": length, "clip_name": clip_name,
            "notes": [{"pitch": p, "start": i * step, "duration": 0.5, "velocity": 90} for i, p in enumerate(pitches)]}


# --- stages, in order ---------------------------------------------------------------------------------

def insertion():
    before = live()
    expect("baseline is the untouched four-track Set", len(tracks(before)) == 4 and before["tempo"] == 120.0
           and KNOWN <= {t["name"] for t in tracks(before)} and not any(t["session_clips"] or t["arrangement_clips"] or t["devices"] for t in tracks(before)),
           tracks=[label(t["name"]) for t in tracks(before)])
    refused([{"type": "set_tempo", "bpm": 133}, {"type": "add_device", "track_name": "1-MIDI", "device_name": "Reverb"}],
            "error for this command, no completion, tempo stays 120 and no device appears", "Unsupported action type: add_device")


def collision():
    before = live()
    state = accepted([{"type": "create_midi_track", "name": COLLISION}, clip("1-MIDI", "Source", [60, 63, 67])],
                     "one track named exactly 1-MIDI Copy is appended and 1-MIDI gains one clip")
    names = [t["name"] for t in tracks(state)]
    expect("label read back exactly, others unchanged", names == [t["name"] for t in tracks(before)] + [COLLISION], tracks=[label(n) for n in names])
    refused([{"type": "mute_track", "track_name": "1-MIDI"}, {"type": "duplicate_track", "track_name": "1-MIDI"}],
            "error, no completion, no new track, clip kept. Mute needs a look at Live: 1-MIDI must be ON", "already exists")


def duplicate():
    accepted([{"type": "create_midi_track", "name": DUP}, clip(DUP, "Dup source", [48, 51, 55])], "a separate source track with one clip")
    before = live()
    state = accepted([{"type": "duplicate_track", "track_name": DUP}, clip(DUP + " Copy", "Mutated", [72, 75], scene=0),
                      {"type": "mute_track", "track_name": DUP}],
                     "adjacent verified copy, only its inherited clip replaced, source clip kept. Look at Live: Step1 Dup must be OFF, its copy ON")
    names, old = [t["name"] for t in tracks(state)], [t["name"] for t in tracks(before)]
    at = old.index(DUP) + 1
    expect("copy sits directly after its source", names == old[:at] + [DUP + " Copy"] + old[at:], tracks=[label(n) for n in names])
    expect("source clip unchanged", track(state, DUP)["session_clips"] == track(before, DUP)["session_clips"])
    expect("copy holds the new notes", [n["pitch"] for n in notes(state, DUP + " Copy", 0)] == [72, 75], notes=notes(state, DUP + " Copy", 0))


def occupied():
    refused([clip("1-MIDI", "Overwrite", [40, 41])], "error, original clip fingerprint unchanged", "slot is occupied")


def device():
    accepted([{"type": "create_midi_track", "name": DEVICE}], "a track for one stock synth")
    before = live()
    state = accepted([{"type": "load_stock_instruments", "tracks": {DEVICE: ["Operator"]}}], "Operator loads on that track only")
    deadline = time.time() + 30
    while not track(state, DEVICE)["devices"] and time.time() < deadline:
        time.sleep(0.5)
        state = live()
    devices = track(state, DEVICE)["devices"]
    log("devices", devices=devices)
    expect("exactly one Operator loaded", [d["class_name"] for d in devices] == ["Operator"], devices=[(d["name"], d["class_name"]) for d in devices])
    strip = lambda s: [(t["name"], t["devices"]) for t in tracks(s) if t["name"] != DEVICE]
    expect("no other device chain changed", strip(before) == strip(state))


def parameters():
    state = live()
    target = track(state, DEVICE)
    params = target["devices"][0]["parameters"]
    smooth = next(p for p in params if not p["is_quantized"] and p["min"] == 0.0 and p["max"] == 1.0)
    stepped = next(p for p in params if p["is_quantized"] and p["max"] - p["min"] >= 1)
    fraction = stepped["min"] + 0.4
    wanted = 0.25 if smooth["value"] != 0.25 else 0.5

    def change(param, value):
        return {"track_id": target["id"], "device_index": 0, "parameter_index": param["index"], "value": value}

    def value(s, param):
        return track(s, DEVICE)["devices"][0]["parameters"][param["index"]]["value"]

    baseline = shape(state)
    log("parameters", smooth=smooth, stepped=stepped, wanted=wanted, fraction=fraction)
    # 1. ordinary write and rollback
    job, state = run_job(execute(production.create_device_parameter_plan({"changes": [change(smooth, wanted)]})), "%s reads back %s" % (smooth["name"], wanted))
    expect("requested value observed in Live", abs(value(state, smooth) - wanted) < 1e-6, original=smooth["value"], requested=wanted, observed=value(state, smooth))
    _undo, state = roll_back(job, 1, baseline)
    expect("original value restored", value(state, smooth) == smooth["value"], observed=value(state, smooth))
    # 2. a write Live itself will not hold exactly
    job, state = run_job(execute(production.create_device_parameter_plan({"changes": [change(stepped, fraction)]})),
                         "Live snaps %s so readback fails, the original is restored and the job is Failed" % stepped["name"], status="Failed")
    expect("stepped parameter back at its original and state exact", value(state, stepped) == stepped["value"] and shape(state) == baseline,
           requested=fraction, observed=value(state, stepped))
    # 3. good write, then the rejected one
    job, state = run_job(execute(production.create_device_parameter_plan({"changes": [change(smooth, wanted), change(stepped, fraction)]})),
                         "first write stays and is recorded, second is restored, job is Partial failure", status="Partial failure")
    expect("only the first change remains", abs(value(state, smooth) - wanted) < 1e-6 and value(state, stepped) == stepped["value"],
           smooth=value(state, smooth), stepped=value(state, stepped), recorded=len(job["execution"]["before"]))
    _undo, state = roll_back(job, 1, baseline)
    expect("partial job fully reversed", value(state, smooth) == smooth["value"] and value(state, stepped) == stepped["value"])


def snapped():
    """A rejected write whose snapped value cannot be the original: Algorithm 0, asked for 5.4."""
    state = live()
    target, baseline = track(state, DEVICE), shape(state)
    param = next(p for p in target["devices"][0]["parameters"] if p["name"] == "Algorithm")
    expect("Algorithm starts at 0 and is stepped", param["value"] == 0.0 and param["is_quantized"], parameter=param)
    value = lambda s: track(s, DEVICE)["devices"][0]["parameters"][param["index"]]["value"]
    plan = lambda v: production.create_device_parameter_plan({"changes": [
        {"track_id": target["id"], "device_index": 0, "parameter_index": param["index"], "value": v}]})
    job, state = run_job(execute(plan(5.0)), "a legal step is held, so the parameter does move")
    expect("Live holds 5", value(state) == 5.0, observed=value(state))
    _undo, state = roll_back(job, 1, baseline)
    job, state = run_job(execute(plan(5.4)), "Live cannot hold 5.4: job Failed, Algorithm back at 0", status="Failed")
    expect("restored to 0 with nothing left to roll back", value(state) == 0.0 and shape(state) == baseline
           and job["execution"]["before"] == [] and "attempt" not in job["execution"], requested=5.4, observed=value(state))


def role_tracks():
    accepted([{"type": "create_midi_track", "name": n} for n in (KICK, BASS, OTHER)]
             + [clip(KICK, "Four", [36] * 16), clip(BASS, "Root", [36, 39, 43, 36], step=4.0), clip(OTHER, "Untouched", [90, 91])],
             "two role-named tracks and one unrelated track, one four-bar clip each")


def arrangement():
    state = steady(live())
    expect("fixture tracks hold one Session clip and nothing in the Arrangement", state["production"]["arrangement_end"] == 0.0
           and all(len(track(state, n)["session_clips"]) == 1 for n in (KICK, BASS, OTHER)))

    def place(names, intent):
        return production.create_session_to_arrangement_plan({"intent": intent, "sources": [
            {"track_id": track(live(), n)["id"], "source_scene_index": 0, "destination_beat": 0} for n in names]})

    def placed(s, name):
        return [(c["start_beat"], c["end_beat"], c["fingerprint"]) for c in track(s, name)["arrangement_clips"]]

    _job, state = run_job(execute(place([OTHER], "Unrelated clip")), "one clip at beat 0 on the unrelated track")
    unrelated, baseline = placed(state, OTHER), shape(state)
    expect("unrelated clip placed at 0-16", [c[:2] for c in unrelated] == [(0.0, 16.0)])
    job, state = run_job(execute(place([KICK, BASS], "Session sources")), "Kick and Bass at beat 0")
    expect("both copies match their Session source", all(placed(state, n) == [(0.0, 16.0, track(state, n)["session_clips"][0]["fingerprint"])] for n in (KICK, BASS)))
    _undo, state = roll_back(job, 2, baseline)
    _job, state = run_job(execute(place([KICK, BASS], "Session sources again")), "Kick and Bass at beat 0 again")
    baseline = shape(state)
    sources = {n: placed(state, n) for n in (KICK, BASS)}
    plan = production.create_scaffold_plan({"genre": "House", "roles": {track(state, KICK)["id"]: "Kick", track(state, BASS)["id"]: "Bass"}})
    copies = plan["actions"][0]["copies"]
    log("preview", copies=len(copies), start_bar=plan["start_bar"], actual_end_bar=plan["actual_end_bar"], phrase_bars=plan["phrase_bars"],
        action=plan["actions"][0]["type"], coverage=[[c["section"], c["track_name"], c["destination_bar"], c["placed_bars"]] for c in plan["source_coverage"]])
    expect("preview uses only the two chosen tracks", {c["source_track_id"] for c in copies} == {track(state, KICK)["id"], track(state, BASS)["id"]})
    job, state = run_job(execute(plan), "exactly the %d previewed copies at the previewed beats" % len(copies))
    want = sorted((c["source_track_id"], c["destination_beat"], c["source_fingerprint"]) for c in copies)
    got = sorted((t["id"], c["start_beat"], c["fingerprint"]) for t in tracks(state) for c in t["arrangement_clips"] if c["start_beat"] > 0)
    expect("placement equals preview", want == got, previewed=len(want), observed=len(got))
    _undo, state = roll_back(job, len(copies), baseline)
    expect("sources and unrelated clip survive", placed(state, OTHER) == unrelated and all(placed(state, n) == sources[n] for n in (KICK, BASS)))


def lab():
    state = live()
    before = copy.deepcopy(state)
    synth = track(state, DEVICE)
    doc = composition.default_document()
    ref = {"id": synth["id"], "name": synth["name"], "session_id": state["session_id"]}
    base = doc["sections"][0]
    doc.update(title="Step 1 Live check", bpm=120, target_seconds=20)
    doc["assignments"]["motif"] = ref
    doc["sections"] = [dict(copy.deepcopy(base), id="four", name="Four", metre=[4, 4], grouping=[2, 2], bars=2, active_parts=["motif"], motif_transform="original"),
                       dict(copy.deepcopy(base), id="seven", name="Seven", metre=[7, 8], grouping=[2, 2, 3], bars=2, active_parts=["motif"], motif_transform="displace")]
    base_revision = composition_service.get_revision()["revision"]
    saved = composition_service.save({"base_revision": base_revision, "composition": doc})
    # lock the first part, then confirm an edit to it is refused
    locked = copy.deepcopy(saved["composition"])
    locked["sections"][0]["parts"]["motif"]["locked"] = True
    saved = composition_service.save({"base_revision": saved["revision"], "composition": locked})
    edited = copy.deepcopy(saved["composition"])
    edited["sections"][0]["parts"]["motif"]["notes"][0]["velocity"] = 1
    try:
        composition_service.save({"base_revision": saved["revision"], "composition": edited})
        refused_edit = ""
    except ValueError as exc:
        refused_edit = str(exc)
    expect("locked part refuses an edit", "Unlock" in refused_edit, message=refused_edit)
    compiled = composition_service.compile_revision({"revision": saved["revision"]})
    log("compile", revision=saved["revision"], sections=compiled["sections"], total_beats=compiled["total_beats"])
    job, state = run_job(lambda: composition_service.apply({"revision": saved["revision"], "working_copy_confirmed": True}),
                         "two clips after existing material, 4/4 then 7/8, notes equal the compiled score, existing material and synth unchanged")
    start, execution = job["start_beat"], job["execution"]
    expect("clip timing and metre equal the compile preview",
           [(c["start_beat"], c["end_beat"], c["metre"]) for c in execution["clips"]]
           == [(start + s["start_beat"], start + s["start_beat"] + s["length_beats"], s["metre"]) for s in compiled["sections"]], clips=execution["clips"])
    clip_notes = lambda ns: sorted((int(n["pitch"]), round(n["start"], 4), round(n["duration"], 4), round(n["velocity"]), bool(n.get("mute", False))) for n in ns)
    for i, section in enumerate(saved["composition"]["sections"]):
        score, seen = clip_notes(section["parts"]["motif"]["notes"]), clip_notes(notes(state, DEVICE, before["scene_count"] + i))
        expect("Live notes equal the saved score: %s" % section["name"], score == seen, notes=len(score), observed=len(seen))
    old = {t["id"]: t for t in tracks(before)}
    expect("instruments, mixers, existing clips and tempo unchanged", state["tempo"] == before["tempo"] and [t["id"] for t in tracks(state)] == list(old) and all(
        t["devices"] == old[t["id"]]["devices"] and t["mixer"] == old[t["id"]]["mixer"]
        and all(c in t["arrangement_clips"] for c in old[t["id"]]["arrangement_clips"])
        and all(c in t["session_clips"] for c in old[t["id"]]["session_clips"]) for t in tracks(state)))
    log("not_run", markers=job["markers"], reason="Metre markers are inserted and checked in Live's UI")


def one_event(actions, expected, kind, contains=""):
    """CE-06: exactly one terminal event, even after Live has had time for deferred work."""
    offset = queue.EVENTS_FILE.stat().st_size
    state, _kinds, message = send(actions, expected)
    time.sleep(3)
    command = next(e["data"]["command_id"] for e in events_after(offset) if e["type"] in ("command_complete", "error") and e["data"].get("command_id"))
    kinds = [e["type"] for e in events_after(offset) if e["type"] in ("command_complete", "error") and e["data"].get("command_id") == command]
    expect("exactly one terminal event: %s" % kind, kinds == [kind] and contains in message, kinds=kinds, message=message)
    return steady(live())


def outcomes():
    """CE-06 in real Live. Run in a fresh session of the saved, blank disposable Set."""
    state = live()
    expect("updated bridge on the blank Set", state["bridge_version"] == "2026-12-22-command-outcome-1" and len(tracks(state)) == 4
           and [t["name"] for t in tracks(state)] == ["1-MIDI", "2-MIDI", "3-Audio", "4-Audio"], version=state["bridge_version"])
    one_event([clip("1-MIDI", "Source", [60, 63, 67])], "a plain command still completes once", "command_complete")

    def place(beat):
        return production.create_session_to_arrangement_plan({"intent": "CE-06", "sources": [
            {"track_id": track(live(), "1-MIDI")["id"], "source_scene_index": 0, "destination_beat": beat}]})

    job, state = run_job(execute(place(0)), "one clip at beat 0")
    placed = shape(state)
    offset = queue.EVENTS_FILE.stat().st_size
    # The same beat again: the plan is accepted, then the bridge finds the destination occupied.
    job, state = run_job(execute(place(0)), "occupied destination: job Failed, one error event, nothing placed", status="Failed")
    time.sleep(3)
    seen = [e["type"] for e in events_after(offset) if e["data"].get("command_id") == job["command_id"]]
    expect("the failed job logged an error and no completion", seen == ["error"], events=seen)
    expect("nothing was placed", shape(state) == placed)

    offset = queue.EVENTS_FILE.stat().st_size
    probe = production.create_plan({"intent": "CE-06 deferred job", "snapshot_name": "Before cue probe", "actions": [{"type": "probe_arrangement_locators"}]})
    job, state = run_job(execute(probe), "a cue is created, read back and deleted over several ticks, then one completion")
    time.sleep(3)
    ended = [e for e in events_after(offset) if e["data"].get("command_id") == job["command_id"]]
    expect("completion came once, after the deferred job finished", [e["type"] for e in ended] == ["command_complete"]
           and ended[0]["created_at"] >= job["execution"]["finished_at"], finished_at=job["execution"]["finished_at"], event_at=ended[0]["created_at"],
           ran_for=round(job["execution"]["finished_at"] - job["execution"]["started_at"], 3), path=job["execution"]["locator_probe"].get("path"))
    expect("no cue left behind", state["production"]["locators"] == [])

    before = shape(live())
    one_event([{"type": "load_stock_instruments", "tracks": {"2-MIDI": ["zzqx no such instrument"]}}], "missing instrument is an error", "error", "no matching browser item")
    one_event([{"type": "route_midi", "source_track": "2-MIDI", "target_track": "3-Audio"}], "Live offers no such route, so retries run out and one error follows", "error", "retry exhausted")
    one_event([{"type": "copy_session_to_arrangement", "sections": [{"scene_index": 7, "start_beat": 64}]}], "an empty scene copies nothing, so it is an error", "error", "nothing was copied")
    expect("none of the three failures changed the Set", shape(live()) == before)
    one_event([{"type": "start_playback", "beat": 0}], "playback reports once, after its last attempt", "command_complete")
    one_event([{"type": "stop_playback"}], "playback stops", "command_complete")


def nothing_queued(text, call, contains):
    """The call must refuse, and the command queue must not grow."""
    size = queue.COMMANDS_FILE.stat().st_size
    try:
        call()
        message = ""
    except ValueError as exc:
        message = str(exc)
    expect(text, contains in message and queue.COMMANDS_FILE.stat().st_size == size, message=message)


def confirm(draft):
    return lambda: chat_review.apply({"draft_id": draft["id"], "working_copy_confirmed": True})


def chat():
    """CE-07 in real Live, through the review module. The server and the planner are not run."""
    before = steady(live())
    size = queue.COMMANDS_FILE.stat().st_size
    actions = [{"type": "set_tempo", "bpm": 121}, {"type": "create_midi_track", "name": "CE07 Chat"}]
    draft = chat_review.draft(actions, "Queued 2 actions.")
    log("draft", summaries=draft["summaries"], reply=draft["reply"], can_apply=draft["can_apply"], reason=draft["reason"])
    time.sleep(3)
    expect("a draft queues nothing and changes nothing", draft["can_apply"] and queue.COMMANDS_FILE.stat().st_size == size
           and shape(live()) == shape(before))
    offset = queue.EVENTS_FILE.stat().st_size
    log("expected", expected="after Apply: tempo 121 and one appended track, one completion")
    sent = confirm(draft)()
    state, _rows, done = settle(offset, sent["command_id"])
    state = steady(state)
    expect("Live shows exactly the reviewed changes", [e["type"] for e in done] == ["command_complete"] and state["tempo"] == 121.0
           and [t["name"] for t in tracks(state)] == [t["name"] for t in tracks(before)] + ["CE07 Chat"], tempo=state["tempo"])
    nothing_queued("the same draft cannot be sent twice", confirm(draft), "already been submitted")
    stale = chat_review.draft([{"type": "set_tempo", "bpm": 140}], "x")
    state = accepted([{"type": "set_tempo", "bpm": 122}], "the Set changes after the proposal was made")
    nothing_queued("a stale draft is refused", confirm(stale), "state changed")
    blocked = chat_review.draft([{"type": "set_tempo", "bpm": 140}, {"type": "add_device", "device": "Reverb"}], "x")
    nothing_queued("an unsupported action blocks the whole draft", confirm(blocked), "add_device")
    expect("no refused draft reached Live", live(after=time.time())["tempo"] == 122.0)


def refuse_everything(state, contains):
    """Every app entry point that writes must refuse, and nothing may be queued."""
    draft = chat_review.draft([{"type": "set_tempo", "bpm": 140}], "x")
    nothing_queued("chat apply is refused", confirm(draft), contains)
    target = next(t for t in tracks(state) if t["name"].endswith("MIDI"))
    plan = production.create_plan({"intent": "refusal check", "snapshot_name": "refusal check", "actions": [
        {"type": "set_track_mixer", "target_track_id": target["id"], "values": {"pan": 0.25}}]})
    nothing_queued("Production apply is refused", execute(plan), contains)
    doc = composition.default_document()
    doc["assignments"]["motif"] = {"id": target["id"], "name": target["name"], "session_id": state["session_id"]}
    doc["sections"] = [dict(doc["sections"][0], active_parts=["motif"])]
    saved = composition_service.save({"base_revision": composition_service.get_revision()["revision"], "composition": doc})
    nothing_queued("Composition Lab apply is refused", lambda: composition_service.apply(
        {"revision": saved["revision"], "working_copy_confirmed": True}), contains)
    nothing_queued("sample import is refused", lambda: samples.import_shuffled_slot(
        {"path": "unused.wav", "track_id": "auto", "working_copy_confirmed": True}), contains)
    # Audio to MIDI and slicing both write through this one function, after their analysis.
    nothing_queued("audio to MIDI and slicing are refused", lambda: samples._maybe_queue_midi_to_live(
        {"target_track_id": target["id"], "working_copy_confirmed": True},
        [{"pitch": 60, "start": 0, "duration": 1, "velocity": 90}], "CE-09", 120.0), contains)


def unsaved():
    """CE-07 to CE-09 on an untitled Set (--set ""). Sends nothing to Live."""
    state = queue.current_state()
    expect("Live is connected with an unsaved Set", state.get("connected") and time.time() - state["updated_at"] < 5
           and not state.get("set_path") and state["session_id"] == ARGS.session)
    refuse_everything(state, "unsaved")


def original():
    """A saved Set whose name does not mark it as a working copy: use a disposable copy. Sends nothing to Live."""
    state = queue.current_state()
    expect("Live is connected with a saved Set that is not named as a working copy", state.get("connected")
           and time.time() - state["updated_at"] < 5 and state["session_id"] == ARGS.session and state.get("set_path") == ARGS.set
           and working_copy.check(state["set_path"])["reason"] == "original_set")
    file_before = hashlib.sha256(Path(ARGS.set).read_bytes()).hexdigest()
    refuse_everything(state, "does not look like a working copy")
    time.sleep(3)
    after = queue.current_state()
    expect("Live and the Set file are unchanged", after["updated_at"] > state["updated_at"] and shape(after) == shape(state)
           and after["tempo"] == state["tempo"] and hashlib.sha256(Path(ARGS.set).read_bytes()).hexdigest() == file_before)


def device_names():
    """Only the controls of Ableton's own devices may be named over MCP, checked against real devices."""
    native, rack, plugin = {"MCP Operator": "Operator", "MCP Wavetable": "Wavetable", "MCP Drift": "Drift"}, "MCP Rack", "3-Audio"
    accepted([{"type": "create_midi_track", "name": n} for n in (*native, rack)], "four new tracks")
    accepted([{"type": "load_stock_instruments", "tracks": {**{t: [q] for t, q in native.items()}, rack: ["Focus Kit.adg", "Focus Kit"]}},
              {"type": "load_user_vst_instruments", "tracks": {plugin: ["AUDelay"]}}], "three Ableton devices, one rack and one Apple plug-in load")
    deadline = time.time() + 40
    while not all(track(live(), n)["devices"] for n in (*native, rack, plugin)) and time.time() < deadline:
        time.sleep(0.5)
    state = steady(live())
    found = {n: track(state, n)["devices"] for n in (*native, rack, plugin)}
    log("devices", devices={n: [(d["class_name"], [p["name"] for p in d["parameters"]]) for d in ds] for n, ds in found.items()})
    expect("one device loaded on each track", all(len(ds) == 1 for ds in found.values()))
    status = mcp_tools.live_status()
    shown = {t["name"]: s["devices"][0] for t, s in zip(tracks(state), status["tracks"]) if s["devices"]}
    for name in native:
        expect("control names shown: %s" % name, shown[name]["names_shown"] and [p.get("name") for p in shown[name]["parameters"]]
               == [p["name"] for p in found[name][0]["parameters"]], names=[p.get("name") for p in shown[name]["parameters"]][:4])
    for name in (rack, plugin):
        expect("control names hidden: %s" % name, not shown[name]["names_shown"] and not any("name" in p for p in shown[name]["parameters"]),
               parameters=len(shown[name]["parameters"]))


# Three earlier edits, not one: if a single Undo merges separate jobs all three go, if Undo was pressed twice two survive.
EARLIER, PANNED, SYNTH = {"1-MIDI": 0.25, "3-Audio": 0.375, "4-Audio": 0.5}, "2-MIDI", "MCP Operator"


def undo_values(state):
    synth = track(state, SYNTH)
    return {**{"earlier_" + name: round(track(state, name)["mixer"]["pan"], 4) for name in EARLIER}, "batch_pan": round(track(state, PANNED)["mixer"]["pan"], 4),
            "batch_algorithm": next(p["value"] for p in synth["devices"][0]["parameters"] if p["name"] == "Algorithm")}


def undo_arm():
    """Three unrelated jobs, then one job with two edits. After this, nothing may write to Live before the Undo."""
    state = steady(live())
    mix = lambda s, name, pan: {"type": "set_track_mixer", "target_track_id": track(s, name)["id"], "values": {"pan": pan}}
    make = lambda actions: execute(production.create_plan({"intent": "single undo test", "snapshot_name": "single undo test", "actions": actions}))
    start = undo_values(state)
    expect("the Set starts from centred pans", not any(start.values()), start=start)
    before = state
    for name, pan in EARLIER.items():
        run_job(make([mix(before, name, pan)]), "an unrelated earlier edit on %s" % name)
        before = steady(live())
    algorithm = next(p for p in track(before, SYNTH)["devices"][0]["parameters"] if p["name"] == "Algorithm")
    _job, _state = run_job(make([mix(before, PANNED, -0.25), {"type": "set_device_parameter", "target_track_id": track(before, SYNTH)["id"],
                                 "device_index": 0, "parameter_index": algorithm["index"], "value": 5.0}]), "two edits in one job")
    after = steady(live())
    log("armed", start=start, before_batch=undo_values(before), after_batch=undo_values(after))
    expect("the batch changed both targets and left the earlier edits", undo_values(after) == {**undo_values(before), "batch_pan": -0.25, "batch_algorithm": 5.0}
           and undo_values(before) == {**start, **{"earlier_" + name: pan for name, pan in EARLIER.items()}})
    (Path(ARGS.out) / "undo.json").write_text(json.dumps({"start": start, "before": before, "after": after}))


def undo_watch():
    """Wait for the person at the computer to press Undo once, then say exactly what it changed. Writes nothing to Live."""
    saved = json.loads((Path(ARGS.out) / "undo.json").read_text())
    armed, deadline = saved["after"], time.time() + 7000
    size = queue.COMMANDS_FILE.stat().st_size
    expect("Live still shows the batch", shape(live()) == shape(armed))
    while shape(live(timeout=600)) == shape(armed):
        if time.time() > deadline:
            raise Mismatch("No Undo seen")
        time.sleep(0.3)
    seen, quiet = undo_values(live()), time.time()
    log("seen", values=seen)
    while time.time() - quiet < 6:    # every state on the way, so a second press is visible
        time.sleep(0.1)
        if undo_values(live()) != seen:
            seen, quiet = undo_values(live()), time.time()
            log("seen", values=seen)
    state = steady(live())
    now, before, after = (undo_values(s) for s in (state, saved["before"], armed))
    log("undo", before_batch=before, after_batch=after, after_undo=now, restored=[k for k in now if now[k] != after[k]],
        not_restored=[k for k in now if k.startswith("batch") and now[k] != before[k]])
    expect("no command was sent while waiting", queue.COMMANDS_FILE.stat().st_size == size)
    expect("one Undo restored the whole Set to just before the batch, keeping the earlier edits", shape(state) == shape(saved["before"]))


STAGES = {f.__name__: f for f in (insertion, collision, duplicate, occupied, device, parameters, snapped, role_tracks, arrangement, lab, outcomes, chat, unsaved, original, device_names, undo_arm, undo_watch)}


def main():
    global ARGS
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("stage", choices=list(STAGES))
    ARGS = parser.parse_args()
    out = Path(ARGS.out).resolve()
    ledger = out / "stages.json"
    out.mkdir(parents=True, exist_ok=True)
    done = json.loads(ledger.read_text()) if ledger.exists() else {}
    if ARGS.stage in done:
        raise SystemExit("Stage already attempted (%s); not repeating it" % done[ARGS.stage])
    production.ROOT, composition_service.ROOT = out / "production", out / "compositions"
    samples.ROOT, samples.REGIONS = out / "samples", out / "regions"
    done[ARGS.stage] = "started"
    ledger.write_text(json.dumps(done))
    try:
        STAGES[ARGS.stage]()
        done[ARGS.stage] = "passed"
    except Exception as exc:
        done[ARGS.stage] = "stopped"
        log("STOPPED", error="%s: %s" % (type(exc).__name__, exc))
        raise SystemExit(1)
    finally:
        ledger.write_text(json.dumps(done))


if __name__ == "__main__":
    main()
