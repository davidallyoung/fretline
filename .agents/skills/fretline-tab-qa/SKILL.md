---
name: fretline-tab-qa
description: Diagnose Fretline guitar tab errors, wrong octaves, missing notes, impossible frets, and Follow cursor drift. Use when changing detection, fingering, key guidance, tab synthesis or playback.
---

# Fretline tab checks

Reproduce the reported passage with the same part, channel, detector, filter, tuning and capo. Record timestamps in seconds from the decoded mix. Compare the same interval before and after changing one variable. If the target line is already missing from the stem, use the sibling `fretline-stem-review` skill.

## Locate the first mismatch

- Listen to Mix and Stem at the same position. For a single line inspect harmonic spacing when the lowest partial is weak. For chords check individual voices. A high in-scale percentage still permits a wrong octave, repeated tonic, or missing attacks. Treat the mix key as a diagnostic. Preserve chromatic runs and bends.
- Compare raw events from `detection::detect` with the events that survive the filter in `tablature::make_tab`. Check the correct channel and mode. The app caches events by stem, channel and detector. For a detector change run a fresh process or call the detector directly. Inspect saved stem reuse in `Studio::start`.
- For each placed note check `tuning[6 - string] + capo + fret == pitch`. Tuning is low to high. Check dropped notes below the capo-adjusted lowest string separately. Avoid octave folding to fit a preset. Multiple positions can produce the same pitch.
- Compare each note's own start time with the audible attack. Group time bundles strums for fingering. When evaluating Follow, measure the cursor against the media clock during playback, after seeking, at row changes and at different speeds. Check near the beginning and end to distinguish offset from drift. Compare Tab and Stem at the same passage. A synchronized cursor alone cannot validate detection or speaker latency.

## Repeatable checks

From the repository root with the project environment on Windows, run the relevant tests and the bundled probe as needed.

```powershell
.\tests\Verify.ps1 -WorkingTree
cargo test --release --locked -- --include-ignored
```

The saved Repicks recording checks 24 known pitch and onset pairs within 50 ms for Chords and Single line. The passage suite checks 64 fingering cases.

For UI changes, inspect `tests/Studio/Smoke.cs` before running it. It changes the current app session and can run separation. Prefer a test server with isolated temporary state. Report which passages and configurations were actually verified and what remains uncertain. Keep personal recordings and annotations out of commits.
