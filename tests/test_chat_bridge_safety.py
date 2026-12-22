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
        self.tempo = 120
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

    def test_mute_before_failed_duplicate_leaves_original_audible(self):
        self.song.duplicate_track.side_effect = RuntimeError("Live refused to duplicate the track")
        self.run_command(
            {"type": "mute_track", "track_name": "Bass"},
            {"type": "duplicate_track", "track_name": "Bass"},
        )
        self.song.duplicate_track.assert_called_once_with(0)
        self.assertEqual([self.original, self.neighbor], self.song.tracks)
        self.assertFalse(self.original.mute)
        self.assert_original_clip_preserved()
        self.assert_failed_command(r"live refused to duplicate")

    def test_duplicate_no_op_leaves_original_audible_and_fails_command(self):
        self.song.duplicate_track.side_effect = None
        self.song.duplicate_track.return_value = None
        self.assert_failed_duplicate()

    def test_duplicate_at_unexpected_position_does_not_rename_either_track(self):
        misplaced = Track("Misplaced duplicate")
        self.song.duplicate_track.side_effect = lambda index: self.song.tracks.append(misplaced)
        self.run_command(
            {"type": "duplicate_track", "track_name": "Bass"},
            {"type": "mute_track", "track_name": "Bass"},
        )
        self.assertEqual([self.original, self.neighbor, misplaced], self.song.tracks)
        self.assertEqual(("Keys", "Misplaced duplicate"), (self.neighbor.name, misplaced.name))
        self.assertFalse(self.original.mute)
        self.assert_original_clip_preserved()
        self.assert_failed_command(r"duplicat|position")

    def test_duplicate_rejects_case_insensitive_copy_name_collision(self):
        existing_copy_clip = Clip("User variation", 8, ORIGINAL_NOTES)
        existing_copy = Track("bASS cOPY", existing_copy_clip)
        self.song.tracks.append(existing_copy)
        self.run_command(
            {"type": "duplicate_track", "track_name": "Bass"},
            {"type": "mute_track", "track_name": "Bass"},
            create_clip_action("Bass Copy"),
        )
        self.song.duplicate_track.assert_not_called()
        self.assertEqual([self.original, self.neighbor, existing_copy], self.song.tracks)
        self.assertFalse(self.original.mute)
        self.assert_original_clip_preserved()
        self.assertEqual([], existing_copy.clip_slots[0].operations)
        self.assertIs(existing_copy_clip, existing_copy.clip_slots[0].clip)
        self.assert_failed_command(r"exists|collis")

    def test_duplicate_rejects_ambiguous_source_name(self):
        other_bass = Track("BASS")
        self.song.tracks.append(other_bass)
        self.run_command(
            {"type": "duplicate_track", "track_name": "Bass"},
            {"type": "mute_track", "track_name": "Bass"},
        )
        self.song.duplicate_track.assert_not_called()
        self.assertFalse(self.original.mute)
        self.assertFalse(other_bass.mute)
        self.assert_original_clip_preserved()
        self.assert_failed_command(r"ambig|multiple")

    def test_unsupported_add_device_reports_failure_for_the_command(self):
        self.run_command(
            {"type": "add_device", "track_name": "Bass", "device_name": "Compressor"},
        )
        self.assert_failed_command(r"device|add_device")

    def test_unsupported_add_device_fails_before_earlier_writes(self):
        self.run_command(
            {"type": "set_tempo", "bpm": 130},
            {"type": "add_device", "track_name": "Bass", "device_name": "Compressor"},
        )
        self.assertEqual(120, self.song.tempo)
        self.assert_failed_command(r"device|add_device")

    def test_unknown_action_reports_failure_before_earlier_writes(self):
        self.run_command(
            {"type": "set_tempo", "bpm": 130},
            {"type": "unknown_action"},
        )
        self.assertEqual(120, self.song.tempo)
        self.assert_failed_command(r"unknown_action")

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

    def test_duplicate_accepts_refreshed_wrappers_with_stable_live_identities(self):
        self.original._live_ptr = 100
        self.neighbor._live_ptr = 200

        def replace_wrappers_and_insert_copy(index):
            self.song.tracks = [copy.copy(track) for track in self.song.tracks]
            self.song._insert_copy(index)
            self.song.tracks[index + 1]._live_ptr = 300

        self.song.duplicate_track.side_effect = replace_wrappers_and_insert_copy
        self.run_command({"type": "duplicate_track", "track_name": "Bass"})

        self.song.duplicate_track.assert_called_once_with(0)
        self.assertEqual([(100, "Bass"), (300, "Bass Copy"), (200, "Keys")],
                         [(track._live_ptr, track.name) for track in self.song.tracks])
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

    def test_failed_note_write_on_duplicate_keeps_original_audible(self):
        with patch.object(Clip, "set_notes", side_effect=RuntimeError("Live rejected notes")):
            self.run_command(
                {"type": "duplicate_track", "track_name": "Bass"},
                {"type": "mute_track", "track_name": "Bass"},
                create_clip_action("Bass Copy"),
                {"type": "set_tempo", "bpm": 130},
            )
        self.song.duplicate_track.assert_called_once_with(0)
        self.assertFalse(self.original.mute)
        self.assert_original_clip_preserved()
        self.assertEqual(120, self.song.tempo)
        self.assert_failed_command(r"rejected notes")

    def test_fresh_duplicate_permission_does_not_carry_into_next_command(self):
        self.run_command({"type": "duplicate_track", "track_name": "Bass"})
        self.assert_completed_command()
        self.bridge._log.reset_mock()
        duplicate_slot = self.song.tracks[1].clip_slots[0]
        inherited_clip = duplicate_slot.clip

        self.run_command(create_clip_action("Bass Copy"))

        self.assertEqual([], duplicate_slot.operations)
        self.assertIs(inherited_clip, duplicate_slot.clip)
        self.assertEqual(ORIGINAL_NOTES, inherited_clip.notes)
        self.assert_original_clip_preserved()
        self.assert_failed_command(r"occup")

    def test_second_write_refuses_to_replace_the_generated_clip(self):
        second_clip = dict(create_clip_action("Bass Copy"), clip_name="Second variation")
        self.run_command(
            {"type": "duplicate_track", "track_name": "Bass"},
            {"type": "mute_track", "track_name": "Bass"},
            create_clip_action("Bass Copy"),
            second_clip,
        )
        duplicate_slot = self.song.tracks[1].clip_slots[0]
        self.assertEqual(["delete", "create"], duplicate_slot.operations)
        self.assertEqual("Variation", duplicate_slot.clip.name)
        self.assertFalse(self.original.mute)
        self.assert_original_clip_preserved()
        self.assert_failed_command(r"occup")

    def test_create_midi_clip_writes_notes_into_an_empty_slot(self):
        self.run_command(create_clip_action("Keys"))
        slot = self.neighbor.clip_slots[0]
        self.assertEqual(["create"], slot.operations)
        self.assertEqual(("Variation", 4, NEW_NOTES), (slot.clip.name, slot.clip.length, slot.clip.notes))
        self.assert_original_clip_preserved()
        self.assert_completed_command()
