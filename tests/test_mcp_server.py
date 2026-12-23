"""The MCP server must never change Live, keep names local and never call an unchecked change verified."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from vibelton import composition, composition_service, mcp_server, mcp_tools, production, samples

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ["live_status", "theory_card", "plan_local", "composition_compile", "preview_batch", "request_apply", "job_status", "preview_rollback"]
SECRET = "ZZSECRET"
META = "io.modelcontextprotocol/"
MODERN = {"_meta": {META + "protocolVersion": "2026-07-28", META + "clientCapabilities": {}}}
FINGERPRINT = "a" * 64


def live_state() -> dict:
    """A connected Set in which every name, path and label carries a marker that must never be returned."""
    def clip(start):
        return {"name": SECRET + " clip", "start_beat": start, "end_beat": start + 16.0, "fingerprint": FINGERPRINT}

    parameters = [{"index": 0, "name": SECRET + " cutoff", "value": .5, "min": 0.0, "max": 1.0, "is_quantized": False},
                  {"index": 1, "name": SECRET + " mode", "value": 2.0, "min": 0.0, "max": 5.0, "is_quantized": True},
                  {"index": 2, "name": SECRET + " wide", "value": 1.0, "min": 0.0, "max": 100.0, "is_quantized": False}]
    tracks = [{"id": "bass-id", "name": SECRET + " Bass", "type": "midi", "index": 0, "routing": SECRET, "is_group": False,
               "mixer": {"volume": .6, "pan": 0.0, "sends": [.1, .2]}, "devices": [{"name": SECRET, "class_name": SECRET, "parameters": parameters}],
               "arrangement_clips": [clip(0.0)], "session_clips": [dict(clip(0.0), scene_index=0)]},
              {"id": "other-id", "name": SECRET, "type": "audio", "index": 1, "routing": SECRET, "is_group": False,
               "mixer": {"volume": .6, "pan": 0.0, "sends": [.1, .2]}, "devices": [], "arrangement_clips": [], "session_clips": []}]
    set_path = "/Users/%s/%s vibelton-working-copy.als" % (SECRET, SECRET)
    return {"connected": True, "updated_at": time.time(), "session_id": "session", "bridge_version": SECRET, "tempo": 124.0, "metre": [4, 4],
            "scene_count": 8, "arrangement_end": 16.0, "arrangement_readable": True, "set_path": set_path,
            "capabilities": ["composition_v1", "production_v1", "arrangement_copy_v2", SECRET], "tracks": copy.deepcopy(tracks),
            "production": {"schema_version": "x", "session_id": "session", "revision": "before", "set_path": set_path, "tracks": tracks,
                           "locators": [], "scene_names": [SECRET], "arrangement_end": 16.0, "metre": [4, 4], "tempo": 124.0,
                           "arrangement_readable": True}}


class ToolCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.state = live_state()
        self.sent: list = []

        def enqueue(actions, source):
            self.sent.append(actions)
            return {"id": "command"}

        for target, name, value in ((production, "ROOT", self.home / "production"), (composition_service, "ROOT", self.home / "compositions"),
                                    (samples, "ROOT", self.home / "samples"), (production.queue, "QUEUE_DIR", self.home / "queue"),
                                    (production.queue, "current_state", lambda: self.state), (production.queue, "enqueue", enqueue)):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.server = mcp_server.Server()

    def files(self) -> dict:
        return {str(p): p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

    def call(self, name: str, **arguments) -> dict:
        """Call through the protocol. Every call must write nothing, queue nothing and leak nothing."""
        before, sent = self.files(), len(self.sent)
        reply = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                    "params": {**MODERN, "name": name, "arguments": arguments}})
        self.assertEqual(before, self.files(), "%s changed a file" % name)
        self.assertEqual(sent, len(self.sent), "%s queued a command" % name)
        self.assertNotIn(SECRET, json.dumps(reply), "%s leaked a name" % name)
        self.assertNotIn(str(self.home), json.dumps(reply))
        self.assertIn("result", reply, reply)
        result = reply["result"]
        self.assertEqual(result["structuredContent"], json.loads(result["content"][0]["text"]))
        self.failed = result["isError"]
        return result["structuredContent"]

    def refuse(self, code: str, name: str, **arguments) -> None:
        result = self.call(name, **arguments)
        self.assertTrue(self.failed, result)
        self.assertEqual(code, result["error"]["code"])

    def preview(self, *actions) -> dict:
        return self.call("preview_batch", snapshot_id=self.call("live_status")["snapshot_id"], actions=list(actions))

    def track(self, position: int = 1) -> str:
        return self.call("live_status")["tracks"][position - 1]["track_id"]

    # jobs are made with the real Production service, then given the bridge's answer
    def job(self, actions, execution=None) -> str:
        plan = production.create_plan({"intent": SECRET, "snapshot_name": SECRET, "actions": actions})
        job = production.execute({"plan_id": plan["id"], "working_copy_confirmed": True})
        if execution:
            execution = {"finished_at": time.time() - 1, **execution}
            production._write(self.home / "queue" / "production-executions" / (job["id"] + ".json"), execution)
        return job["id"]

    def pan_job(self, status="Applied", live=.25, **extra) -> str:
        entry = lambda v: {"type": "set_track_mixer", "target_track_id": "bass-id", "values": {"pan": v}}
        job_id = self.job([entry(.25)], {"status": status, "session_id": "session", "completed_actions": 1, "before": [entry(0.0)],
                                         "after": [entry(.25)], "post_revision": "after", **extra})
        self.state["production"]["tracks"][0]["mixer"]["pan"] = live
        self.state["production"]["revision"] = "after"
        return job_id


class ToolListTest(unittest.TestCase):
    def test_exactly_the_approved_tools_and_only_one_can_ask_for_a_change(self) -> None:
        self.assertEqual(TOOLS, [t["name"] for t in mcp_tools.TOOLS])
        self.assertEqual(TOOLS, list(mcp_tools.HANDLERS))
        for tool in mcp_tools.TOOLS:
            self.assertIs(tool["name"] != "request_apply", tool["annotations"]["readOnlyHint"])
            self.assertIs(False, tool["inputSchema"]["additionalProperties"])

    def test_inputs_match_the_approved_design(self) -> None:
        design = json.loads((ROOT / "docs" / "mcp-tools.example.json").read_text(encoding="utf-8"))["tools"]
        self.assertEqual({t["name"]: t["inputSchema"] for t in design if t["name"] in TOOLS},
                         {t["name"]: t["inputSchema"] for t in mcp_tools.TOOLS})


class LiveStatusTest(ToolCase):
    def test_reports_targets_without_names(self) -> None:
        status = self.call("live_status")
        self.assertEqual("connected", status["live"])
        self.assertIs(False, status["writes_enabled"])
        self.assertEqual({"named_as_working_copy": True, "reason": "working_copy"}, status["working_copy"])
        track = status["tracks"][0]
        self.assertEqual(("midi", "Bass", 0.0), (track["type"], track["role_guess"], track["pan"]))
        self.assertEqual({"parameter_index": 1, "value": 2.0, "min": 0.0, "max": 5.0, "stepped": True}, track["devices"][0]["parameters"][1])
        self.assertNotIn("bass-id", json.dumps(status))

    def test_unavailable_live_gives_no_targets_or_old_values(self) -> None:
        for change in ({"updated_at": time.time() - 60}, {"connected": False}, {"production": None}, {"capabilities": []}):
            self.state = {**live_state(), **change}
            status = self.call("live_status")
            self.assertEqual("unavailable", status["live"], change)
            self.assertIsNone(status["snapshot_id"])
            for key in ("tracks", "tempo", "metre", "working_copy"):
                self.assertNotIn(key, status)
        self.state = {**live_state(), "connected": False}
        self.refuse("live_disconnected", "preview_batch", snapshot_id="s_x", actions=[{"type": "set_tempo", "bpm": 120}])

    def test_original_set_is_flagged(self) -> None:
        self.state["production"]["set_path"] = "/%s.als" % SECRET
        self.assertEqual({"named_as_working_copy": False, "reason": "original_set"}, self.call("live_status")["working_copy"])
        self.assertIn("not_a_working_copy", self.preview({"type": "set_tempo", "bpm": 120})["blocked_by"])


class PreviewBatchTest(ToolCase):
    def test_compares_with_current_values_and_says_what_blocks_it(self) -> None:
        track = self.track()
        result = self.preview({"type": "set_tempo", "bpm": 126}, {"type": "set_track_mixer", "track_id": track, "pan": -.2},
                              {"type": "set_device_parameter", "track_id": track, "device_index": 0, "parameter_index": 0, "value": .75})
        self.assertTrue(result["all_changes_valid"], result)
        self.assertEqual([(124.0, 126), (0.0, -.2), (.5, .75)], [(c["now"], c["requested"]) for c in result["changes"]])
        self.assertIs(False, result["can_apply"])
        self.assertEqual(["change_type_not_enabled", "control_not_named", "single_undo_unavailable"], result["blocked_by"])

    def test_bad_targets_and_values_are_explained(self) -> None:
        track = self.track()
        parameter = lambda index, value, device=0: {"type": "set_device_parameter", "track_id": track, "device_index": device,
                                                    "parameter_index": index, "value": value}
        for code, action in (("unknown_track", {"type": "set_track_mixer", "track_id": "t_nope", "pan": 0}), ("unknown_parameter", parameter(9, 0)),
                             ("unknown_parameter", parameter(0, 0, 4)), ("out_of_range", parameter(0, 2)), ("stepped_parameter", parameter(1, 2.5)),
                             ("plan_not_found", {"type": "apply_arrangement_copies", "plan_id": "nope"})):
            result = self.preview(action)
            self.assertEqual(code, result["changes"][0]["problem"]["code"])
            self.assertFalse(result["all_changes_valid"])
            self.assertIn("invalid_changes", result["blocked_by"])
        twice = self.preview(parameter(0, .1), parameter(0, .2))
        self.assertEqual([True, False], [c["valid"] for c in twice["changes"]])

    def test_warns_when_live_cannot_hold_the_value(self) -> None:
        change = lambda value: self.preview({"type": "set_device_parameter", "track_id": self.track(), "device_index": 0,
                                             "parameter_index": 2, "value": value})["changes"][0]["warnings"]
        self.assertEqual(["live_may_round_this_value_and_reject_it"], change(77.7))
        self.assertEqual([], change(77.5))

    def test_snapshot_must_be_current(self) -> None:
        snapshot = self.call("live_status")["snapshot_id"]
        for key, value in (("revision", "changed"), ("session_id", "other")):
            self.state = live_state()
            self.state["production"][key] = value
            if key == "session_id":
                self.state["session_id"] = value
            self.refuse("stale_snapshot", "preview_batch", snapshot_id=snapshot, actions=[{"type": "set_tempo", "bpm": 120}])

    def test_arrangement_plan_must_be_an_unused_copy_plan(self) -> None:
        plan = production.create_plan({"intent": "x", "snapshot_name": "x", "actions": [
            {"type": "set_track_mixer", "target_track_id": "bass-id", "values": {"pan": .1}}]})
        result = self.preview({"type": "apply_arrangement_copies", "plan_id": plan["id"]})
        self.assertEqual("not_an_arrangement_plan", result["changes"][0]["problem"]["code"])
        stored = {**plan, "actions": [{"type": "apply_arrangement_copies", "expected_end_beat": 32.0, "copies": [
            {"source_track_id": "bass-id", "source_start_beat": 0.0, "source_fingerprint": FINGERPRINT, "destination_beat": 16.0}]}]}
        path = production.ROOT / "plans" / (plan["id"] + ".json")
        production._write(path, stored)
        change = self.preview({"type": "apply_arrangement_copies", "plan_id": plan["id"]})["changes"][0]
        self.assertEqual((True, 1, [self.track()]), (change["valid"], change["copies"], change["tracks"]))
        for edit, code in (({"status": "Queued"}, "plan_already_submitted"), ({"source_revision": "old"}, "stale_plan")):
            production._write(path, {**stored, **edit})
            self.assertEqual(code, self.preview({"type": "apply_arrangement_copies", "plan_id": plan["id"]})["changes"][0]["problem"]["code"])


class ParameterNameTest(ToolCase):
    """Ableton's own control names may be shown. Names the user or a plug-in maker chose may not."""

    # Racks (macros), plug-ins, Max devices, and anything this version does not recognise.
    HIDDEN = ("InstrumentGroupDevice", "DrumGroupDevice", "AudioEffectGroupDevice", "MidiEffectGroupDevice", "PluginDevice", "AuPluginDevice",
              "MxDeviceInstrument", "MxDeviceAudioEffect", "MxDeviceMidiEffect", "MidiCcControl", "ProxyAudioEffectDevice", "SomethingNew", "autofilter2",
              "AutoFilter2 ", "", None, 7, ["AutoFilter2"], {"AutoFilter2": 1})

    def device(self, class_name, name="Filter Freq") -> dict:
        """The device's own label is always private: people rename devices."""
        return {"name": SECRET + " device", "class_name": class_name, "parameters": [
            {"index": 0, "name": name, "value": .5, "min": 0.0, "max": 1.0, "is_quantized": False},
            {"index": 1, "name": name, "value": 2.0, "min": 0.0, "max": 5.0, "is_quantized": True}]}

    def use(self, *devices) -> None:
        self.state = live_state()
        self.state["production"]["tracks"][0]["devices"] = list(devices)

    def change(self, value=.75, device=0, parameter=0) -> dict:
        return {"type": "set_device_parameter", "track_id": self.track(), "device_index": device, "parameter_index": parameter, "value": value}

    def job_on_device(self, status="Applied", device=0) -> str:
        entry = lambda v: {"type": "set_device_parameter", "target_track_id": "bass-id", "device_index": device, "parameter_index": 0, "value": v}
        job_id = self.job([entry(.75)], {"status": status, "session_id": "session", "completed_actions": 1, "before": [entry(.5)],
                                         "after": [entry(.75)], "post_revision": "after", "error": SECRET + " macro could not be set"})
        self.state["production"]["tracks"][0]["devices"][device]["parameters"][0]["value"] = .75
        self.state["production"]["revision"] = "after"
        return job_id

    def test_names_of_abletons_own_controls_are_shown(self) -> None:
        for class_name in ("AutoFilter2", "Eq8", "Compressor2", "Operator", "OriginalSimpler", "InstrumentVector", "MidiArpeggiator", "StereoGain"):
            self.use(self.device(class_name))
            device = self.call("live_status")["tracks"][0]["devices"][0]
            self.assertIs(True, device["names_shown"], class_name)
            self.assertEqual({"parameter_index": 0, "name": "Filter Freq", "value": .5, "min": 0.0, "max": 1.0, "stepped": False},
                             device["parameters"][0])
            self.assertEqual("Filter Freq", self.preview(self.change())["changes"][0]["parameter_name"])

    def test_macro_plugin_and_unknown_names_never_leave_in_any_response(self) -> None:
        # ToolCase.call fails on any response, refusal included, that holds a SECRET name.
        for class_name in self.HIDDEN:
            with self.subTest(class_name=class_name):
                self.use(self.device("AutoFilter2"), self.device(class_name, SECRET + " macro"))
                replies = [self.call("live_status")]
                device = replies[0]["tracks"][0]["devices"][1]
                self.assertIs(False, device["names_shown"])
                self.assertEqual({"parameter_index", "value", "min", "max", "stepped"}, set(device["parameters"][0]))
                for change in (self.change(device=1), self.change(9, 1), self.change(2.5, 1, 1), self.change(device=1, parameter=9), self.change(device=5)):
                    replies.append(self.preview(change))
                    self.assertNotIn("parameter_name", replies[-1]["changes"][0])
                replies.append(self.preview(self.change(device=1), self.change(device=1)))    # the duplicate is refused
                replies.append(self.call("preview_batch", snapshot_id="s_old", actions=[self.change(device=1)]))
                for status in ("Applied", "Failed", "Partial failure"):
                    self.state["production"]["revision"] = "before"
                    job_id = self.job_on_device(status, device=1)
                    replies += [self.call("job_status", job_id=job_id), self.call("preview_rollback", job_id=job_id)]
                replies += [self.call("theory_card", root="A", mode="minor"), self.call("plan_local", brief="Write a dark bass line in F minor"),
                            self.call("composition_compile", revision=99)]
                for private in ("GroupDevice", "PluginDevice", "MxDevice", "SomethingNew", "ProxyAudio", "macro"):
                    self.assertNotIn(private, json.dumps(replies))

    def test_a_macro_is_hidden_even_when_it_is_named_like_an_ableton_control(self) -> None:
        self.use(self.device("InstrumentGroupDevice", "Filter Freq"))
        self.assertNotIn("Filter Freq", json.dumps([self.call("live_status"), self.preview(self.change())]))

    def test_job_status_and_rollback_carry_no_names_at_all(self) -> None:
        self.use(self.device("AutoFilter2"))
        job_id = self.job_on_device()
        self.assertNotIn("Filter Freq", json.dumps([self.call("job_status", job_id=job_id), self.call("preview_rollback", job_id=job_id)]))

    def test_racks_plugins_and_max_devices_are_not_on_the_list(self) -> None:
        for class_name in mcp_tools.ABLETON_DEVICES:
            self.assertNotRegex(class_name, r"Group|Plugin|Plug-?in|^Mx|Proxy|Vst|Au[A-Z]")

    def test_a_name_that_is_not_text_is_left_out(self) -> None:
        self.use(self.device("AutoFilter2", {SECRET: SECRET}))
        self.assertNotIn("name", self.call("live_status")["tracks"][0]["devices"][0]["parameters"][0])


class JobStatusTest(ToolCase):
    def test_verified_needs_a_fresh_matching_reading(self) -> None:
        job_id = self.pan_job()
        status = self.call("job_status", job_id=job_id)
        self.assertEqual("verified", status["result"])
        change = status["changes"][0]
        self.assertEqual((.25, 0.0, .25, .25, True), tuple(change[k] for k in ("requested", "before", "read_back", "live_now", "matches_live_now")))
        self.assertIs(True, status["set_unchanged_since_job"])
        self.assertIn(job_id, [j["job_id"] for j in self.call("live_status")["recent_jobs"]])

    def test_a_later_edit_in_live_is_reported_as_a_difference(self) -> None:
        status = self.call("job_status", job_id=self.pan_job(live=.1))
        self.assertEqual(("differs_from_live_now", "applied", .25, .1), (status["result"], status["bridge_status"],
                                                                         status["changes"][0]["read_back"], status["changes"][0]["live_now"]))

    def test_never_verified_without_a_comparable_reading(self) -> None:
        job_id = self.pan_job()
        for change, reason in (({"updated_at": 0}, "live_unavailable"), ({"session_id": "new"}, "different_live_session")):
            state = {**copy.deepcopy(self.state), **change}
            state["production"]["session_id"] = state["session_id"]
            with patch.object(production.queue, "current_state", lambda: state):
                status = self.call("job_status", job_id=job_id)
            self.assertEqual(("applied_but_not_verified_now", None, reason),
                             (status["result"], status["matches_live_now"], status["not_checked_because"]))

    def test_unfinished_and_failed_jobs_keep_their_status(self) -> None:
        action = [{"type": "set_track_mixer", "target_track_id": "bass-id", "values": {"pan": .25}}]
        queued = self.job(action)
        self.assertEqual("queued", self.call("job_status", job_id=queued)["result"])
        self.state["session_id"] = self.state["production"]["session_id"] = "restarted"
        self.assertEqual("interrupted", self.call("job_status", job_id=queued)["result"])
        failed = self.call("job_status", job_id=self.pan_job("Failed", error=SECRET + " readback did not match"))
        self.assertEqual(("failed", "readback_mismatch"), (failed["result"], failed["error"]["code"]))
        partial = self.call("job_status", job_id=self.pan_job("Partial failure", error=SECRET, unverified_fields={"pan": SECRET}))
        self.assertEqual(("partial", True, "unexpected"), (partial["result"], partial["unresolved_write"], partial["error"]["code"]))
        odd = self.call("job_status", job_id=self.pan_job(SECRET))
        self.assertEqual("unknown", odd["result"])

    def test_setting_some_sends_compares_only_those(self) -> None:
        entry = {"type": "set_track_mixer", "target_track_id": "bass-id", "values": {"sends": [.4]}}
        job_id = self.job([entry], {"status": "Applied", "before": [{**entry, "values": {"sends": [.1]}}], "after": [entry]})
        self.state["production"]["tracks"][0]["mixer"]["sends"] = [.4, .2]
        self.assertEqual("verified", self.call("job_status", job_id=job_id)["result"])

    def test_a_reading_from_before_the_job_finished_proves_nothing(self) -> None:
        for finished in ({"finished_at": time.time() + 5}, {"finished_at": None}):
            for live in (.25, 0.0):
                status = self.call("job_status", job_id=self.pan_job(live=live, **finished))
                self.assertEqual(("applied_but_not_verified_now", None, "no_reading_since_job"),
                                 (status["result"], status["matches_live_now"], status["not_checked_because"]))

    CUES = [{"time": 16.0, "name": SECRET + " drop"}, {"time": 32.0, "name": SECRET + " outro"}]

    def with_actions(self, actions, execution) -> str:
        job_id = self.pan_job()
        path = production.ROOT / "plans" / (production._read(production.ROOT / "jobs" / (job_id + ".json"))["plan_id"] + ".json")
        production._write(path, {**production._read(path), "actions": actions})
        production._write(self.home / "queue" / "production-executions" / (job_id + ".json"),
                          {"status": "Applied", "finished_at": time.time() - 1, **execution})
        return job_id

    def test_a_missing_marker_is_a_difference(self) -> None:
        copies = [{"source_track_id": "bass-id", "source_start_beat": 0.0, "source_fingerprint": FINGERPRINT, "destination_beat": 0.0}]
        action = {"type": "apply_arrangement_copies", "copies": copies, "locators": self.CUES, "locators_deferred": False}
        job_id = self.with_actions([action], {"created_copies": copies, "created_locators": self.CUES})
        self.state["production"]["locators"] = list(reversed(self.CUES))
        status = self.call("job_status", job_id=job_id)
        self.assertEqual(("verified", {"requested": 2, "in_live_now": 2, "deferred": 0}), (status["result"], status["markers"]))
        self.state["production"]["locators"] = [self.CUES[0], {**self.CUES[1], "name": SECRET + " renamed"}]
        status = self.call("job_status", job_id=job_id)
        self.assertEqual(("differs_from_live_now", 1), (status["result"], status["markers"]["in_live_now"]))

    def test_deferred_markers_are_reported(self) -> None:
        copies = [{"source_track_id": "bass-id", "source_start_beat": 0.0, "source_fingerprint": FINGERPRINT, "destination_beat": 0.0}]
        job_id = self.with_actions([{"type": "apply_arrangement_copies", "copies": copies, "locators": [], "locators_deferred": True,
                                     "locator_definitions": self.CUES}], {"created_copies": copies})
        self.assertEqual({"requested": 0, "in_live_now": 0, "deferred": 2}, self.call("job_status", job_id=job_id)["markers"])

    def test_rollback_must_have_removed_its_markers(self) -> None:
        job_id = self.with_actions([{"type": "rollback_arrangement_copies", "copies": [], "locators": self.CUES}], {"deleted_copies": 0})
        self.state["production"]["locators"] = [self.CUES[1]]
        status = self.call("job_status", job_id=job_id)
        self.assertEqual(("differs_from_live_now", {"requested_removals": 2, "still_in_live_now": 1}), (status["result"], status["markers"]))
        self.state["production"]["locators"] = []
        self.assertEqual("verified", self.call("job_status", job_id=job_id)["result"])

    def test_nothing_to_compare_is_never_verified(self) -> None:
        for kind in ("apply_arrangement_copies", "rollback_arrangement_copies", "rollback_session_to_arrangement_copies"):
            job_id = self.with_actions([{"type": kind, "copies": []}], {})
            self.assertEqual("applied_but_not_verified_now", self.call("job_status", job_id=job_id)["result"], kind)

    def copies_job(self) -> str:
        job_id = self.pan_job()
        plan_path = production.ROOT / "plans" / (production._read(production.ROOT / "jobs" / (job_id + ".json"))["plan_id"] + ".json")
        copies = [{"source_track_id": "bass-id", "source_start_beat": 0.0, "source_fingerprint": FINGERPRINT, "destination_beat": b} for b in (16.0, 32.0)]
        production._write(plan_path, {**production._read(plan_path), "actions": [{"type": "apply_arrangement_copies", "copies": copies}]})
        production._write(self.home / "queue" / "production-executions" / (job_id + ".json"),
                          {"status": "Applied", "finished_at": time.time() - 1, "created_copies": copies, "arrangement_verified": True})
        self.state["production"]["tracks"][0]["arrangement_clips"] += [
            {"name": SECRET, "start_beat": b, "end_beat": b + 16, "fingerprint": FINGERPRINT} for b in (16.0, 32.0)]
        return job_id

    def test_copied_clips_are_counted_in_live_now(self) -> None:
        job_id = self.copies_job()
        status = self.call("job_status", job_id=job_id)
        self.assertEqual(("verified", {"requested": 2, "read_back": 2, "unchanged_in_live_now": 2}), (status["result"], status["clips"]))
        self.state["production"]["tracks"][0]["arrangement_clips"][1]["fingerprint"] = "b" * 64
        status = self.call("job_status", job_id=job_id)
        self.assertEqual(("differs_from_live_now", 1), (status["result"], status["clips"]["unchanged_in_live_now"]))

    def test_composition_is_never_called_verified(self) -> None:
        job_id = str(uuid.uuid4())
        composition_service.write(composition_service.ROOT / "jobs" / (job_id + ".json"), {
            "id": job_id, "revision": 1, "application_key": "1:full", "status": "Queued", "session_id": "session", "markers_verified": True,
            "markers": [{"section": SECRET}], "compiled": {"sections": [{"name": SECRET}]}})
        composition_service.write(self.home / "queue" / "composition-executions" / (job_id + ".json"), {
            "status": "Applied", "finished_at": time.time() - 1, "readback_verified": True, "clips": [{"name": SECRET + " clip", "start_beat": 0.0, "end_beat": 16.0, "metre": [4, 4]}]})
        status = self.call("job_status", job_id=job_id)
        self.assertEqual(("composition", "applied_but_not_verified_now", 1), (status["kind"], status["result"], status["clips"]["in_live_now"]))
        self.state["production"]["tracks"][0]["arrangement_clips"] = []
        self.assertEqual("differs_from_live_now", self.call("job_status", job_id=job_id)["result"])
        self.assertEqual(["no_recorded_rollback_for_this_kind"], self.call("preview_rollback", job_id=job_id)["blocked_by"])

    def test_unknown_job(self) -> None:
        for job_id in ("nope", str(uuid.uuid4())):
            self.refuse("job_not_found", "job_status", job_id=job_id)
            self.refuse("job_not_found", "preview_rollback", job_id=job_id)


class RollbackPreviewTest(ToolCase):
    def test_shows_what_would_be_restored(self) -> None:
        result = self.call("preview_rollback", job_id=self.pan_job())
        self.assertEqual((True, False, 1), (result["available"], result["can_roll_back"], result["would_change"]))
        self.assertEqual([{"track_id": self.track(), "field": "pan", "live_now": .25, "restore_to": 0.0}], result["would_restore"])

    def test_deleting_tracks_or_scenes_is_spelled_out(self) -> None:
        for kind, created, noun in (("rollback_split_drum_track", {"created_tracks": [{"name": SECRET}] * 3}, "tracks"),
                                    ("rollback_session_scene_map", {"created_scenes": [{"name": SECRET}] * 3}, "scenes"),
                                    ("rollback_song_sketch_template", {"created_track_ids": ["a", "b", "c"]}, "tracks")):
            job_id = self.pan_job(**created)
            job = production._read(production.ROOT / "jobs" / (job_id + ".json"))
            path = production.ROOT / "snapshots" / (job["snapshot_id"] + ".json")
            production._write(path, {**production._read(path), "inverse_actions": [{"type": kind}]})
            dry = {"total": 1, "removable_count": 1, "would_remove": [], "skipped": []}
            with patch.object(production, "rollback", lambda payload: dry):
                result = self.call("preview_rollback", job_id=job_id)
            self.assertEqual({"kind": noun, "count": 3}, result["would_delete"])
            self.assertNotIn("would_restore", result)

    def test_refuses_after_another_edit_or_in_another_set(self) -> None:
        job_id = self.pan_job()
        self.state["production"]["revision"] = "edited"
        self.assertEqual((False, ["undo_unsafe"]), tuple(self.call("preview_rollback", job_id=job_id)[k] for k in ("available", "blocked_by")))
        self.state["production"]["set_path"] = "/%s/other vibelton-working-copy.als" % SECRET
        self.assertEqual(["other_set"], self.call("preview_rollback", job_id=job_id)["blocked_by"])


class LocalToolsTest(ToolCase):
    def test_theory_card(self) -> None:
        card = self.call("theory_card", root="A", mode="minor", vibe="dark")
        self.assertEqual(("A minor", ["A", "B", "C", "D", "E", "F", "G"]), (card["key"], card["notes"]))
        self.assertTrue(card["recommended_progression"]["chords"])

    def test_local_plan_is_deterministic_and_hides_names_from_the_open_set(self) -> None:
        for brief in ("Set tempo to 124 BPM and start playback.", "Finish my existing Session View loops into a house arrangement.",
                      "Humanize the drums and add ghost notes."):
            first = self.call("plan_local", brief=brief)
            self.assertEqual(first, self.call("plan_local", brief=brief))
            self.assertEqual((False, False, False), (first["cloud_call"], first["sent_to_live"], first["can_apply"]))
            self.assertGreater(first["step_count"], 0)
        self.refuse("empty_brief", "plan_local", brief="   ")

    def test_local_plan_never_calls_the_paid_planner(self) -> None:
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}), \
             patch("vibelton.planner.openai_plan", side_effect=AssertionError("cloud call")), \
             patch("urllib.request.urlopen", side_effect=AssertionError("network call")):
            self.assertIs(False, self.call("plan_local", brief="Write a dark bass line in F minor")["cloud_call"])

    def test_compile_reports_timing_and_locks(self) -> None:
        document = composition.default_document()
        document["title"] = SECRET
        for section in document["sections"]:
            section["name"] = SECRET
        saved = composition_service.save({"base_revision": 0, "composition": document})
        locked = copy.deepcopy(saved["composition"])
        role = locked["sections"][0]["active_parts"][0]
        locked["sections"][0]["parts"][role]["locked"] = True
        saved = composition_service.save({"base_revision": 1, "composition": locked})
        result = self.call("composition_compile", revision=2)
        self.assertEqual(saved["compiled"]["total_beats"], result["total_beats"])
        self.assertEqual([role], result["sections"][0]["locked_parts"])
        one = self.call("composition_compile", revision=2, section_id=result["sections"][0]["section_id"])
        self.assertEqual(1, len(one["sections"]))
        self.refuse("revision_not_found", "composition_compile", revision=99)
        self.refuse("section_not_found", "composition_compile", revision=2, section_id="nope")


class InputTest(ToolCase):
    def test_bad_input_is_refused_without_echoing_it(self) -> None:
        tempo = {"type": "set_tempo", "bpm": 120}
        for name, arguments in (
            ("live_status", {SECRET: 1}), ("theory_card", {"root": "H", "mode": "minor"}), ("theory_card", {"root": "A"}),
            ("theory_card", {"root": "A", "mode": SECRET}), ("theory_card", {"root": "A\n", "mode": "minor"}), ("plan_local", {"brief": "x" * 1001}),
            ("composition_compile", {"revision": True}), ("composition_compile", {"revision": 0}), ("job_status", {"job_id": "../" + SECRET}),
            ("preview_batch", {"snapshot_id": "s", "actions": []}), ("preview_batch", {"snapshot_id": "s", "actions": [tempo] * 17}),
            ("preview_batch", {"snapshot_id": "s", "actions": [{"type": "add_device"}]}),
            ("preview_batch", {"snapshot_id": "s", "actions": [{**tempo, "bpm": 500}]}),
            ("preview_batch", {"snapshot_id": "s", "actions": [{**tempo, "bpm": float("nan")}]}),
            ("preview_batch", {"snapshot_id": "s", "actions": [{**tempo, "approved": True}]})):
            self.refuse("invalid_input", name, **arguments)


class ProtocolTest(unittest.TestCase):
    """The real process, over real pipes, in a throwaway home."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        folder = self.home / ".vibelton"
        folder.mkdir()
        (folder / "state.json").write_text(json.dumps(live_state()), encoding="utf-8")
        for name in ("commands.jsonl", "events.jsonl"):
            (folder / name).write_text("", encoding="utf-8")

    def talk(self, *messages, code: str | None = None) -> list[dict]:
        command = [sys.executable, "-c", code] if code else [sys.executable, str(ROOT / "scripts" / "vibelton_mcp.py")]
        text = "".join((m if isinstance(m, str) else json.dumps(m)) + "\n" for m in messages)
        done = subprocess.run(command, input=text, capture_output=True, text=True, timeout=60, cwd=self.home,
                              env={"HOME": str(self.home), "PATH": os.environ.get("PATH", ""), "OPENAI_API_KEY": "test-key"})
        self.assertEqual(0, done.returncode, done.stderr)
        return [json.loads(line) for line in done.stdout.splitlines()]

    @staticmethod
    def request(number, method, **params) -> dict:
        return {"jsonrpc": "2.0", "id": number, "method": method, "params": params}

    def test_current_protocol(self) -> None:
        files = lambda: {str(p): p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        before = files()
        calls = [self.request(i, "tools/call", **MODERN, name=n, arguments=a) for i, (n, a) in enumerate((
            ("live_status", {}), ("theory_card", {"root": "C", "mode": "major"}), ("plan_local", {"brief": "Create house drums for 4 bars."}),
            ("composition_compile", {"revision": 1}), ("preview_batch", {"snapshot_id": "s", "actions": [{"type": "set_tempo", "bpm": 120}]}),
            ("job_status", {"job_id": "x"}), ("preview_rollback", {"job_id": "x"})), 10)]
        replies = self.talk(self.request("d", "server/discover", **MODERN), {"jsonrpc": "2.0", "method": "notifications/cancelled"},
                            self.request(2, "tools/list", **MODERN), *calls)
        self.assertEqual(before, files())
        self.assertEqual(["d", 2, *range(10, 17)], [r["id"] for r in replies])
        self.assertIn("2026-07-28", replies[0]["result"]["supportedVersions"])
        self.assertEqual(TOOLS, [t["name"] for t in replies[1]["result"]["tools"]])
        for reply in replies:
            self.assertEqual("complete", reply["result"]["resultType"])
            self.assertEqual("vibelton", reply["result"]["_meta"][META + "serverInfo"]["name"])
        self.assertEqual([False, False, False, True, True, True, True], [r["result"]["isError"] for r in replies[2:]])
        self.assertNotIn(SECRET, json.dumps(replies))

    def test_handshake_clients(self) -> None:
        for asked, given in (("2025-06-18", "2025-06-18"), ("2024-01-01", "2025-11-25")):
            replies = self.talk(self.request(1, "initialize", protocolVersion=asked, capabilities={}, clientInfo={"name": "x", "version": "1"}),
                                {"jsonrpc": "2.0", "method": "notifications/initialized"}, self.request(2, "ping"),
                                self.request(3, "tools/list"), self.request(4, "tools/call", name="live_status", arguments={}))
            self.assertEqual([1, 2, 3, 4], [r["id"] for r in replies])
            self.assertEqual(given, replies[0]["result"]["protocolVersion"])
            self.assertEqual({}, replies[1]["result"])
            self.assertEqual(len(TOOLS), len(replies[2]["result"]["tools"]))
            self.assertEqual("connected", replies[3]["result"]["structuredContent"]["live"])

    def test_errors(self) -> None:
        version = {"_meta": {META + "protocolVersion": "1900-01-01", META + "clientCapabilities": {}}}
        replies = self.talk("not json", "[]", self.request(1, "tools/list"), self.request(2, "tools/list", **version),
                            self.request(3, "resources/list", **MODERN), self.request(4, "tools/call", **MODERN, name="request_rollback", arguments={}),
                            "x" * 1_000_100, self.request(5, "tools/list", **MODERN))
        self.assertEqual([-32700, -32600, -32602, -32022, -32601, -32602, -32600, None], [r.get("error", {}).get("code") for r in replies])

    def test_the_process_cannot_write_queue_or_call_the_cloud(self) -> None:
        code = """
import json, sys
sys.dont_write_bytecode = True
sys.path.insert(0, %r)
from vibelton import composition_service, mcp_requests, mcp_tools, planner, production, queue, samples
mcp_tools.seal()
for call in (lambda: queue.enqueue([]), lambda: queue.write_event('x', 'x'), lambda: production._write(None, 1),
             lambda: production._append_operation('x', 'x', {}), lambda: composition_service.write(None, 1), lambda: samples.write(None, 1),
             lambda: planner.plan('x'), lambda: planner.openai_plan('x'),
             lambda: mcp_requests.begin_hold({}), lambda: mcp_requests.approve({}), lambda: mcp_requests.reject({})):
    try:
        call(); print(json.dumps('allowed'))
    except RuntimeError as exc:
        print(json.dumps(str(exc)))
""" % str(ROOT)
        self.assertEqual(["The MCP server cannot change Live or approve a change"] * 11, self.talk(code=code))

    def test_does_not_load_the_app_server_or_its_env_file(self) -> None:
        code = "import json, sys; sys.dont_write_bytecode = True; sys.path.insert(0, %r); import vibelton.mcp_server; " \
               "print(json.dumps('vibelton.server' in sys.modules))" % str(ROOT)
        self.assertEqual([False], self.talk(code=code))


if __name__ == "__main__":
    unittest.main()
