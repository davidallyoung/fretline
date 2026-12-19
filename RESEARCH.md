# Guitar Tabber

**First experiment** — Pick a four-bar electric guitar part, separate the song with BS-RoFormer SW, and audition the stereo, left and right versions of the guitar stem. Select the clearest version and the guitar tuning. Compare a pitch-first transcription with Guitab E25 where standard tuning applies. Measure how many minutes it takes to correct the draft.

This document records the initial research. The [running prototype](README.md) uses six-stem Demucs, Basic Pitch and a tuning-aware fingering solver. The BS-RoFormer and Guitab alternatives below have not been benchmarked in this workspace.

## Electric guitar priorities

| Listening test | Passage to choose | What to check |
| --- | --- | --- |
| Hot Mulligan | Interlocking picked parts with open strings ringing | Can we follow one guitar and keep sustained notes on separate strings in the chosen tuning? |
| Pearl Jam | A lead phrase over a crunchy rhythm part | Count extra notes from the rhythm guitar and check whether bends turn into several attacks. |
| Midland | A short electric fill with double-stops over acoustic strumming | Can we keep both pitches of the double-stop while rejecting the strumming? Listen for any slide or steel line that overlaps the fill. |

**Tuning belongs in the first version.** In [Hot Mulligan's 2025 AMA](https://www.reddit.com/r/indieheads/comments/1nbu1e8/were_hot_mulligan_ask_us_anything/), Chris gave C♯ G♯ B F♯ B E♭ for “Island in the Sun” and said the band uses it widely. Offer this as an editable preset alongside standard and Drop D, with a per-part capo setting. Confirm the tuning for each song. The low C♯2 is MIDI 37, below standard E2 (40). Test that the detector retains it and the position solver offers the open sixth string. Changing the tuning after transcription should recalculate positions from sounding pitches.

**Model comparison.** Use the note-to-tab route below for alternate tunings, starting with Riley's guitar model and Basic Pitch. Keep pitch contours where available to help a player check bends. For standard tuning, also try Guitab for a quick GP5 and [TabCNN with GuitarProFX](https://robust-guitar-tabs.github.io/) for an electric-specific comparison. The authors released [12 annotated electric performances and weights](https://zenodo.org/records/11406378). Their frame-level tab F1 rose from 0.447 to 0.585 with GuitarProFX training. Compare on the same audio with the same metric before ranking models. The [ONNX port](https://huggingface.co/cstr/tabcnn-onnx) outputs per-string predictions through fret 19, so it needs note segmentation and cannot capture every high solo position.

**When stereo selection fails.** Two centered guitars may remain audible in both channels. Allow an isolated part to be imported from an optional service such as [MVSep Lead/Rhythm Guitar](https://mvsep.com/en/demo?algorithm_id=101). Keep processing local by default. A lead part can contain two pitches at once, so avoid a rule that keeps only the loudest note.

## Tools and tradeoffs

| Stage | First choice | When to change it |
| --- | --- | --- |
| Separate instruments | [audio-separator](https://github.com/nomadkaraoke/python-audio-separator) with [BS-Roformer-SW.ckpt](https://github.com/nomadkaraoke/python-audio-separator/blob/main/audio_separator/models.json). Its [configuration](https://huggingface.co/lainlives/audio-separator-models-old/blob/4acce01b0b8101d21814952c4cae4136c4c6ad81/BS-Roformer-SW.yaml) lists guitar, bass, drums, vocals, piano and other. | Compare with [Demucs htdemucs_6s](https://github.com/facebookresearch/demucs#readme) if guitar notes leak into other stems or the guitar output contains unrelated instruments. The original Demucs repository is archived and describes six-source separation as experimental. |
| Choose the part | Solo the guitar stem. Offer left, right and combined playback if the guitars are panned apart. Accept an existing stem to bypass separation. | If two guitars still overlap, try importing a lead or rhythm stem from [Moises](https://moises.ai/newsroom/product-announcements/new-guitar-separation-models/). This optional comparison involves uploading audio. |
| Transcribe and export | [Guitab E25](https://github.com/DanieleMorotti/guitab) estimates strings and frets, follows the beat, and writes GP5. It targets solo steel-string fingerstyle guitar in standard tuning with optional capo. | For alternate tunings, non-guitar stems or fine control of fingering, use the note-based route below. Guitab's [weights](https://huggingface.co/danmor/guitab) are CC BY-NC-SA 4.0. Its code is MIT. Check each model's terms separately before distribution or commercial use. |
| Review | Open GP5 in a tab editor. Loop the same bars of the stem and compare them with the score. | When repeated editing is the bottleneck, add a TypeScript interface with [alphaTab](https://alphatab.net/docs/introduction) for score rendering and playback. Implement editing and audio alignment in the app. |

Python gives us the upstream inference tools and an easy way to compare them. Start with a command-line wrapper and files between stages. Use separate Python 3.11 environments managed by uv so the separator and Guitab can use different PyTorch versions. On this Windows machine, uv and an RTX 3080 Ti with 12 GB VRAM are available. Python on PATH is 3.12. FFmpeg was absent from PATH during inspection. Install FFmpeg and verify CUDA in each environment before timing runs. Run one model at a time.

## Standard-tuning baseline on Windows

Use the [separator installation guide](https://pypi.org/project/audio-separator/) and [Guitab installation guide](https://github.com/DanieleMorotti/guitab#readme). The following PowerShell example assumes the respective environments are installed at the paths shown, the Guitab checkout is in `guitab`, and the excerpt is `clip.wav`. Expect model downloads on first use.

```powershell
$separator = ".\.venv-sep\Scripts\audio-separator.exe"
$transcriber = ".\guitab\.venv\Scripts\guitab.exe"
& $separator --list_models | Select-String -SimpleMatch "BS-Roformer-SW.ckpt"
& $separator .\clip.wav --model_filename BS-Roformer-SW.ckpt --output_format WAV --output_dir .\trial\stems
$guitar = @(Get-ChildItem -LiteralPath .\trial\stems -Filter "*Guitar*.wav")
if ($guitar.Count -ne 1) { throw "Check the stem names and select one guitar file." }
& $transcriber --audio $guitar[0].FullName --out_dir .\trial\tab
```

Keep the input and every WAV on the same timeline. Save the selected channel, original clip start, model versions, inference settings and output paths with each run. Reuse cached stems when changing transcription options. Check for missed chord tones with Guitab's `--music_lm` option. Compare against the default on the same clip.

## How to decide what works

Record a short riff, keep the guitar-only take, then mix in backing instruments. Write down the actual strings and frets. Repeat with a strummed chord progression, an overdriven part and two overlapping guitars. Add a representative passage from the music you actually want to learn.

1. **Test the isolated take.** If it already misses pitches, changing the separator cannot solve that problem. If pitches are right but the positions feel awkward, focus on fingering.
2. **Test the mix.** Compare both separators with the same transcriber. Listen for missing attacks, extra notes from other instruments and multiple guitar parts. For two guitars, score the intended part separately and log interference from the second player.
3. **Measure correction time.** Time how long it takes to turn each result into four playable bars. Compare with writing those bars by ear. Prefer the workflow with the lowest median editing time on the intended style. Record export failures, runtime and peak GPU memory too.
4. **Check accuracy where references exist.** Use [mir_eval](https://mir-eval.readthedocs.io/latest/api/transcription.html) for pitch and onset F1 with a 50 ms onset tolerance and offsets disabled. Separately count exact string/fret matches and playable alternatives. [GuitarSet](https://guitarset.weebly.com/) has acoustic recordings and aligned fingering and beat annotations. Use personal examples to cover electric guitar and mixed tracks.

| Clip | Stem source | Transcriber | Missed / extra notes | Fingering edits | Rhythm edits | Minutes to fix 4 bars |
| --- | --- | --- | --- | --- | --- | --- |
| Riff | Original guitar | E25 | | | | |
| Riff | BS-RoFormer SW | E25 | | | | |
| Riff | Demucs six-source | E25 | | | | |

The [Guitab results](https://github.com/DanieleMorotti/guitab#readme) illustrate why the distinction matters. On 25 clean direct-input electric guitar clips, E25 reports pitch F1 of 0.849 and string/fret F1 of 0.721. With clean and crunch amp processing, those scores drop to 0.788 and 0.652. The author did not test heavy distortion. These are project-reported results on guitar recordings, not predictions for separated commercial mixes.

## Note-to-tab route for alternate tunings

Use this route from the first prototype for alternate tunings. It can also arrange a bass, piano or vocal line for guitar.

1. **Detect notes.** Compare [Riley's guitar checkpoints](https://huggingface.co/xavriley/midi-transcription-models/tree/main) via [hf-midi-transcription](https://github.com/xavriley/hf_midi_transcription) with [Spotify Basic Pitch](https://github.com/spotify/basic-pitch). The latter handles polyphony and pitch bends across instruments. For Windows ONNX inference with the published [Basic Pitch dependencies](https://github.com/spotify/basic-pitch/blob/main/pyproject.toml), use a separate Python 3.10 environment. Store pitch, onset, end time and any available confidence and bend data in JSON. Export MIDI for inspection.
2. **Recover rhythm.** Run [Beat This!](https://github.com/CPJKU/beat_this) on the full mix while it still contains the drums. Use beat and downbeat times to place notes into bars. Keep raw timing alongside the notation. Allow manual first beat, tempo and meter corrections. Preserve the small timing differences of a strum.
3. **Find playable positions.** For each string, subtract its open MIDI pitch and the capo offset from the sounding MIDI note. Keep fret positions within the available range. In standard tuning E4 (64) can be the open high E, B string fret 5 or G string fret 9. Only the surrounding phrase tells us which is easiest. For alternate tunings change the open pitches. For other instruments offer octave shifts and flag unplayable notes.
4. **Choose a sequence.** Generate candidate chord shapes with one sounding note per string. Reserve strings for sustained notes. Use dynamic programming or beam search to minimize large hand shifts, awkward stretches and broken sustains across the phrase. Let the player lock a position and recalculate nearby notes. Flag impossible passages for review.
5. **Write editable tab.** Use [PyGuitarPro](https://pyguitarpro.readthedocs.io/en/stable/) to write GP5 with rests, durations and ties. Reopen it and check pitches and bar lengths. Defer automatic technique labels for slides, bends and hammer-ons until ordinary notes and rhythm are reliable.

Two research results inform this route. [Riley et al., Table 2](https://arxiv.org/html/2402.15258v1) report 86.9 onset F1 for their FL model and list 79.0 for Basic Pitch on GuitarSet. That comparison motivates testing the guitar model, with no guarantee of the same ranking on distorted stems. The [TART study, Table 5](https://arxiv.org/html/2609.11904v1) reports average string/fret F1 of 71.8 with reference notes and 54.08 with predicted notes across four benchmarks. This is why the app should let a player correct notes before recalculating positions.
