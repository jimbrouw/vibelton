from __future__ import annotations

import unittest

from vibelton.music_theory import (
    chord_quality_from_intervals,
    chord_tones,
    circle_of_fifths,
    diatonic_chords,
    producer_theory_card,
    relative_key,
    rhythm_feel,
    scale_notes,
)
from vibelton.planner import local_plan


class MusicTheoryBrainTest(unittest.TestCase):
    def test_relative_keys_use_scale_degrees(self) -> None:
        self.assertEqual("A minor", relative_key("C", "major"))
        self.assertEqual("C major", relative_key("A", "minor"))

    def test_scale_and_diatonic_chords(self) -> None:
        self.assertEqual(("C", "D", "E", "F", "G", "A", "B"), scale_notes("C", "major"))
        chords = diatonic_chords("C", "major")
        self.assertEqual("C", chords[0]["chord"])
        self.assertEqual("Am", chords[5]["chord"])
        self.assertEqual("Bdim", chords[6]["chord"])

    # Every standard key signature, up to seven sharps or flats.
    MAJOR = {"C": "C D E F G A B", "G": "G A B C D E F#", "D": "D E F# G A B C#", "A": "A B C# D E F# G#", "E": "E F# G# A B C# D#",
             "B": "B C# D# E F# G# A#", "F#": "F# G# A# B C# D# E#", "C#": "C# D# E# F# G# A# B#", "F": "F G A Bb C D E",
             "Bb": "Bb C D Eb F G A", "Eb": "Eb F G Ab Bb C D", "Ab": "Ab Bb C Db Eb F G", "Db": "Db Eb F Gb Ab Bb C",
             "Gb": "Gb Ab Bb Cb Db Eb F", "Cb": "Cb Db Eb Fb Gb Ab Bb"}
    MINOR = {"A": "A B C D E F G", "E": "E F# G A B C D", "B": "B C# D E F# G A", "F#": "F# G# A B C# D E", "C#": "C# D# E F# G# A B",
             "G#": "G# A# B C# D# E F#", "D#": "D# E# F# G# A# B C#", "A#": "A# B# C# D# E# F# G#", "D": "D E F G A Bb C",
             "G": "G A Bb C D Eb F", "C": "C D Eb F G Ab Bb", "F": "F G Ab Bb C Db Eb", "Bb": "Bb C Db Eb F Gb Ab",
             "Eb": "Eb F Gb Ab Bb Cb Db", "Ab": "Ab Bb Cb Db Eb Fb Gb"}

    def test_every_key_is_spelled_with_its_own_signature(self) -> None:
        for mode, keys in (("major", self.MAJOR), ("minor", self.MINOR)):
            for root, notes in keys.items():
                with self.subTest(key="%s %s" % (root, mode)):
                    notes = tuple(notes.split())
                    card = producer_theory_card(root, mode)
                    self.assertEqual(notes, scale_notes(root, mode))
                    self.assertEqual(("%s %s" % (root, mode), notes), (card["key"], card["notes"]))
                    self.assertEqual(notes, tuple(chord["root"] for chord in card["diatonic_chords"]))
                    other = (notes[5] + " minor") if mode == "major" else (notes[2] + " major")
                    self.assertEqual(other, card["relative_key"])
                    self.assertTrue({c.rstrip("m") for c in card["recommended_progression"]["chords"]} <= set(notes))

    def test_f_sharp_minor_card_has_no_flats(self) -> None:
        card = producer_theory_card("F#", "minor", "dark")
        self.assertEqual(["F#m", "G#dim", "A", "Bm", "C#m", "D", "E"], [c["chord"] for c in card["diatonic_chords"]])
        self.assertNotRegex(" ".join([*card["notes"], *card["recommended_progression"]["chords"], card["relative_key"]]), "[A-G]b")

    def test_impractical_keys_use_their_usual_name(self) -> None:
        for asked, mode, key in (("G#", "major", "Ab"), ("D#", "major", "Eb"), ("A#", "major", "Bb"), ("Db", "minor", "C#"), ("Gb", "minor", "F#"),
                                 ("E#", "major", "F"), ("Fb", "major", "E"), ("B#", "minor", "C"), ("Cb", "minor", "B")):
            self.assertEqual("%s %s" % (key, mode), producer_theory_card(asked, mode)["key"])
        self.assertEqual("F# minor", producer_theory_card("f♯", "minor")["key"])

    def test_other_scales_and_chords_follow_the_root(self) -> None:
        self.assertEqual("F# G# A B C# D E#".split(), list(scale_notes("F#", "harmonic minor")))
        self.assertEqual("G A Bb C D E F".split(), list(scale_notes("G", "dorian")))
        self.assertEqual("F# A B C# E".split(), list(scale_notes("F#", "minor pentatonic")))
        self.assertEqual(("F#", "A", "C#"), chord_tones("F#", "minor"))
        self.assertEqual(("Eb", "G", "Bb", "Db"), chord_tones("Eb", "dominant seventh"))
        self.assertEqual(("B", "D#", "F#"), chord_tones("B", "major"))

    def test_chord_quality_and_tones(self) -> None:
        self.assertEqual("major", chord_quality_from_intervals((0, 4, 7)))
        self.assertEqual("minor", chord_quality_from_intervals((0, 3, 7)))
        self.assertEqual("diminished", chord_quality_from_intervals((0, 3, 6)))
        self.assertEqual(("A", "C", "E"), chord_tones("A", "minor"))

    def test_circle_memory_shortcut(self) -> None:
        circle = circle_of_fifths()
        self.assertEqual(("F", "C", "G", "D", "A", "E", "B"), circle["sharps"])
        self.assertEqual(("B", "E", "A", "D", "G", "C", "F"), circle["flats"])

    def test_rhythm_feels_are_actionable(self) -> None:
        upbeat = rhythm_feel("upbeat")
        self.assertIn(0.5, upbeat.primary_hits)
        self.assertEqual("upbeat", upbeat.name)

    def test_producer_card_contains_progression(self) -> None:
        card = producer_theory_card("A", "minor", "sentimental romantic")
        self.assertEqual("A minor", card["key"])
        self.assertEqual("C major", card["relative_key"])
        self.assertEqual(("i", "III", "VI", "iv"), card["recommended_progression"]["degrees"])

    def test_planner_returns_theory_payload_without_ableton_actions(self) -> None:
        plan = local_plan("Explain the music theory brain for C major and circle of fifths")
        self.assertEqual([], plan["actions"])
        self.assertIn("theory", plan)
        self.assertIn("Relative key: A minor", plan["reply"])


if __name__ == "__main__":
    unittest.main()
