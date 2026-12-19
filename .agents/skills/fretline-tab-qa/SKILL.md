---
name: fretline-tab-qa
description: Diagnose Fretline guitar tab errors, wrong octaves, missing notes, impossible frets, and Follow cursor drift. Use when changing detection, fingering, key guidance, tab synthesis or playback.
---

# Fretline tab checks

Reproduce the reported passage with the same separator, part, channel, detector, filter, tuning and capo. Record timestamps in seconds from the decoded mix. Compare the same interval before and after changing one variable. If the target line is already missing from the stem, use the sibling `fretline-stem-review` skill.

## Locate the first mismatch

- Listen to Mix and Stem at the same position. For a single line inspect harmonic spacing when the lowest partial is weak. For chords check individual voices. A high in-scale percentage still permits a wrong octave, repeated tonic, or missing attacks. Treat the mix key as a diagnostic. Preserve chromatic runs and bends.
- Compare raw events from `fretline.transcription.detection.detect` with the events that survive the filter in `Track.make_tab`. Check the correct channel and mode. The app caches events by model, stem, channel and detector. For a detector change run a fresh process or call the detector directly. Inspect saved event reuse in `fretline.tracks.prepare_tracks`.
- For each placed note check `tuning[6 - string] + capo + fret == pitch`. Tuning is low to high. Check dropped notes below the capo-adjusted lowest string separately. Avoid octave folding to fit a preset. Multiple positions can produce the same pitch.
- Compare each note's own start time with the audible attack. Group time bundles strums for fingering. When evaluating Follow, measure the cursor against the media clock during playback, after seeking, at row changes and at different speeds. Check near the beginning and end to distinguish offset from drift. Compare Tab and Stem at the same passage. A synchronized cursor alone cannot validate detection or speaker latency.

## Repeatable checks

From the repository root with the project environment on Windows, run the relevant tests and the bundled probe as needed.

```powershell
uv run --no-sync python -m unittest tests.transcription.test_riff tests.transcription.test_chords tests.tablature.test_fingering tests.transcription.test_tonality tests.test_tracks
uv run --no-sync python .agents\skills\fretline-tab-qa\scripts\check_notes.py
```

The probe uses a generated monophonic phrase with independently known pitches and times. For a manually annotated passage, pass a JSON file containing `{"reference":[[1.0,45]],"observed":[[1.02,45]]}`. Each pair is seconds and sounding MIDI pitch. Include the same interval on both sides. Use `--tolerance-ms` to change the 50 ms onset window. It compares exact pitches one to one, including octave, and counts extra attacks. The probe does not score sustain, bend shape, or the quality of a mix.

For UI changes, inspect `tests/smoke.py` before running it. It changes the current app session and can run separation. Prefer a test server with isolated temporary state. Report which passages and configurations were actually verified and what remains uncertain. Keep personal recordings and annotations out of commits.
