"""CE-06: a command logs one terminal event, after every action and deferred job has reported."""
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests.test_chat_bridge_safety import load_bridge

# Every Production handler that reports through callbacks: kind, method, payload.
CALLBACK_JOBS = (
    ("session_apply", "_production_apply_session_scenes", ([], 0)),
    ("session_rollback", "_production_rollback_session_scenes", {}),
    ("drum_split", "_production_split_drum_track", (None, [])),
    ("drum_split_rollback", "_production_rollback_split_drum_track", {}),
    ("session_to_arrangement_apply", "_production_apply_session_to_arrangement_copies", ([], None)),
    ("session_to_arrangement_rollback", "_production_rollback_session_to_arrangement_copies", {}),
    ("arrangement_apply", "_production_apply_arrangement_copies", ([], [], [], True, 0.0)),
    ("arrangement_rollback", "_production_rollback_arrangement_copies", {}),
    ("locator_probe", "_production_probe_locators", None),
    ("template", "_production_apply_template", (None, None)),
    ("template_rollback", "_production_rollback_template", {}),
)


class CommandOutcomeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge_class = load_bridge()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = patch("os.path.expanduser", lambda path: path.replace("~", self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.reset()

    def reset(self):
        self.track = SimpleNamespace(name="Bass", mute=False, clip_slots=[])
        self.song = SimpleNamespace(tracks=[self.track], scenes=[], view=Mock(), start_playing=Mock(),
                                    stop_playing=Mock(), current_song_time=0.0)
        self.events, self.later = [], []
        self.bridge = object.__new__(self.bridge_class)
        self.bridge.song = lambda: self.song
        self.bridge._log = lambda kind, message, data=None: self.events.append((kind, message, data or {}))
        self.bridge.schedule_message = lambda _ticks, callback: self.later.append(callback)
        self.bridge.application = Mock()
        self.bridge._composition_session = "session"
        self.bridge._production_state = lambda: {"revision": "after"}
        self.bridge._pending_play_position = None
        self.bridge._pending_play_attempts = 0

    def send(self, *actions):
        self.bridge._handle_command(json.dumps({"id": "cmd", "actions": list(actions)}))

    def test_the_undo_capability_is_advertised_only_while_it_holds(self):
        state_file = Path(self.tmp.name) / "state.json"
        self.bridge._composition_state = lambda: {"composition_tracks": []}
        self.bridge._production_state = lambda: {"tracks": []}
        self.song.tracks = []
        end = Mock()
        bridge_module = self.bridge_class._write_state.__globals__
        with patch.dict(bridge_module, {"STATE_FILE": str(state_file)}):
            def advertised():
                self.bridge._write_state("connected")
                return "parameter_undo_v1" in json.loads(state_file.read_text())["capabilities"]
            self.assertFalse(advertised())    # a host without undo steps
            self.song.begin_undo_step, self.song.end_undo_step = Mock(), end
            self.assertTrue(advertised())
            end.assert_not_called()
            self.bridge._undo_step_stuck, end.side_effect = True, RuntimeError("no")
            self.assertFalse(advertised())
            end.side_effect = None            # the regular state export keeps trying, and recovers
            self.assertTrue(advertised())
            self.assertFalse(self.bridge._undo_step_stuck)

    def tick(self):
        """Run everything Live would run on later ticks."""
        while self.later:
            self.later.pop(0)()

    def terminal(self):
        return [kind for kind, _message, data in self.events
                if kind in ("command_complete", "error") and data.get("command_id") == "cmd"]

    def job(self, kind, payload):
        self.bridge._production_preflight = lambda _action: [(kind, payload)]
        return {"type": "production_apply", "job_id": str(uuid.uuid4())}

    def status(self, action):
        path = Path(self.tmp.name) / ".vibelton" / "production-executions" / (action["job_id"] + ".json")
        return json.loads(path.read_text())["status"]

    def test_callback_failure_is_an_error_for_every_job_kind(self):
        for kind, method, payload in CALLBACK_JOBS:
            with self.subTest(kind=kind):
                self.reset()
                setattr(self.bridge, method, lambda *args: args[-1](RuntimeError("Live refused")) or True)
                action = self.job(kind, payload)
                self.send(action)
                self.tick()
                self.assertIn(self.status(action), ("Failed", "Partial failure"))
                self.assertEqual(["error"], self.terminal())
                self.assertIn("Live refused", self.events[-1][1])

    def test_deferred_job_reports_nothing_until_live_has_finished(self):
        for succeeds, expected in ((True, "command_complete"), (False, "error")):
            for kind, method, payload in CALLBACK_JOBS:
                with self.subTest(kind=kind, succeeds=succeeds):
                    self.reset()

                    def handler(*args):
                        complete, failed = args[-2:]
                        self.later.append(complete if succeeds else lambda: failed(RuntimeError("late failure")))
                        return True

                    setattr(self.bridge, method, handler)
                    action = self.job(kind, payload)
                    self.send(action)
                    self.assertEqual([], self.terminal(), "reported before the job finished")
                    self.assertEqual("Queued", self.status(action))
                    self.tick()
                    self.assertEqual([expected], self.terminal())

    def test_a_raising_job_logs_one_error(self):
        action = self.job("pan", None)
        self.bridge._production_write_parameters = Mock(side_effect=RuntimeError("readback did not match"))
        self.send(action)
        self.tick()
        self.assertEqual(["error"], self.terminal())

    def test_instrument_load_failure_is_an_error_but_later_actions_still_run(self):
        for kind, finder in (("load_stock_instruments", "_find_browser_item"), ("load_user_vst_instruments", "_find_vst_browser_item")):
            with self.subTest(kind=kind):
                self.reset()
                self.bridge._find_browser_item = self.bridge._find_vst_browser_item = lambda _queries: None
                self.bridge._create_midi_clip = Mock()
                self.send({"type": kind, "tracks": {"Bass": ["Missing synth"]}},
                          {"type": "create_midi_clip", "track_name": "Bass"},
                          {"type": "mute_track", "track_name": "Bass"})
                self.bridge._create_midi_clip.assert_called_once()
                self.assertEqual(["error"], self.terminal())
                self.assertIn("Missing synth", self.events[-1][1])
                self.assertFalse(self.track.mute, "a source must stay audible when anything failed")

    def test_exhausted_midi_route_is_an_error(self):
        target = SimpleNamespace(name="Synth", mute=False, clip_slots=[], devices=[])
        self.track.available_output_routing_types = []
        self.song.tracks.append(target)
        self.send({"type": "route_midi", "source_track": "Bass", "target_track": "Synth"})
        self.assertEqual([], self.terminal())
        self.tick()
        self.assertEqual(["error"], self.terminal())

    def test_midi_route_that_lands_on_a_retry_completes_once(self):
        target = SimpleNamespace(name="Synth", mute=False, clip_slots=[], devices=[])
        self.track.available_output_routing_types = []
        self.song.tracks.append(target)
        self.send({"type": "route_midi", "source_track": "Bass", "target_track": "Synth"})
        self.track.available_output_routing_types = [SimpleNamespace(display_name="2-Synth")]
        self.tick()
        self.assertEqual(["command_complete"], self.terminal())

    def test_midi_route_whose_track_disappears_is_an_error(self):
        target = SimpleNamespace(name="Synth", mute=False, clip_slots=[], devices=[])
        self.track.available_output_routing_types = []
        self.song.tracks.append(target)
        self.send({"type": "route_midi", "source_track": "Bass", "target_track": "Synth"})
        self.song.tracks.remove(target)
        self.tick()
        self.assertEqual(["error"], self.terminal())

    def test_refused_playhead_move_is_an_error(self):
        class Stuck(SimpleNamespace):
            def __setattr__(self, name, value):
                if name == "current_song_time":
                    raise RuntimeError("cannot seek")
                super().__setattr__(name, value)

        self.song = Stuck(tracks=[], scenes=[])
        self.send({"type": "set_song_position", "beat": 64})
        self.assertEqual(["error"], self.terminal())

    def test_playback_reports_after_its_last_attempt(self):
        for fails, expected in ((False, "command_complete"), (True, "error")):
            with self.subTest(fails=fails):
                self.reset()
                if fails:
                    self.song.start_playing.side_effect = RuntimeError("no transport")
                self.send({"type": "start_playback", "beat": 8})
                self.assertEqual([], self.terminal())
                self.tick()
                self.assertEqual([expected], self.terminal())

    def test_arrangement_copy_that_copies_nothing_is_an_error(self):
        self.send({"type": "copy_session_to_arrangement", "sections": [{"scene_index": 0, "start_beat": 0}]})
        self.assertEqual(["error"], self.terminal())

    def test_plain_commands_still_complete_once_with_mutes_last(self):
        self.send({"type": "mute_track", "track_name": "Bass"}, {"type": "stop_playback"})
        self.assertEqual(["command_complete"], self.terminal())
        self.assertTrue(self.track.mute)


if __name__ == "__main__":
    unittest.main()
