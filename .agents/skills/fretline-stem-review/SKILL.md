---
name: fretline-stem-review
description: Compare Fretline separation models and stereo guitar estimates for leakage, missing phrases, clipping and alignment. Use for instrument isolation failures or changes to stem generation.
---

# Fretline stem review

Use the same decoded mix and time interval for every candidate. Identify the target by an audible phrase and pick a contrasting section where it rests. Include dense overlap if the complaint involves multiple guitars. Keep audio and intermediate files local in ignored storage.

## Choose comparable outputs

Read `fretline/separation/pipeline.py` for the active model and part names. Match the user's selected track before drawing conclusions.

- `sw.py` and `demucs.py` in the same directory estimate broad instrument groups. `lead.py` estimates lead from the guitar output and uses a residual for rhythm.
- `mega.py` estimates more specific instruments. Inspect electric and acoustic separately. Some categories overlap, so summing every output will double-count sources. Check the activity filter when a part disappears.
- `spatial.py` estimates stereo positions. Compare Left, Center and Right to the parent guitar estimate. These positions may contain more than one player. A stereo channel selection is a different operation. Check mono compatibility and signal energy before expecting spatial isolation.

## Compare by ear and by measurement

Check the sample rate, frame count, channels, peak level and timing against the decoded mix before auditioning. Preserve original gains for measurements. Loudness-match audition copies on the same passage, avoid clipping and compare in alternating order. Waveform thumbnails are scaled independently. Record attack loss, sustained-note damage, residual vocals, drum transients and leakage during rests with timestamps. Use known isolated references for quantitative separation scores. Without references, describe what was audible and label energy ratios as proxies.

For tab quality compare the same detector, channel, tuning and filtering downstream. Use the sibling `fretline-tab-qa` skill for note errors. A quieter or thinner stem may also have lost the fundamental. Prefer the candidate that preserves the intended phrase.

Run `uv run --no-sync python -m unittest tests.separation.test_stems tests.separation.test_spatial tests.test_tracks` for relevant changes. These tests exercise routing and signal handling. Verify model quality on actual output separately. When benchmarking, distinguish cached results, model loading and fresh inference. Preserve the user's saved track and avoid starting a full model download just to inspect existing stems.
