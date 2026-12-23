"""MCP writes: an assistant files a request, a person holds to approve it in Vibelton, Production applies it."""
from __future__ import annotations

import json
import time
import unittest
from unittest.mock import patch

from tests.test_mcp_server import MODERN, SECRET, ToolCase, live_state
from vibelton import mcp_requests, mcp_tools, production


def writable_state() -> dict:
    """The usual marked Set, with one Ableton device whose controls may be named and a bridge that can group undo."""
    state = live_state()
    state["capabilities"].append("parameter_undo_v1")
    device = state["production"]["tracks"][0]["devices"][0]
    rack = json.loads(json.dumps(device))
    device["class_name"] = "AutoFilter2"
    for parameter, name in zip(device["parameters"], ("Filter Freq", "Filter Type", "Dry/Wet")):
        parameter["name"] = name
    rack["class_name"] = "InstrumentGroupDevice"
    state["production"]["tracks"][0]["devices"].append(rack)
    return state


class WriteCase(ToolCase):
    def setUp(self) -> None:
        super().setUp()
        self.state = writable_state()
        self.now = time.time()
        self.clock = 100.0
        for target, name, value in ((mcp_requests, "_now", lambda: self.now), (mcp_requests, "_clock", lambda: self.clock),
                                    (mcp_requests, "_HOLDS", {}), (mcp_tools, "PREVIEWS", type(mcp_tools.PREVIEWS)())):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def pan(self, value=-.25, position=1) -> dict:
        return {"type": "set_track_mixer", "track_id": self.track(position), "pan": value}

    def control(self, value=.75, device=0, parameter=0) -> dict:
        return {"type": "set_device_parameter", "track_id": self.track(), "device_index": device, "parameter_index": parameter, "value": value}

    def ask(self, preview_id: str, key: str = "key-1") -> dict:
        """request_apply. It may add one request file and nothing else, and never queues or leaks."""
        before, sent = self.files(), len(self.sent)
        reply = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            **MODERN, "name": "request_apply", "arguments": {"preview_id": preview_id, "idempotency_key": key}}})
        after = self.files()
        self.assertEqual(before, {k: v for k, v in after.items() if k in before})
        self.new_files = [p for p in after if p not in before]
        self.assertTrue(all("/production/mcp-requests/requests/" in p for p in self.new_files), self.new_files)
        self.assertEqual(sent, len(self.sent), "request_apply queued a command")
        self.assertNotIn(SECRET, json.dumps(reply))
        self.failed = reply["result"]["isError"]
        return reply["result"]["structuredContent"]

    def request(self, *actions, key: str = "key-1") -> str:
        preview = self.preview(*(actions or (self.pan(), self.control())))
        self.assertEqual((True, []), (preview["can_apply"], preview["blocked_by"]), preview)
        return self.ask(preview["preview_id"], key)["request_id"]

    def card(self, request_id: str) -> dict:
        return next(r for r in mcp_requests.overview()["requests"] if r["id"] == request_id)

    def hold(self, request_id: str, seconds: float = mcp_requests.HOLD_SECONDS, digest: str | None = None) -> dict:
        digest = digest or self.card(request_id)["digest"]
        held = mcp_requests.begin_hold({"request_id": request_id, "digest": digest})
        self.clock += seconds
        return {"request_id": request_id, "digest": digest, "hold_id": held["hold_id"]}

    def approve(self, request_id: str) -> dict:
        return mcp_requests.approve(self.hold(request_id))

    def answer(self, job_id: str, status="Applied", **extra) -> None:
        """The bridge applies the job, then exports a newer reading of Live."""
        actions = self.sent[-1][0]["actions"]
        before = production._read(next((production.ROOT / "snapshots").glob("*.json")))["inverse_actions"]
        production._write(self.home / "queue" / "production-executions" / (job_id + ".json"), {
            "status": status, "finished_at": time.time() - 1, "completed_actions": len(actions), "before": before, "after": actions,
            "post_revision": "after", "undo_grouped": True, "no_change": False, **extra})
        track = self.state["production"]["tracks"][0]
        track["mixer"]["pan"], track["devices"][0]["parameters"][0]["value"] = -.25, .75
        self.state["production"]["revision"], self.state["updated_at"] = "after", time.time()


class PreviewTest(WriteCase):
    def blocked(self, *actions) -> list:
        preview = self.preview(*actions)
        self.assertIs(False, preview["can_apply"])
        self.assertEqual("preview_blocked", self.ask(preview["preview_id"])["error"]["code"])
        self.assertEqual([], self.new_files)
        return preview["blocked_by"]

    def test_only_pan_and_named_ableton_controls_can_be_requested(self) -> None:
        self.assertEqual(["change_type_not_enabled"], self.blocked({"type": "set_tempo", "bpm": 126}))
        self.assertEqual(["control_not_named"], self.blocked(self.control(device=1)))
        # One change that is not allowed blocks the whole batch.
        self.assertEqual(["change_type_not_enabled"], self.blocked(self.pan(), {"type": "set_tempo", "bpm": 126}))
        self.assertEqual(["invalid_changes"], self.blocked(self.pan(), self.control(5)))
        self.state["production"]["tracks"][0]["devices"][0]["parameters"][0]["name"] = " "
        self.assertEqual(["control_not_named"], self.blocked(self.control()))

    def test_no_reply_holds_an_internal_id(self) -> None:
        preview = self.preview(self.pan(), self.control())
        replies = [preview, self.ask(preview["preview_id"])]
        replies.append(self.call("job_status", job_id=replies[1]["request_id"]))
        for private in ("bass-id", "target_track_id", "_internal"):
            self.assertNotIn(private, json.dumps(replies))

    def test_the_set_and_the_bridge_must_qualify(self) -> None:
        self.state["capabilities"].remove("parameter_undo_v1")
        self.assertEqual(["single_undo_unavailable"], self.blocked(self.pan()))
        self.assertIs(False, self.call("live_status")["writes_enabled"])
        self.state = writable_state()
        self.assertIs(True, self.call("live_status")["writes_enabled"])
        self.state["production"]["set_path"] = "/%s.als" % SECRET
        self.assertEqual(["not_a_working_copy"], self.blocked(self.pan()))

    def test_a_batch_that_would_change_nothing_or_be_rounded_is_blocked(self) -> None:
        self.assertEqual(["nothing_to_change"], self.blocked(self.pan(0.0)))
        preview = self.preview(self.control(77.7, parameter=2))
        self.assertEqual(["value_live_cannot_hold"], preview["blocked_by"])
        nearest = preview["changes"][0]["nearest_value"]
        self.assertAlmostEqual(77.7, nearest, places=4)
        self.assertEqual([], self.preview(self.control(nearest, parameter=2))["blocked_by"])

    def test_a_preview_must_exist_and_be_recent(self) -> None:
        self.assertEqual("preview_not_found", self.ask("p_nope")["error"]["code"])
        preview = self.preview(self.pan())
        self.now += mcp_tools.PREVIEW_SECONDS + 1
        self.assertEqual("preview_not_found", self.ask(preview["preview_id"])["error"]["code"])

    def test_live_must_not_have_changed_since_the_preview(self) -> None:
        preview = self.preview(self.pan())
        self.state["production"]["revision"] = "edited"
        self.assertEqual("stale_snapshot", self.ask(preview["preview_id"])["error"]["code"])
        self.assertEqual([], self.new_files)


class RequestTest(WriteCase):
    def test_a_request_waits_and_queues_nothing(self) -> None:
        request_id = self.request()
        self.assertEqual(1, len(self.new_files))
        status = self.call("job_status", job_id=request_id)
        self.assertEqual("waiting_for_approval", status["result"])
        self.assertEqual([], self.sent)
        self.assertFalse((production.ROOT / "plans").exists())

    def test_the_same_key_returns_the_same_request_and_never_a_different_one(self) -> None:
        preview = self.preview(self.pan())["preview_id"]
        first = self.ask(preview)
        again = self.ask(preview)
        self.assertEqual((first["request_id"], []), (again["request_id"], self.new_files))
        self.assertEqual("idempotency_conflict", self.ask(self.preview(self.pan(.5))["preview_id"])["error"]["code"])
        job = self.approve(first["request_id"])
        # Even after the job is queued, a repeat reports it and sends nothing.
        self.assertEqual(job["job_id"], self.ask(preview)["job_id"])
        self.assertEqual(1, len(self.sent))

    def test_the_waiting_list_is_short(self) -> None:
        for number in range(mcp_requests.MAX_WAITING):
            self.request(self.pan(.01 * (number + 1)), key="key-%d" % number)
        preview = self.preview(self.pan(.9))
        self.assertEqual("too_many_waiting", self.ask(preview["preview_id"], "one-more")["error"]["code"])

    def test_the_card_shows_real_names_and_values_from_live(self) -> None:
        card = self.card(self.request())
        self.assertTrue(card["can_approve"])
        self.assertEqual(SECRET + " vibelton-working-copy.als", card["set_name"])
        self.assertEqual(["Pan track 1 “%s Bass” from centre to 25%% left" % SECRET,
                          "Set Filter Freq from 0.5 to 0.75 (range 0 to 1) on device 1 “%s”, track 1 “%s Bass”" % (SECRET, SECRET)], card["changes"])


class ApprovalTest(WriteCase):
    def refuse_approval(self, message: str, payload: dict) -> None:
        with self.assertRaisesRegex(ValueError, message):
            mcp_requests.approve(payload)
        self.assertEqual([], self.sent)

    def test_a_full_hold_sends_exactly_the_shown_batch_through_production(self) -> None:
        request_id = self.request()
        with patch.object(production, "execute", wraps=production.execute) as execute:
            result = self.approve(request_id)
        execute.assert_called_once()
        self.assertEqual(1, len(self.sent))
        action = self.sent[0][0]
        self.assertEqual(("production_apply", result["job_id"], "before"), (action["type"], action["job_id"], action["source_revision"]))
        self.assertEqual([{"type": "set_track_mixer", "target_track_id": "bass-id", "values": {"pan": -.25}},
                          {"type": "set_device_parameter", "target_track_id": "bass-id", "device_index": 0, "parameter_index": 0, "value": .75}],
                         action["actions"])
        self.assertEqual("queued", self.call("job_status", job_id=request_id)["result"])
        self.answer(result["job_id"])
        status = self.call("job_status", job_id=request_id)
        self.assertEqual(("verified", "one_undo", result["job_id"], request_id),
                         (status["result"], status["undo"], status["job_id"], status["request_id"]))
        self.assertIn("One Undo", self.card(request_id)["message"])

    def test_a_short_missing_reused_or_late_hold_does_nothing(self) -> None:
        request_id = self.request()
        self.refuse_approval("Hold the button", self.hold(request_id, mcp_requests.HOLD_SECONDS - .1))
        self.refuse_approval("Hold the button", self.hold(request_id, mcp_requests.HOLD_SECONDS + mcp_requests.HOLD_GRACE + 1))
        self.refuse_approval("Hold the button", {**self.hold(request_id), "hold_id": "made-up"})
        short = self.hold(request_id, .1)
        self.refuse_approval("Hold the button", short)
        self.clock += mcp_requests.HOLD_SECONDS
        self.refuse_approval("Hold the button", short)
        self.refuse_approval("must contain only", {"request_id": request_id, "digest": "x"})

    def test_a_hold_covers_one_request_only(self) -> None:
        first, second = self.request(key="a"), self.request(self.pan(.5), key="b")
        held = self.hold(first)
        self.refuse_approval("Hold the button", {**held, "request_id": second, "digest": self.card(second)["digest"]})

    def test_a_request_is_spent_once(self) -> None:
        request_id = self.request()
        payload, second = self.hold(request_id, 0), self.hold(request_id)
        mcp_requests.approve(payload)
        with self.assertRaisesRegex(ValueError, "already"):
            mcp_requests.approve(second)
        self.assertEqual(1, len(self.sent))

    def test_a_request_changed_on_disk_after_it_was_shown_is_refused(self) -> None:
        request_id = self.request()
        payload = self.hold(request_id)
        path = production.ROOT / "mcp-requests" / "requests" / (request_id + ".json")
        record = production._read(path)
        record["actions"][0]["values"]["pan"] = 1.0
        production._write(path, record)
        self.refuse_approval("changed after it was shown", payload)

    def test_a_forged_request_cannot_widen_the_scope(self) -> None:
        request_id = self.request()
        path = production.ROOT / "mcp-requests" / "requests" / (request_id + ".json")
        record = production._read(path)
        mixer = {"type": "set_track_mixer", "target_track_id": "bass-id"}
        rack = {"type": "set_device_parameter", "target_track_id": "bass-id", "device_index": 1, "parameter_index": 0, "value": .1}
        for actions in ([{**mixer, "values": {"volume": 1.0}}], [{**mixer, "values": {"pan": .1, "volume": 1.0}}], [rack], [],
                        [{"type": "probe_arrangement_locators"}], [{**rack, "device_index": 9}], [{**mixer, "values": {"pan": 7}}],
                        [{**mixer, "values": {"pan": .1}}, {**mixer, "values": {"pan": .2}}], [{**mixer, "values": {"pan": .1}}] * 17, [None]):
            production._write(path, {**record, "actions": actions})
            card = self.card(request_id)
            self.assertIs(False, card["can_approve"], actions)
            if actions == [{"type": "probe_arrangement_locators"}]:
                self.assertIn("Only track pan and device controls", card["reason"])
            with self.assertRaises(ValueError):
                mcp_requests.begin_hold({"request_id": request_id, "digest": card["digest"] or "x"})
        self.assertEqual([], self.sent)

    def test_a_forged_request_cannot_target_an_original_set(self) -> None:
        request_id = self.request()
        path = production.ROOT / "mcp-requests" / "requests" / (request_id + ".json")
        self.state["production"]["set_path"] = "/original.als"
        production._write(path, {**production._read(path), "set_path": "/original.als"})
        card = self.card(request_id)
        self.assertEqual((False, True), (card["can_approve"], "working copy" in card["reason"]))

    def test_two_app_processes_cannot_both_send_one_request(self) -> None:
        payload = self.hold(self.request())
        # The other process decides after this one has looked and before it commits.
        mcp_requests._create(mcp_requests._path("decisions", payload["request_id"]), {"state": "rejected", "decided_at": self.now})
        with patch.object(mcp_requests, "_decision", lambda _id: None):
            self.refuse_approval("already", payload)

    def test_everything_is_checked_again_at_approval(self) -> None:
        def edited(): self.state["production"]["revision"] = "edited"
        def restarted(): self.state["session_id"] = self.state["production"]["session_id"] = "new"
        def original(): self.state["production"]["set_path"] = "/original.als"
        def no_undo(): self.state["capabilities"].remove("parameter_undo_v1")
        def silent(): self.state["updated_at"] = 0
        def expired(): self.now += mcp_requests.REQUEST_SECONDS + 1
        for number, (change, message) in enumerate(((edited, "state changed"), (restarted, "state changed"), (original, "working copy|state changed"),
                                                    (no_undo, "single Undo"), (silent, "heartbeat"), (expired, "expired"))):
            with self.subTest(change.__name__):
                self.state = writable_state()
                payload = self.hold(self.request(key="k%d" % number))
                change()
                self.refuse_approval(message, payload)
                mcp_requests.reject({"request_id": payload["request_id"]})

    def test_an_edit_between_the_check_and_the_plan_stops_the_job(self) -> None:
        payload = self.hold(self.request())
        real = production.create_plan
        def create_plan(plan):
            self.state["production"]["revision"] = "edited"
            return real(plan)
        with patch.object(production, "create_plan", create_plan):
            self.refuse_approval("state changed", payload)
        self.assertEqual("not_sent", self.call("job_status", job_id=payload["request_id"])["result"])

    def test_a_queue_error_is_uncertain_and_never_resent(self) -> None:
        payload = self.hold(self.request())
        with patch.object(production.queue, "enqueue", side_effect=OSError("disk")), self.assertRaisesRegex(ValueError, "could not confirm"):
            mcp_requests.approve(payload)
        self.assertEqual("unknown", self.call("job_status", job_id=payload["request_id"])["result"])
        with self.assertRaisesRegex(ValueError, "already"):
            mcp_requests.begin_hold({k: payload[k] for k in ("request_id", "digest")})
        self.assertEqual([], self.sent)

    def test_reject_and_expiry_are_final(self) -> None:
        request_id = self.request(key="a")
        payload = self.hold(request_id)
        mcp_requests.reject({"request_id": request_id})
        self.refuse_approval("already", payload)
        self.assertEqual("rejected", self.call("job_status", job_id=request_id)["result"])
        request_id = self.request(key="b")
        self.now += mcp_requests.REQUEST_SECONDS + 1
        self.assertEqual("expired", self.call("job_status", job_id=request_id)["result"])
        self.assertNotIn(request_id, [r["id"] for r in mcp_requests.overview()["requests"]])

    def test_a_stale_request_says_so_to_both_sides(self) -> None:
        request_id = self.request()
        self.state["production"]["revision"] = "edited"
        self.assertEqual("stale", self.call("job_status", job_id=request_id)["result"])
        card = self.card(request_id)
        self.assertEqual((False, None), (card["can_approve"], card["digest"]))
        self.assertIn("changed", card["reason"])

    def test_outcomes_are_reported_honestly(self) -> None:
        for number, (status, extra, undo, words) in enumerate((
                ("Applied", {"undo_grouped": False, "no_change": True}, "nothing_changed", "already had these values"),
                ("Applied", {"undo_grouped": False}, "not_grouped", "more than this batch"),
                ("Partial failure", {"undo_grouped": False, "undo_step_open": True, "error": "x", "completed_actions": 1}, "not_grouped", "partly"),
                ("Failed", {"error": "Production mixer readback did not match", "before": [], "after": []}, None, "did not apply"))):
            with self.subTest(status=status, extra=extra):
                for folder in ("snapshots",):
                    for path in (production.ROOT / folder).glob("*.json"):
                        path.unlink()
                self.state = writable_state()
                request_id = self.request(key="k%d" % number)
                self.answer(self.approve(request_id)["job_id"], status, **extra)
                self.assertEqual(undo, self.call("job_status", job_id=request_id)["undo"])
                self.assertIn(words, self.card(request_id)["message"])

    def test_a_damaged_file_never_hides_or_blocks_another_request(self) -> None:
        good = self.request(key="good")
        folder = production.ROOT / "mcp-requests"
        record = production._read(folder / "requests" / (good + ".json"))
        deep = "[" * 200_000
        for number, change in enumerate(({"set_path": 7}, {"expires_at": float("inf")}, {"expires_at": None}, {"created_at": "x"}, {"session_id": None}, {"actions": "nonsense"},
                                         {"actions": [{"type": "set_track_mixer", "target_track_id": "bass-id", "values": {"pan": 10 ** 400}}]}, "", deep)):
            bad = str(mcp_requests.uuid.UUID(int=number + 1))
            path = folder / "requests" / (bad + ".json")
            path.write_text(change if isinstance(change, str) else json.dumps({**record, "id": bad, **change}), encoding="utf-8")
            with self.subTest(number=number):
                self.assertIs(True, self.card(good)["can_approve"])
                self.request(self.pan(.5), key="new-%d" % number)
                self.call("job_status", job_id=bad)
                with self.assertRaises(ValueError):
                    mcp_requests.begin_hold({"request_id": bad, "digest": "x"})
            path.unlink()
            mcp_requests.reject({"request_id": str(mcp_requests.uuid.uuid5(mcp_requests.KEYS, "new-%d" % number))})

    def test_an_unreadable_decision_counts_as_decided(self) -> None:
        good, spent = self.request(key="good"), self.request(self.pan(.5), key="spent")
        payload = self.hold(spent)
        path = production.ROOT / "mcp-requests" / "decisions" / (spent + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        for text in ("", "[]", '{"state": "approved"}', '{"state": "odd", "decided_at": 1}', '{"state": "rejected", "decided_at": "x"}'):
            with self.subTest(text=text):
                path.write_text(text, encoding="utf-8")
                self.assertIs(True, self.card(good)["can_approve"])
                self.assertEqual("unknown", self.call("job_status", job_id=spent)["result"])
                with self.assertRaisesRegex(ValueError, "already"):
                    mcp_requests.begin_hold({k: payload[k] for k in ("request_id", "digest")})

    def test_undo_advice_is_withdrawn_once_live_changes(self) -> None:
        request_id = self.request()
        self.answer(self.approve(request_id)["job_id"])
        self.assertIn("One Undo", self.card(request_id)["message"])
        self.state["production"]["revision"] = "undone"
        self.assertNotIn("One Undo", self.card(request_id)["message"])
        self.assertIn("changed since", self.card(request_id)["message"])
        self.assertEqual("live_changed_since", self.call("job_status", job_id=request_id)["undo"])

    def test_a_complete_batch_whose_undo_step_stuck_is_not_called_partly_applied(self) -> None:
        request_id = self.request()
        self.answer(self.approve(request_id)["job_id"], "Partial failure", undo_grouped=False, undo_step_open=True, error="did not close the undo step")
        self.assertIn("All the changes were made", self.card(request_id)["message"])
        self.assertEqual((2, 2), tuple(self.call("job_status", job_id=request_id)[k] for k in ("changes_completed", "changes_requested")))

    def test_a_small_change_is_never_shown_as_no_change(self) -> None:
        card = self.card(self.request(self.pan(.004), self.control(.5000004)))
        self.assertIn("from 0 to 0.004", card["changes"][0])
        self.assertIn("from 0.5 to 0.5000004", card["changes"][1])

    def test_an_unanswered_job_is_not_called_applied(self) -> None:
        request_id = self.request()
        self.approve(request_id)
        self.assertIn("Waiting for Live", self.card(request_id)["message"])

    def test_the_assistant_side_cannot_approve(self) -> None:
        names = ("begin_hold", "approve", "reject")
        with patch.multiple(mcp_requests, **{n: getattr(mcp_requests, n) for n in names}), \
             patch.multiple(production, _write=production._write, _append_operation=production._append_operation), \
             patch.multiple(production.queue, enqueue=None, write_event=None, ensure_queue=None), \
             patch.multiple("vibelton.planner", openai_plan=None, plan=None), \
             patch("vibelton.composition_service.write"), patch("vibelton.samples.write"):
            mcp_tools.seal()
            for name in names:
                with self.assertRaises(RuntimeError):
                    getattr(mcp_requests, name)({})
            self.request()    # asking still works in the sealed process


if __name__ == "__main__":
    unittest.main()
