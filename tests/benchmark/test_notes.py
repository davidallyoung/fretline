import json
import unittest

from fretline.benchmark.scoring.notes import pool, score
from fretline.tablature.fingering import assign


def event(time, pitch=64, **kwargs):
    return dict(start=time, end=time+.1, pitch=pitch, confidence=.95, **kwargs)


def evaluate(expected, played, **kwargs):
    case = dict(start=1, end=4, tuning=[40, 45, 50, 55, 59, 64], capo=0,
                complete=[[1, 4]], precision_ms=10)
    if expected is not None:
        case["notes"] = expected
    case.update(kwargs)
    tab = assign(played, case["tuning"], case["capo"], timed=True)
    return score(case, played, played, tab)


class TabBenchmark(unittest.TestCase):
    def test_repeated_pitch_merge_and_octave(self):
        result = evaluate([event(1), event(1.125), event(2)], [event(1), event(2, 76)])
        m = result["metrics"]
        self.assertEqual(m["notes_50ms_matched"], 1)
        self.assertEqual(m["notes_50ms_missing"], 2)
        self.assertEqual(m["notes_50ms_extra"], 1)
        self.assertEqual(m["attacks_50ms_matched"], 2)
        missed = [e for e in result["errors"] if e["view"] == "notes" and e["kind"] == "missing"]
        self.assertTrue(missed[0]["repeat"])
        self.assertEqual(missed[1]["observed"]["pitch"], 76)
        self.assertEqual(missed[1]["stage"], "detection")
        json.dumps(result, allow_nan=False)

    def test_tolerance_and_shift(self):
        result = evaluate([event(1), event(2)], [event(1.02), event(1.96)])
        m = result["metrics"]
        self.assertEqual([m[f"notes_{t}ms_matched"] for t in (10, 20, 50)], [0, 1, 2])
        self.assertAlmostEqual(m["notes_50ms_bias_ms"], -10)
        self.assertAlmostEqual(m["notes_50ms_median_ms"], 30)
        self.assertAlmostEqual(m["notes_50ms_p95_ms"], 39)
        self.assertEqual(result["errors"][0]["kind"], "shifted")

    def test_maximum_count_before_distance_and_one_to_one(self):
        m = evaluate([event(1.05), event(1.1)], [event(1), event(1.06)])["metrics"]
        self.assertEqual(m["notes_50ms_f1"], 1)
        self.assertEqual(m["notes_10ms_matched"], 1)

    def test_partial_and_uncertain(self):
        result = evaluate([event(1.2, uncertain=True), event(3)],
                          [event(1.2), event(1.8), event(2), event(2.5)],
                          complete=[[1, 2]], precision_ms=20)
        m = result["metrics"]
        self.assertIsNone(m.get("notes_10ms_f1"))
        self.assertEqual(m["excluded"], 1)
        self.assertEqual(m["notes_20ms_extra"], 1)
        self.assertEqual(m["notes_20ms_missing"], 1)
        partial = evaluate([event(1)], [event(1), event(2)], complete=[])["metrics"]
        self.assertIsNone(partial.get("notes_50ms_precision"))
        self.assertEqual(partial["notes_50ms_recall"], 1)

    def test_partial_matches_do_not_inflate_pooled_precision(self):
        a = evaluate([event(1)], [event(1), event(2)])
        b = evaluate([event(1), event(2)], [event(1)], complete=[])
        m = pool([a, b])["metrics"]
        self.assertEqual(m["notes_50ms_precision"], .5)
        self.assertAlmostEqual(m["notes_50ms_recall"], 2/3)
        self.assertAlmostEqual(m["notes_50ms_f1"], 2/3)

    def test_attack_only_rest_and_listening(self):
        m = evaluate(None, [event(2)], attacks=[dict(start=2)])["metrics"]
        self.assertEqual(m["attacks_50ms_f1"], 1)
        self.assertIsNone(m.get("notes_50ms_f1"))
        self.assertEqual(evaluate([], [event(2)])["metrics"]["notes_50ms_extra"], 1)
        self.assertFalse(evaluate(None, [event(2)])["errors"])

    def test_strum_repicks_and_legato(self):
        notes = [event(1), event(1.03, 59), event(1.125), event(1.25, 67, legato=True)]
        m = evaluate(notes, notes)["metrics"]
        self.assertEqual(m["notes_50ms_matched"], 4)
        self.assertEqual(m["attacks_50ms_matched"], 2)
        self.assertEqual(m["attacks_50ms_extra"], 0)

    def test_valid_alternate_and_invalid_shape(self):
        case = dict(notes=[event(1, 66)], tuning=[40, 45, 50, 55, 59, 64], capo=2,
                    complete=[[1, 2]], precision_ms=10)
        for string, fret in [(1, 0), (2, 5)]:
            tab = dict(groups=[dict(notes=[dict(event(1, 66), string=string, fret=fret)])], dropped=0)
            m = score(case, case["notes"], case["notes"], tab)["metrics"]
            self.assertEqual(m["unplayable"], 0)
            self.assertEqual(m["notes_50ms_f1"], 1)
        tab["groups"][0]["notes"].append(dict(event(1, 67), string=2, fret=6))
        self.assertEqual(score(case, [], [], tab)["metrics"]["unplayable"], 1)

    def test_stage_attribution(self):
        case = dict(notes=[event(1), event(2, 30)], tuning=[40, 45, 50, 55, 59, 64], capo=0,
                    complete=[[1, 3]], precision_ms=10)
        raw = [event(1.02), event(2, 30)]
        filtered = raw[1:]
        tab = assign(filtered, case["tuning"], timed=True)
        result = score(case, raw, filtered, tab)
        self.assertEqual(result["metrics"]["unplaced"], 1)
        self.assertEqual([(e["time"], e["stage"]) for e in result["errors"] if e["view"] == "notes"],
                         [(1, "filtering"), (2, "fingering")])

    def test_pool_weights_events_and_excludes_imprecise_cases(self):
        a = evaluate([event(1)], [event(1)])
        b = evaluate([event(1), event(2), event(3)], [event(1.04)], precision_ms=50)
        m = pool([a, b])["metrics"]
        self.assertEqual(m["notes_10ms_recall"], 1)
        self.assertEqual(m["notes_50ms_recall"], .5)
        self.assertAlmostEqual(m["notes_50ms_median_ms"], 20)
        self.assertEqual(m["notes_50ms_expected"], 4)
