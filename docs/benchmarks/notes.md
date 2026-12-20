# Reading tab errors

[All benchmarks](README.md)

Times are seconds on the decoded song clock. Label the **performed** attack in
`start`. Keep any score position in a separate field such as `score_start`.
Use sounding MIDI pitch, including the effect of the capo. For example, a
performance with two E4 picks and a later uncertain G4 can use this fragment.

```json
{
  "notes": [
    {"start": 12.137, "pitch": 64, "score_start": 12.125},
    {"start": 12.263, "pitch": 64, "score_start": 12.250},
    {"start": 12.780, "pitch": 67, "uncertain": true}
  ],
  "complete": [[12.0, 12.5]],
  "precision_ms": 20
}
```

With a single E4 placement at 12.140, note recall at 20 and 50 ms is ½. The
second E4 appears as a missing repeat at 12.263. An unlabelled note at 12.6
doesn't create an extra. The example has no 10 ms scores because the labels
only support 20 ms precision.

## Matching and coverage

- **Notes** require equal MIDI pitch and start times within the inclusive
  tolerance. An octave error costs a miss and an extra in a complete interval.
- **Attacks** ignore pitch when matching. Each strum counts once at its
  first onset. Group different pitches within 40 ms of that first onset.
  A repeated pitch always starts a new group. For reference notes marked
  `"legato": true`, score the pitch but omit the picked attack. Supply an
  explicit `attacks` array of `{"start": 12.137}` events to override derived
  reference attacks, including for rhythm-only passages. Explicit attacks
  are already grouped.
- Omit both arrays for listening-only passages. An empty `notes` array plus
  complete intervals labels silence. Mark uncertain events with
  `"uncertain": true`. They contribute to `excluded` instead of the reference
  count. Unmatched predictions within 50 ms of an uncertain reference
  are ignored. This also applies to attack predictions around legato labels.
- For each supported tolerance (10, 20, 50 ms), the assignment maximizes
  one-to-one matches, then minimizes their total absolute timing error.
  Label precision in milliseconds sets the smallest eligible tolerance.
  A prediction can never satisfy two references in the same view.

## Interpreting the numbers

Each view and tolerance has its own counts. Aggregate scores pool event
counts and matched offsets, so a long passage can dominate a short one.
Use the per-passage results to check for exceptions.

| Field | Meaning | Better |
| --- | --- | --- |
| `expected`, `matched`, `missing` | All certain labels, their matches and the remaining misses | Fewer misses at fixed coverage |
| `recall` | Matched / expected, including known notes outside complete intervals | Higher |
| `covered`, `covered_hits` | Labels in complete intervals and their matches | More hits at fixed coverage |
| `extra` | Unmatched predictions in complete intervals, inclusive start and exclusive end | Lower |
| `observed` | Covered hits + extras | Count for precision |
| `precision` | Covered hits / observed | Higher |
| `f1` | Twice covered hits / (covered + observed) | Higher |
| `bias_ms` | Mean observed minus expected time, positive for late attacks | Closer to zero |
| `median_ms`, `p95_ms` | Median and 95th percentile of absolute matched errors | Lower |
| `unplaced` | Filtered notes dropped by the fingering search across the excerpt | Lower |
| `unplayable` | Placement groups violating the shape checks below | Lower |

Zero denominators and empty timing samples yield null. Check recall when
reading timing. A detector can lower its median error by dropping hard notes.
Precision and F1 use only the intervals declared complete, so adding isolated
positive labels cannot inflate precision.

## Tracing a failure

Local errors describe misses and extras at 50 ms. A pair within 50 ms
but outside the tightest supported tolerance is marked `shifted`. For
misses, the nearest placement within 50 ms provides context when available.
Compare the expected event with raw detections, thresholded notes and
placed notes. The first stage without a match is reported as detection,
filtering or fingering. Extras point to the first stage containing that
event. In a separated route, a detection miss can originate upstream.
Check the direct route and listen to the isolated and extracted sources.

The playability check accepts alternate fingerings. Each group needs
distinct strings 1–6 and frets from 0 through 24 minus the capo. Each
open-string MIDI value plus capo plus relative fret must equal the
reported pitch. Fretted positions may span five frets, ignoring open
strings. This check cannot establish whether a player can transition
comfortably between consecutive chords.
