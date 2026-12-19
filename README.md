# Fretline

Fretline is a free, open-source Windows app for learning guitar and analyzing music on your own computer. Isolate an instrument, slow down a passage, compare a six-string tab with the recording and practice with a synchronized metronome.

Start with [Fresh installation](#fresh-installation). After setup, double-click **Fretline.cmd** to open [the studio](http://127.0.0.1:7861/). The launcher reuses the server when it's running. A new server needs its terminal to stay open. Press Ctrl+C there to stop it.

## Copyright and responsible use

You are responsible for the music you load, process, export and share. Start with the original **Night Drive** demo or your own recordings of your own music. For other material, check that you have permission or another lawful basis for each use. A recording and its underlying composition can have different rights holders. Keep that in mind before sharing separated audio or guitar tabs.

Fretline processes audio locally and does not publish your files. Local processing and educational use do not automatically grant permission to copy or share a song. For YouTube imports, check [YouTube’s terms](https://www.youtube.com/static?template=terms) as well as the rights to the music. A public link alone does not authorize automated access or downloading.

## License

Fretline’s original code and documentation are available under the [MIT License](LICENSE). This license grants no rights to music you import. Third-party software and model weights have their own terms. Review the [third-party notices](THIRD_PARTY.md) before installation or redistribution.

## Try a track

1. A fresh installation opens **Night Drive**, a generated 16-second demo. MVSep Mega places the synthesized riff in **Keys**. Wait for its tab, click a fret to seek and use the speed menu to slow down playback.
2. Choose **Load song** or drop an MP3, WAV, FLAC or M4A into the page. For an authorized YouTube download, choose **YouTube**, paste a single video URL and click **Import audio**. The limits are 300 MB and ten minutes.
3. Choose a separator and click **Separate tracks**. Switch between models marked ✓ without rerunning them. Select an instrument to solo it. Each row displays its waveform scaled to its own peak and average level in dBFS. **Full mix** switches playback for comparison without changing the selected tab source. Use the WAV link to save both channels. Tabs are generated only on request for your song.
4. Choose a tuning preset or select **Custom** to set the open strings from low to high. Set a capo if needed.
5. Choose **Single line** for an isolated melody or **Chords** for simultaneous pitches. Left, Right and Lead start in Single line. Choose **Generate tab**. The tab reads high to low with fret numbers relative to the capo. Time markers are in seconds. A new tuning reuses the notes for the selected channel. Export TXT before changing songs or leaving the page. The export uses one column per attack group with timestamps by block.
6. If you still see stray notes, try **Balanced** (confidence ≥ 0.5) or **Strong only** (≥ 0.6). The filter can also hide quiet notes. Switch back to **All detections** for the original note candidates.

## Practice with the metronome

The player shows estimated BPM at original speed and the time signature before separation. Turn on **Metronome** and press Play to hear clicks on the detected beats. A higher click marks the start of each bar. The click follows playback speed and seeking across Mix, Stem and Tab. It stays out of the downloaded audio.

Adjust **Track volume** and **Click volume** independently during playback. Turn the track down to 0% to practice with just the click while the tab keeps moving. The speaker button mutes both without changing either slider. Click volume goes up to twice the default gain at 200%. Both settings carry over between songs until you reload the page, when they return to 80% for the track and 100% for the click.

Click the BPM and time signature to make corrections. Changing just the meter keeps the detected beat times. Changing the BPM or choosing **Set beat one** creates an evenly spaced click. To align it, pause and seek to a downbeat before opening the settings. **Use estimate** restores the detected timing. These settings reset when you open a song.

The analyzer looks for a pulse between 60 and 200 BPM and repeating accents in 3/4, 4/4, 5/4 or 7/4. It estimates one prevailing meter. Syncopation, tempo changes and compound rhythms can lead to half or double tempo or misplaced accents. An unclear meter gives unaccented clicks. If the pulse is unclear too, choose **Set BPM & meter** to enter it manually.

## Check the transcription

Turn on **Show notes** above the tab to see each detected pitch and octave below the strings. Select a note or fret to seek to its attack and see all positions for that pitch in your tuning. For example, E4 in standard tuning with no capo can be played on the open first string or at fret 5 on the second string. The positions are for one note at a time. Check that the rest of the chord still fits.

Dashed notes passed the note filter but have no assigned fret. You can still see them even when the whole part is out of range. **Tab** playback plays only the assigned frets. With **Show notes** on, **Export TXT** adds a time-ordered list of sounding notes, including unplaced ones, after the tab.

The estimated key comes from the full mix and stays fixed across stems, tuning changes and capo placements. **Key guide** lets you compare against another major or natural minor scale or turn the check off. The percentage counts displayed notes in that scale, including repeats. Gold underlines identify outside notes. The guide never shifts or discards pitches. Bends, passing notes, blues inflections and modulations can all fall outside the scale. Even 100% can hide the wrong rhythm, octave or melody.

Click a fret to seek to its detected attack. Switch **Stem**, **Tab** and **Mix** to compare at the same position. Tab synthesizes each sounding pitch from the displayed string, fret and capo. It approximates sustain, cuts off a string on its next attack and represents bends as steps. Follow uses the audio clock. The tab displays individual attack times even when a strum shares a column in the text export.

If notes fall below your lowest string, check the stem for octave errors and leakage before trying a lower tuning. For example, Drop C makes C2 and D2 playable. A playable arrangement does not establish the recording's original tuning.

## How it works

- YouTube import uses [yt-dlp](https://github.com/yt-dlp/yt-dlp) with [Node.js](https://github.com/yt-dlp/yt-dlp/wiki/EJS) on PATH. Regular, shortened, YouTube Music and Shorts links work. Playlist and timestamp parameters are ignored. Live streams and sign-in requests are unsupported. If a video is unavailable, use a local file. The import contacts YouTube, downloads audio into temporary storage, then uses the same local pipeline as uploads.

- FFmpeg via imageio-ffmpeg decodes to 44.1 kHz stereo WAV. New imports start with MVSep Mega. Switch to BS-RoFormer if an instrument is missing or another part leaks in.
- [MVSep Mega](https://github.com/ZFTurbo/Music-Source-Separation-Training/releases/tag/v1.0.21) checks 53 categories. It runs the encoder once per window and decodes up to four masks at a time. Use **Electric guitar** and **Acoustic guitar** for distinct estimates, or **Left**, **Center** and **Right** for the position within electric guitar. Other outputs can include lead and backing vocals, kick, snare, keyboards and strings. Estimates below both a song-wide power threshold and a short-term power threshold are omitted. Some outputs are quiet leakage or redundant, such as the same note in guitar and electric guitar. Do not sum the 53 categories to reconstruct a mix. Individual peaks above 0.98 are attenuated independently to prevent clipping.
- [BS-RoFormer SW](https://huggingface.co/Blakus/bs_roformer_sw_6stem) estimates six broad groups. The local implementation uses overlapping windows and a single gain for all six 24-bit WAVs to avoid clipping. This model also runs the lead and rhythm guitar analysis below.
- Each engine runs on the original mix. Switching models keeps their results separate. A matching part is selected whenever available.
- The [Dry Paint Dealer Undr lead/rhythm checkpoint](https://huggingface.co/listra92/MyModels/tree/main/misc) runs via [Mel-Band RoFormer](https://github.com/lucidrains/BS-RoFormer) on the guitar stem. The model estimates lead and the residual becomes rhythm. Three-second windows overlap by half and are crossfaded. The first run downloads about 321 MiB of additional weights, verified against a pinned checksum. If unavailable, the stereo position estimates and combined guitar are still usable.
- A separate frequency analysis weights each sound by channel level and phase. Left, center and right are alternative estimates from all guitars, not extra players to add to lead and rhythm. Mono recordings and positions without meaningful energy may yield fewer choices.
- Chords uses [Spotify Basic Pitch](https://github.com/spotify/basic-pitch) on CPU with overlapping ONNX windows. Single line combines the bundled torchcrepe full model with harmonic evidence every 10 ms. A sequence search balances changes of pitch against sustained notes and silence. The detector can jump between guitarists when both are loud. Events are cached separately for each detector, model, stem and channel.
- The key estimator aggregates spectral peaks into twelve pitch classes, normalizes each time slice and compares the full recording with major and minor profiles in each key. A close second is displayed for tentative estimates. Weak or ambiguous evidence may produce no estimate.
- A beam search groups near-simultaneous attacks and selects positions up to physical fret 24. It penalizes large stretches, hand movement and interrupted sustained notes. It reports notes it cannot place. Equivalent fingerings may differ from the player's actual positions.
- The score is a draft. Listen for missed attacks, extra notes, bends and overlapping parts. There is no guarantee of recovering individual studio takes. There is no technique labeling, beat quantization or in-app note editor yet. The text export can be edited externally.
- If a local saved song exists in `.session/current`, Fretline loads it on startup. Saved audio, separated stems and model weights are excluded from Git. New imports remain temporary.
- Audio is processed locally. Downloaded model weights live under `.models`. The server keeps decoded audio in `.session` while you work. Loading another song releases the previous track. Temporary files can remain after a forced shutdown. Closing a browser tab does not shut down the server. This is a single-user local development server.

## Fresh installation

**Before first launch**, review the [model terms](THIRD_PARTY.md#models). The server prepares the demo at startup and automatically downloads the MVSep Mega weights (about 1.37 GB) if needed, even when a saved song opens.

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) on 64-bit Windows (x86-64). Open PowerShell in this folder. The project pins Python 3.12 and locks its dependencies in `uv.lock`. The default setup uses PyTorch with CUDA 12.8 and requires several GB of disk space.

```powershell
uv sync --locked
.\Fretline.cmd
```

**CPU only** users can replace the sync command with `uv sync --locked --no-group cuda --group cpu`. Separation is much faster with a CUDA GPU. Both setups use the same launcher. It runs `uv run --no-sync python -m fretline` to keep the selected PyTorch build. Repeat your sync command after pulling dependency changes. For a server without automatic browser launch, run `uv run --no-sync python -m fretline.web.app`.

The Basic Pitch wheel supplies the ONNX model. The uv metadata override in `pyproject.toml` skips the wheel's Python dependencies, including TensorFlow. Fretline runs the model with ONNX Runtime.

Mega temporarily needs about 3.4 GB of disk space per three minutes of audio. Choosing BS-RoFormer downloads its weights (about 699 MB) and the lead model on first use. Once models are cached, local files work offline. For YouTube imports, install Node.js on PATH (tested with Node 26). To update the downloader, run `uv lock --upgrade-package yt-dlp`, then repeat your sync command.

## Project layout

| Location | Responsibility |
| --- | --- |
| [fretline/audio](fretline/audio) | Demo synthesis, YouTube import, decoding and waveform summaries |
| [fretline/separation](fretline/separation) | Separator selection, instrument models, guitar roles and stereo positions |
| [fretline/transcription](fretline/transcription) | Channel selection, melody and chord detectors, key estimation and beat tracking |
| [fretline/tablature](fretline/tablature) | Assigning detected notes to strings and frets |
| [fretline/tracks.py](fretline/tracks.py) | Track lifecycle, analysis jobs, cached notes and session restoration |
| [fretline/web](fretline/web) | Local Flask server, HTTP routes and background job scheduling |
| [static](static) | Browser interface, music theory helpers, waveforms, tab playback and export |
| [tests](tests) | Domain tests, cross-domain track tests and the browser smoke test |

[fretline/paths.py](fretline/paths.py) keeps `.models` and `.session` at the repository root. Both directories stay local across environment rebuilds.

## Checks

After syncing, run `uv run --no-sync python -m unittest discover -v` from this folder. For a single domain, use e.g. `uv run --no-sync python -m unittest discover -s tests/separation -v`.

Before every Codex commit, the [verification skill](.agents/skills/fretline-verify/SKILL.md) checks the staged snapshot and the specific behavior that changed. This repository instruction leaves your Git hooks alone.

Install Chrome and add `--group smoke` to your sync command to install Playwright. Stage the intended files and run `uv run --no-sync python -m tests.verify` from the repository root.

The verifier starts a private server on a free port. Chrome opens Night Drive with Mega, uploads it as a new song, separates tracks with BS-RoFormer, downloads a stereo guitar WAV, generates and exports a retuned tab, checks playback and returns to the demo. The first run needs the Mega, lead and BS-RoFormer weights. Use `--models PATH` to reuse an existing Fretline `.models` directory. Screenshots and the exported TXT stay in a new ignored `.session/verify-*` directory. Temporary audio and the checkout are removed on exit.

Use `uv run --no-sync python -m tests.verify --working-tree` to try changes before staging. The separate `uv run --no-sync python -m tests.smoke` command targets a running studio on port 7861 and can change its session.

For the initial experiments and alternative model choices see [RESEARCH.md](RESEARCH.md).

## Review Codex sessions locally

This repository uses [Entire](https://docs.entire.com/guides/sessions/overview) to link Codex sessions to commits. Checkpoints can include prompts, responses and tool output. They stay in this clone on a normal `git push`. The `Entire-Checkpoint` ID in the commit message goes with the commit. Avoid `git push --mirror` or explicitly pushing `refs/entire/` to the public remote.

For each new Windows clone, [install Entire](https://docs.entire.com/installation), open a fresh PowerShell in the repository and run `entire enable --agent codex --skip-push-sessions --telemetry=false --yes` to install the Git hooks. Restart Codex, review and trust the hooks from `.codex/hooks.json` in **Settings > Hooks** or `/hooks` in the CLI, then start a new session.

Use `entire status --detailed` to check capture and confirm automatic checkpoint pushing is disabled. Run `entire session list` to browse past work and `entire checkpoint explain <commit>` to inspect the session behind a commit made in this clone.
