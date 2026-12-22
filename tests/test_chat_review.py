"""Chat must draft, never queue: a message changes Live only after review and Apply."""

from __future__ import annotations

import ast
import http.client
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from vibelton import chat_review, queue, security

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "ableton_remote_script" / "Vibelton" / "Vibelton.py"
WORKING_COPY = "/Music/Song vibelton-working-copy.als"
INTERNAL_TYPES = ("production_apply", "composition_apply", "audio_import", "phase3b_arrangement_spike")
TEMPO = [{"type": "set_tempo", "bpm": 124}, {"type": "start_playback"}]


class ChatCase(unittest.TestCase):
    """A temp queue and a server on a free port. Nothing touches ~/.vibelton or a cloud provider."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        # Restores os.environ afterwards: importing server loads .env.local into it.
        env = patch.dict(os.environ, {"VIBELTON_HOME": tmp.name, "HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        from vibelton import midi_library, server
        self.server_module = server
        os.environ.pop("OPENAI_API_KEY", None)
        chat_review._DRAFTS.clear()

        for name, value in (("QUEUE_DIR", self.home), ("COMMANDS_FILE", self.home / "commands.jsonl"),
                            ("EVENTS_FILE", self.home / "events.jsonl"), ("STATE_FILE", self.home / "state.json")):
            self.patch_object(queue, name, value)
        # The local planner reads MIDI folders and keeps a cache under the real home unless told otherwise.
        self.patch_object(midi_library, "DEFAULT_MIDI_ROOTS", [])
        self.patch_object(midi_library, "CACHE_PATH", self.home / "midi_grooves.json")
        self.patch_object(security, "rate_limited", lambda *args, **kwargs: False)
        self.token = security.issue_token()

        self.enqueue = Mock(return_value={"id": "command-1"})
        self.patch_object(queue, "enqueue", self.enqueue)
        # server.py may import enqueue by name; catch that route too.
        self.patch_object(server, "enqueue", self.enqueue, create=True)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def patch_object(self, target, name, value, **kwargs):
        patcher = patch.object(target, name, value, **kwargs)
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, path, body, token=True):
        headers = {security.TOKEN_HEADER: self.token} if token else {}
        request = urllib.request.Request(self.base + path, method="POST", headers=headers,
                                         data=json.dumps(body).encode())
        with patch.object(self.server_module.Handler, "log_message", lambda *args: None):
            try:
                with urllib.request.urlopen(request, timeout=10) as response:
                    return response.status, json.loads(response.read())
            except urllib.error.HTTPError as exc:
                return exc.code, json.loads(exc.read())


    def live(self, *, session="session-1", revision="revision-1", set_path=WORKING_COPY, age=0.0, connected=True):
        state = {"connected": connected, "updated_at": time.time() - age, "session_id": session,
                 "capabilities": ["production_v1"],
                 "production": {"session_id": session, "revision": revision, "set_path": set_path}}
        (self.home / "state.json").write_text(json.dumps(state), encoding="utf-8")

    def chat(self, actions=TEMPO, reply="Queued 2 action(s) for Ableton Live."):
        planned = Mock(return_value={"reply": reply, "actions": actions})
        with patch.object(self.server_module, "plan", planned):
            status, body = self.post("/api/chat", {"message": "make it faster"})
        self.assertEqual(200, status, body)
        self.enqueue.assert_not_called()
        return body

    def apply(self, draft_id, confirmed=True, **extra):
        return self.post("/api/chat/apply", {"draft_id": draft_id, "working_copy_confirmed": confirmed, **extra})

    def assert_refused(self, result, text):
        status, body = result
        self.assertEqual(400, status, body)
        self.assertIn(text, body["error"])
        self.assertIn("title", body["explanation"])
        self.enqueue.assert_not_called()


class ChatDoesNotQueueTest(ChatCase):
    def test_planned_chat_message_does_not_call_enqueue(self):
        status, body = self.post("/api/chat", {"message": "Set tempo to 124 BPM and start playback."})
        self.assertEqual(200, status, body)
        self.enqueue.assert_not_called()
        self.assertFalse((self.home / "commands.jsonl").read_text() if (self.home / "commands.jsonl").exists() else "")
        self.assertNotIn("command", body)
        self.assertEqual(["set_tempo", "start_playback"], [a["type"] for a in body["draft"]["actions"]])

    def test_draft_records_what_was_reviewed(self):
        self.live()
        body = self.chat()
        draft = body["draft"]
        self.assertTrue(draft["can_apply"], draft)
        self.assertIsNone(draft["reason"])
        self.assertEqual(TEMPO, draft["actions"])
        self.assertEqual(["Set the tempo to 124 BPM", "Start playback"], draft["summaries"])
        self.assertEqual(("session-1", "revision-1"), (draft["session_id"], draft["source_revision"]))
        self.assertEqual("Song vibelton-working-copy.als", draft["set_name"])
        self.assertIn("events", body)

    def test_reply_never_claims_it_was_queued(self):
        self.live()
        self.assertEqual("Drafted 2 action(s) for Ableton Live.", self.chat()["reply"])
        fallback = self.chat(reply="OpenAI planning failed: x. I queued a local interpretation instead.")
        self.assertNotIn("queued", fallback["draft"]["reply"].lower())

    def test_reply_without_actions_makes_no_draft(self):
        self.live()
        body = self.chat(actions=[], reply="A minor has no sharps or flats.")
        self.assertIsNone(body["draft"])
        self.assertEqual("A minor has no sharps or flats.", body["reply"])
        self.assertFalse(chat_review._DRAFTS)


class ApplyTest(ChatCase):
    def test_apply_queues_the_stored_actions_exactly_once(self):
        self.live()
        draft = self.chat()["draft"]
        status, body = self.apply(draft["id"])
        self.assertEqual(200, status, body)
        self.assertEqual(("Queued", "command-1", 2), (body["status"], body["command_id"], body["action_count"]))
        self.enqueue.assert_called_once_with(TEMPO, source="chat")
        status, body = self.apply(draft["id"])
        self.assertEqual(400, status, body)
        self.assertIn("already been submitted", body["error"])
        self.assertEqual(1, self.enqueue.call_count)

    def test_concurrent_applies_queue_once(self):
        self.live()
        draft = self.chat()["draft"]

        def slow_enqueue(*args, **kwargs):
            time.sleep(0.2)
            return {"id": "command-1"}

        self.enqueue.side_effect = slow_enqueue
        start = threading.Barrier(5)
        statuses = []

        def press():
            start.wait()
            statuses.append(self.apply(draft["id"])[0])

        threads = [threading.Thread(target=press) for _ in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertEqual([200, 400, 400, 400, 400], sorted(statuses))
        self.assertEqual(1, self.enqueue.call_count)

    def test_enqueue_failure_is_uncertain_and_never_resent(self):
        self.live()
        draft = self.chat()["draft"]
        self.enqueue.side_effect = OSError("disk full")
        for _ in range(2):
            status, body = self.apply(draft["id"])
            self.assertEqual(400, status, body)
            self.assertIn("uncertain", body["error"])
            self.enqueue.side_effect = None
        self.assertEqual(1, self.enqueue.call_count)

    def test_confirmation_must_be_exactly_true(self):
        self.live()
        draft = self.chat()["draft"]
        for confirmed in (False, None, 1, "true"):
            self.assert_refused(self.apply(draft["id"], confirmed), "working copy")
        self.assert_refused(self.post("/api/chat/apply", {"draft_id": draft["id"]}), "only draft_id")

    def test_extra_keys_and_client_actions_are_refused(self):
        self.live()
        draft = self.chat()["draft"]
        for extra in ({"actions": [{"type": "stop_playback"}]}, {"force": True}):
            self.assert_refused(self.apply(draft["id"], **extra), "only draft_id")
        self.assert_refused(self.post("/api/chat/apply", []), "only draft_id")

    def test_unknown_draft(self):
        self.live()
        for draft_id in ("nope", None, ["x"]):
            self.assert_refused(self.apply(draft_id), "no longer available")

    def test_original_set_gets_a_proposal_that_cannot_apply(self):
        self.live(set_path="/Music/Song.als")
        draft = self.chat()["draft"]
        self.assertFalse(draft["can_apply"])
        self.assertIn("does not look like a working copy", draft["reason"])
        self.assertTrue(draft["reason"].endswith("Then send the message again."), draft["reason"])
        self.assertEqual(TEMPO, draft["actions"])
        self.assert_refused(self.apply(draft["id"]), "does not look like a working copy")

    def test_unsaved_set_gets_a_proposal_that_cannot_apply(self):
        self.live(set_path="")
        draft = self.chat()["draft"]
        self.assertFalse(draft["can_apply"])
        self.assertIn("unsaved", draft["reason"])
        self.assert_refused(self.apply(draft["id"]), "unsaved")

    def test_set_is_checked_again_at_apply(self):
        for set_path, text in (("/Music/Song.als", "does not look like a working copy"), ("", "unsaved")):
            self.live()
            draft = self.chat()["draft"]
            self.live(set_path=set_path)
            self.assert_refused(self.apply(draft["id"]), text)

    def test_changed_session_or_revision_is_refused(self):
        for change in ({"session": "session-2"}, {"revision": "revision-2"}):
            self.live()
            draft = self.chat()["draft"]
            self.live(**change)
            self.assert_refused(self.apply(draft["id"]), "state changed")

    def test_stale_or_disconnected_heartbeat_is_refused(self):
        for change in ({"age": 30.0}, {"connected": False}):
            self.live()
            draft = self.chat()["draft"]
            self.live(**change)
            self.assert_refused(self.apply(draft["id"]), "heartbeat is stale")

    def test_offline_chat_still_proposes(self):
        for change in ({"age": 30.0}, {"connected": False}):
            self.live(**change)
            body = self.chat()
            self.assertFalse(body["draft"]["can_apply"])
            self.assertIn("heartbeat is stale", body["draft"]["reason"])
            self.assertEqual(2, len(body["draft"]["summaries"]))

    def test_unreadable_live_state_still_proposes(self):
        (self.home / "state.json").write_text("[1]", encoding="utf-8")
        draft = chat_review.draft(TEMPO, "ok")
        self.assertFalse(draft["can_apply"])
        self.assertTrue(draft["reason"])

    def test_apply_needs_the_session_token(self):
        self.live()
        draft = self.chat()["draft"]
        status, _ = self.post("/api/chat/apply",
                              {"draft_id": draft["id"], "working_copy_confirmed": True}, token=False)
        self.assertEqual(403, status)
        self.enqueue.assert_not_called()

    def test_apply_has_the_small_body_limit(self):
        # Declare a large body without sending it: the guard answers from the header alone.
        connection = http.client.HTTPConnection("127.0.0.1", int(self.base.rsplit(":", 1)[1]), timeout=10)
        self.addCleanup(connection.close)
        with patch.object(self.server_module.Handler, "log_message", lambda *args: None):
            connection.putrequest("POST", "/api/chat/apply")
            connection.putheader(security.TOKEN_HEADER, self.token)
            connection.putheader("Content-Length", str(security.SMALL_BODY_BYTES + 1))
            connection.endheaders()
            self.assertEqual(413, connection.getresponse().status)
        self.enqueue.assert_not_called()

    def test_draft_store_is_bounded(self):
        self.live()
        first = chat_review.draft(TEMPO, "ok")
        for _ in range(chat_review.MAX_DRAFTS):
            chat_review.draft(TEMPO, "ok")
        self.assertEqual(chat_review.MAX_DRAFTS, len(chat_review._DRAFTS))
        with self.assertRaisesRegex(ValueError, "no longer available"):
            chat_review.apply({"draft_id": first["id"], "working_copy_confirmed": True})

    def test_returned_record_cannot_change_what_is_queued(self):
        self.live()
        record = chat_review.draft([{"type": "set_tempo", "bpm": 124}], "ok")
        record["actions"][0]["type"] = "production_apply"
        chat_review.apply({"draft_id": record["id"], "working_copy_confirmed": True})
        self.enqueue.assert_called_once_with([{"type": "set_tempo", "bpm": 124}], source="chat")


class ActionTypeTest(ChatCase):
    def test_allow_list_is_the_bridge_list_without_internal_types(self):
        supported = None
        for node in ast.parse(BRIDGE.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "SUPPORTED_ACTIONS" for t in node.targets):
                supported = set(ast.literal_eval(node.value.args[0]))
        self.assertIsNotNone(supported)
        self.assertEqual(supported - set(INTERNAL_TYPES), set(chat_review.CHAT_ACTION_TYPES))

    def assert_unappliable(self, actions, text):
        self.live()
        draft = self.chat(actions=actions)["draft"]
        self.assertFalse(draft["can_apply"], actions)
        self.assertIn(text, draft["reason"])
        self.assertEqual(len(draft["actions"]), len(draft["summaries"]))
        self.assert_refused(self.apply(draft["id"]), text)

    def test_internal_types_cannot_be_smuggled_through_chat(self):
        for kind in INTERNAL_TYPES:
            self.assert_unappliable([{"type": "set_tempo", "bpm": 124}, {"type": kind}], kind)

    def test_add_device_makes_the_whole_proposal_unappliable(self):
        self.assert_unappliable([{"type": "set_tempo", "bpm": 124},
                                 {"type": "add_device", "track_name": "Bass", "device": "Reverb"}], "add_device")

    def test_malformed_planner_output_never_raises_or_applies(self):
        for actions in (["set_tempo"], [{}], [{"type": ["set_tempo"]}], [{"type": "set_tempo", "bpm": "fast"}],
                        [{"type": "set_tempo", "bpm": float("inf")}], [{"type": "mute_track"}],
                        [{"type": "create_midi_clip", "track_name": "Bass", "notes": 3}],
                        [{"type": "load_stock_instruments", "tracks": []}]):
            self.assert_unappliable(actions, "cannot read")
        self.live()
        self.assertFalse(self.chat(actions="set_tempo")["draft"]["can_apply"])

    def test_every_chat_type_has_a_one_line_summary(self):
        samples = {
            "set_tempo": {"bpm": 124}, "set_song_position": {"beat": 8}, "start_playback": {"beat": 0},
            "stop_playback": {}, "create_midi_track": {"name": "Bass\nLine"}, "create_audio_track": {},
            "create_scene": {"name": "Drop"}, "set_scene_name": {"scene_index": 1, "name": "Build"},
            "create_midi_clip": {"track_name": "Bass", "notes": []}, "duplicate_track": {"track_name": "Bass"},
            "mute_track": {"track_name": "Bass"}, "copy_session_to_arrangement": {"sections": [{}]},
            "load_stock_instruments": {"tracks": {"Bass": ["Operator"]}},
            "load_user_vst_instruments": {"tracks": {"Pad": ["Serum2"]}},
            "route_midi": {"source_track": "A", "target_track": "B"}, "rename_tracks_from_devices": {},
            "set_track_volume": {"track_name": "Bass", "db": -7}, "set_track_pan": {"track_name": "Bass", "pan": -0.25},
            "set_send": {"track_name": "Bass", "send_index": 1, "value": 0.4},
        }
        self.assertEqual(set(chat_review.CHAT_ACTION_TYPES), set(samples))
        self.live()
        draft = chat_review.draft([{"type": kind, **fields} for kind, fields in samples.items()], "ok")
        self.assertTrue(draft["can_apply"], draft["reason"])
        for line in draft["summaries"]:
            self.assertNotIn("\n", line)
        self.assertIn("Pan “Bass” to 25% left", draft["summaries"])
        self.assertIn("Set send 2 of “Bass” to 40%", draft["summaries"])

    def test_local_planner_proposals_can_be_applied(self):
        from vibelton.planner import plan
        self.live()
        for prompt in (
            "Set tempo to 124 BPM and start playback.",
            "Create house drums for 4 bars.",
            "Create an expanded 125 BPM house song sketch with warm chords and bouncy bass. "
            "Copy it to Arrangement View and start playback.",
            "Humanize the drums and add ghost notes.",
            "Finish my existing Session View loops into a house arrangement.",
            "Pan the bass left and set the volume to -8 db",
        ):
            planned = plan(prompt, vst_map={"pad": "Serum2"})
            draft = chat_review.draft(planned["actions"], planned["reply"])
            self.assertTrue(draft is None or draft["can_apply"], (prompt, draft and draft["reason"]))
        self.enqueue.assert_not_called()


if __name__ == "__main__":
    unittest.main()
