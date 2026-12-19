import unittest

from fretline.tablature.fingering import assign


STANDARD = [40, 45, 50, 55, 59, 64]
CUSTOM = [37, 44, 47, 54, 59, 63]


def note(pitch, start=0.0, duration=0.2, confidence=0.9):
    return {"pitch": pitch, "start": start, "end": start + duration, "confidence": confidence}


class FingeringTests(unittest.TestCase):
    def test_lead_run_uses_fretted_notes_and_keeps_half_steps_on_one_string(self):
        pitches = [63, 64, 63, 60, 58, 55, 53, 48]
        notes = [note(p, i * .15, .14) for i, p in enumerate(pitches)]
        tab = assign(notes, STANDARD, timed=True, lead=True)
        played = [g["notes"][0] for g in tab["groups"]]
        self.assertEqual([(n["pitch"], n["start"], n["end"]) for n in played],
                         [(n["pitch"], n["start"], n["end"]) for n in notes])
        self.assertEqual(len({n["string"] for n in played[:3]}), 1)
        self.assertTrue(all(5 <= n["fret"] <= 12 for n in played))
        self.assertEqual(played[-1]["fret"], 8)

    def test_position_changes_follow_the_phrase_without_transposing(self):
        notes = [note(64, i / 10) for i in range(4)]
        tab = assign(notes, STANDARD, positions=[[.1, 18], [.2, 8], [.3, None]])
        self.assertEqual([g["notes"][0]["fret"] for g in tab["groups"]], [0, 19, 9, 0])
        self.assertEqual(tab["dropped"], 0)

    def test_position_is_relative_to_capo_and_allows_out_of_range_fallback(self):
        notes = [note(42), note(66, 1), note(88, 2)]
        tab = assign(notes, STANDARD, capo=2, positions=[[0, 8]])
        played = [g["notes"][0] for g in tab["groups"]]
        self.assertEqual([n["fret"] for n in played], [0, 9, 22])
        for n in played:
            self.assertEqual(STANDARD[6 - n["string"]] + 2 + n["fret"], n["pitch"])

    def test_retuning_does_not_fold_low_notes(self):
        notes = [note(37)]
        self.assertEqual(assign(notes, STANDARD), {"groups": [], "dropped": 1})
        self.assertEqual(assign(notes, CUSTOM), {
            "groups": [{"time": 0, "notes": [{"string": 6, "fret": 0, "pitch": 37}]}],
            "dropped": 0,
        })

    def test_capo_shifts_open_pitches_but_not_physical_fret_limit(self):
        result = assign([note(41), note(42), note(88), note(89)], STANDARD, capo=2)
        self.assertEqual(result["dropped"], 2)
        self.assertEqual(result["groups"][0]["notes"], [
            {"string": 1, "fret": 22, "pitch": 88},
            {"string": 6, "fret": 0, "pitch": 42},
        ])

    def test_open_e_major_strum(self):
        notes = [note(p, i * 0.005) for i, p in enumerate([40, 47, 52, 56, 59, 64])]
        result = assign(reversed(notes), STANDARD)
        self.assertEqual(result["dropped"], 0)
        self.assertEqual(len(result["groups"]), 1)
        chord = result["groups"][0]["notes"]
        self.assertEqual([p["string"] for p in chord], [1, 2, 3, 4, 5, 6])
        self.assertEqual([p["fret"] for p in chord], [0, 0, 1, 2, 2, 0])
        self.assertEqual(assign(notes, STANDARD, lead=True), result)
        self.assertEqual(assign(notes, STANDARD, positions=[[0, 12]]), result)

    def test_nearby_onsets_do_not_chain_into_one_chord(self):
        notes = [note(40), note(45, 0.03), note(50, 0.06)]
        result = assign(notes, STANDARD)
        self.assertEqual([g["time"] for g in result["groups"]], [0, 0.06])

    def test_sequence_prefers_nearby_frets_for_a_fast_run(self):
        groups = assign([note(71), note(77, 0.2)], STANDARD)["groups"]
        frets = [g["notes"][0]["fret"] for g in groups]
        self.assertLessEqual(abs(frets[0] - frets[1]), 2)

    def test_sustained_notes_and_repeated_attacks(self):
        groups = assign([note(64, duration=1), note(65, 0.15)], STANDARD)["groups"]
        self.assertNotEqual(groups[0]["notes"][0]["string"], groups[1]["notes"][0]["string"])
        repeated = assign([note(64, duration=1), note(64, 0.15)], STANDARD)["groups"]
        self.assertEqual(repeated[0]["notes"], repeated[1]["notes"])

    def test_impossible_chord_drops_weaker_pitch(self):
        # Both notes can only be played on the sixth string.
        result = assign([note(41, confidence=0.1), note(40)], STANDARD)
        self.assertEqual(result["dropped"], 1)
        self.assertEqual(result["groups"][0]["notes"][0]["pitch"], 40)

    def test_extreme_stretch_and_duplicate_pitch(self):
        result = assign([note(41), note(41), note(88)], STANDARD)
        self.assertEqual(result["dropped"], 2)
        self.assertEqual(len(result["groups"][0]["notes"]), 1)

    def test_empty_and_invalid_inputs(self):
        self.assertEqual(assign([], STANDARD), {"groups": [], "dropped": 0})
        with self.assertRaises(ValueError):
            assign([], STANDARD[:-1])
        with self.assertRaises(ValueError):
            assign([], STANDARD, capo=-1)


if __name__ == "__main__":
    unittest.main()
