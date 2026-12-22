"""Exercise chat commands through the Remote Script with in-memory Live objects."""

import copy
import importlib
import json
import sys
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch


def load_bridge():
    package_name = "_vibelton_chat_bridge_test"
    package = ModuleType(package_name)
    package.__path__ = [
        str(Path(__file__).resolve().parents[1] / "ableton_remote_script" / "Vibelton")
    ]
    control_surface = ModuleType("_Framework.ControlSurface")
    control_surface.ControlSurface = type("ControlSurface", (), {})
    with patch.dict(
        sys.modules,
        {
            package_name: package,
            "_Framework": ModuleType("_Framework"),
            "_Framework.ControlSurface": control_surface,
            "Live": ModuleType("Live"),
        },
    ):
        return importlib.import_module(f"{package_name}.Vibelton").Vibelton


ORIGINAL_NOTES = ((36, 0.0, 1.0, 100, False),)
NEW_NOTES = ((48, 0.5, 0.25, 90, False),)


class Clip:
    def __init__(self, name, length, notes=()):
        self.name = name
        self.length = length
        self.notes = notes
        self.is_midi_clip = True
        self.loop_start = 0.0
        self.loop_end = length
        self.looping = True

    def set_notes(self, notes):
        self.notes = notes


class Slot:
    def __init__(self, clip=None):
        self.clip = clip
        self.operations = []

    @property
    def has_clip(self):
        return self.clip is not None

    def delete_clip(self):
        self.operations.append("delete")
        self.clip = None

    def create_clip(self, length):
        self.operations.append("create")
        if self.has_clip:
            raise RuntimeError("Slot is occupied")
        self.clip = Clip("", length)


class Track:
    def __init__(self, name, clip=None):
        self.name = name
        self.mute = False
        self.has_midi_input = True
        self.clip_slots = [Slot(clip)]


class Song:
    def __init__(self, tracks):
        self.tracks = list(tracks)
        self.scenes = [object()]
        self.duplicate_track = Mock(side_effect=self._insert_copy)

    def _insert_copy(self, index):
        self.tracks.insert(index + 1, copy.deepcopy(self.tracks[index]))


def create_clip_action(track_name):
    return {
        "type": "create_midi_clip",
        "track_name": track_name,
        "scene_index": 0,
        "clip_name": "Variation",
        "length_beats": 4,
        "notes": [{"pitch": 48, "start": 0.5, "duration": 0.25, "velocity": 90}],
    }


class ChatBridgeSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge_class = load_bridge()

    def setUp(self):
        self.original_clip = Clip("Original phrase", 8, ORIGINAL_NOTES)
        self.original = Track("Bass", self.original_clip)
        self.neighbor = Track("Keys")
        self.song = Song([self.original, self.neighbor])
        # Skip the Live constructor and observe log events in memory.
        self.bridge = object.__new__(self.bridge_class)
        self.bridge.song = lambda: self.song
        self.bridge._log = Mock()

    def run_command(self, *actions):
        self.command_id = self._testMethodName
        self.bridge._handle_command(json.dumps({"id": self.command_id, "actions": actions}))

    def assert_failed_command(self, reason):
        events = [call.args for call in self.bridge._log.call_args_list]
        with self.subTest(check="no command completion"):
            self.assertFalse(any(event[0] == "command_complete" for event in events), events)
        with self.subTest(check="error with command ID and reason"):
            errors = [
                event[1]
                for event in events
                if event[0] == "error"
                and len(event) == 3
                and event[2].get("command_id") == self.command_id
            ]
            self.assertRegex(" ".join(errors).lower(), reason, events)

    def assert_completed_command(self):
        terminal_events = [
            call.args
            for call in self.bridge._log.call_args_list
            if call.args[0] in {"command_complete", "error", "unsupported"}
        ]
        self.assertEqual(["command_complete"], [event[0] for event in terminal_events])
        self.assertEqual(self.command_id, terminal_events[0][2].get("command_id"))

    def assert_original_clip_preserved(self):
        slot = self.original.clip_slots[0]
        self.assertEqual([], slot.operations)
        self.assertIs(slot.clip, self.original_clip)
        self.assertEqual(("Original phrase", 8, ORIGINAL_NOTES),
                         (slot.clip.name, slot.clip.length, slot.clip.notes))

    def assert_failed_duplicate(self):
        self.run_command(
            {"type": "duplicate_track", "track_name": "Bass"},
            {"type": "mute_track", "track_name": "Bass"},
        )
        self.song.duplicate_track.assert_called_once_with(0)
        with self.subTest(check="original and adjacent tracks"):
            self.assertEqual([self.original, self.neighbor], self.song.tracks)
            self.assertEqual((False, "Keys"), (self.original.mute, self.neighbor.name))
            self.assert_original_clip_preserved()
        self.assert_failed_command(r"duplicat|copy")

    def test_duplicate_exception_leaves_original_audible_and_fails_command(self):
        self.song.duplicate_track.side_effect = RuntimeError("Live refused to duplicate the track")
        self.assert_failed_duplicate()

    def test_duplicate_no_op_leaves_original_audible_and_fails_command(self):
        self.song.duplicate_track.side_effect = None
        self.song.duplicate_track.return_value = None
        self.assert_failed_duplicate()

    def test_unsupported_add_device_reports_failure_for_the_command(self):
        self.run_command(
            {"type": "add_device", "track_name": "Bass", "device_name": "Compressor"},
        )
        self.assert_failed_command(r"device|add_device")

    def test_create_midi_clip_refuses_an_occupied_slot(self):
        self.run_command(create_clip_action("Bass"))
        with self.subTest(check="occupied slot was untouched"):
            self.assert_original_clip_preserved()
        self.assert_failed_command(r"occup|already|empty|exist")

    def test_create_midi_clip_refuses_occupied_slot_with_same_name_tracks(self):
        other_bass = Track("Bass")
        self.song.tracks.append(other_bass)
        self.run_command(create_clip_action("Bass"))
        with self.subTest(check="both tracks' slots were untouched"):
            self.assert_original_clip_preserved()
            self.assertEqual([], other_bass.clip_slots[0].operations)
            self.assertIsNone(other_bass.clip_slots[0].clip)
        self.assert_failed_command(r"occup|already|empty|exist|ambig|multiple")

    def test_duplicate_on_its_own_creates_copy_and_leaves_original_audible(self):
        self.run_command({"type": "duplicate_track", "track_name": "Bass"})
        self.song.duplicate_track.assert_called_once_with(0)
        original, duplicate, neighbor = self.song.tracks
        self.assertIs(original, self.original)
        self.assertIs(neighbor, self.neighbor)
        self.assertEqual("Bass Copy", duplicate.name)
        self.assertFalse(original.mute)
        self.assertFalse(duplicate.mute)
        self.assertEqual(ORIGINAL_NOTES, duplicate.clip_slots[0].clip.notes)
        self.assert_original_clip_preserved()
        self.assert_completed_command()

    def test_duplicate_and_mute_allows_mutation_of_the_new_copy(self):
        self.run_command(
            {"type": "duplicate_track", "track_name": "Bass"},
            {"type": "mute_track", "track_name": "Bass"},
            create_clip_action("Bass Copy"),
        )
        self.song.duplicate_track.assert_called_once_with(0)
        original, duplicate, neighbor = self.song.tracks
        self.assertIs(original, self.original)
        self.assertIs(neighbor, self.neighbor)
        self.assertEqual("Bass Copy", duplicate.name)
        self.assertTrue(original.mute)
        self.assertFalse(duplicate.mute)
        self.assert_original_clip_preserved()
        clip = duplicate.clip_slots[0].clip
        self.assertIsNot(clip, self.original_clip)
        self.assertEqual(("Variation", 4, NEW_NOTES), (clip.name, clip.length, clip.notes))
        self.assert_completed_command()

    def test_create_midi_clip_writes_notes_into_an_empty_slot(self):
        self.run_command(create_clip_action("Keys"))
        slot = self.neighbor.clip_slots[0]
        self.assertEqual(["create"], slot.operations)
        self.assertEqual(("Variation", 4, NEW_NOTES), (slot.clip.name, slot.clip.length, slot.clip.notes))
        self.assert_original_clip_preserved()
        self.assert_completed_command()
