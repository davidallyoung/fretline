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
3. Click **Separate tracks** to run MVSep Mega. Select an instrument to solo it. Each row displays its waveform scaled to its own peak and average level in dBFS. **Full mix** switches playback for comparison without changing the selected tab source. Use the WAV link to save both channels. Tabs are generated only on request for your song.
4. Choose a tuning preset or select **Custom** to set the open strings from low to high. Set a capo if needed.
5. Choose **Single line** for an isolated melody or **Chords** for simultaneous pitches. Left and Right start in Single line. Choose **Generate tab**. The tab reads high to low with fret numbers relative to the capo. Time markers are in seconds. A new tuning reuses the notes for the selected channel. Export TXT before changing songs or leaving the page. The export uses one column per attack group with timestamps by block.
6. If you still see stray notes, try **Balanced** (confidence ≥ 0.5) or **Strong only** (≥ 0.6). The filter can also hide quiet notes. Switch back to **All detections** for the original note candidates.

## Practice with the metronome

The player shows estimated BPM at original speed and the time signature before separation. Turn on **Metronome** and press Play to hear clicks on the detected beats. A higher click marks the start of each bar. The click follows playback speed and seeking across Mix, Stem and Tab. It stays out of the downloaded audio.

Adjust **Track volume** and **Click volume** independently during playback. Turn the track down to 0% to practice with just the click while the tab keeps moving. The speaker button mutes both without changing either slider. Click volume goes up to twice the default gain at 200%. Both settings carry over between songs until you reload the page, when they return to 80% for the track and 100% for the click.

Click the BPM and time signature to make corrections. Changing just the meter keeps the detected beat times. Changing the BPM or choosing **Set beat one** creates an evenly spaced click. To align it, pause and seek to a downbeat before opening the settings. **Use estimate** restores the detected timing. These settings reset when you open a song.

The analyzer looks for a pulse between 60 and 200 BPM and repeating accents in 3/4, 4/4, 5/4 or 7/4. It estimates one prevailing meter. Syncopation, tempo changes and compound rhythms can lead to half or double tempo or misplaced accents. An unclear meter gives unaccented clicks. If the pulse is unclear too, choose **Set BPM & meter** to enter it manually.

## Check the transcription

For a solo, try **Single line**. In that mode or on **Electric guitar**, Auto favors fretted notes around the middle of the neck for single attacks and keeps small pitch steps on the same string when practical. Chords still favor low frets and open strings. YouTube imports contain only audio, so the original fingering is uncertain.

To match a visible hand position, click a fret and choose **Neck position from here**. For example, **Frets 7–10** favors that range from the selected attack group until the next change. Click a later fret and choose **Auto** to end the preference. Click a timestamp to jump back or × to remove a change. Fret numbers are relative to the capo. The search can reach outside a preferred range to keep notes playable. Changes reuse detections and stay with this stem, channel, tuning and capo until you switch songs or reload. **Export TXT** includes the resulting frets.

Turn on **Show notes** above the tab to see each detected pitch and octave below the strings. Select a note or fret to seek to its attack and see all positions for that pitch in your tuning. For example, E4 in standard tuning with no capo can be played on the open first string or at fret 5 on the second string. The positions are for one note at a time. Check that the rest of the chord still fits.

Dashed notes passed the note filter but have no assigned fret. You can still see them even when the whole part is out of range. **Tab** playback plays only the assigned frets. With **Show notes** on, **Export TXT** adds a time-ordered list of sounding notes, including unplaced ones, after the tab.

The estimated key comes from the full mix and stays fixed across stems, tuning changes and capo placements. **Key guide** lets you compare against another major or natural minor scale or turn the check off. The percentage counts displayed notes in that scale, including repeats. Gold underlines identify outside notes. The guide never shifts or discards pitches. Bends, passing notes, blues inflections and modulations can all fall outside the scale. Even 100% can hide the wrong rhythm, octave or melody.

Click a fret to seek to its detected attack. Switch **Stem**, **Tab** and **Mix** to compare at the same position. Tab synthesizes each sounding pitch from the displayed string, fret and capo. It approximates sustain, cuts off a string on its next attack and represents bends as steps. Follow uses the audio clock. The tab displays individual attack times even when a strum shares a column in the text export.

If notes fall below your lowest string, check the stem for octave errors and leakage before trying a lower tuning. For example, Drop C makes C2 and D2 playable. A playable arrangement does not establish the recording's original tuning.

## How it works

- YouTube import uses [yt-dlp](https://github.com/yt-dlp/yt-dlp) with [Node.js](https://github.com/yt-dlp/yt-dlp/wiki/EJS) on PATH. Regular, shortened, YouTube Music and Shorts links work. Playlist and timestamp parameters are ignored. Live streams and sign-in requests are unsupported. If a video is unavailable, use a local file. The import contacts YouTube, downloads audio into temporary storage, then uses the same local pipeline as uploads.

- FFmpeg via imageio-ffmpeg decodes to 44.1 kHz stereo WAV.
- [MVSep Mega](https://github.com/ZFTurbo/Music-Source-Separation-Training/releases/tag/v1.0.21) checks 53 categories. It runs the encoder once per window and decodes up to four masks at a time. Use **Electric guitar** and **Acoustic guitar** for distinct estimates, or **Left**, **Center** and **Right** for the position within electric guitar. Other outputs can include lead and backing vocals, kick, snare, keyboards and strings. Estimates below both a song-wide power threshold and a short-term power threshold are omitted. Some outputs are quiet leakage or redundant, such as the same note in guitar and electric guitar. Do not sum the 53 categories to reconstruct a mix. Individual peaks above 0.98 are attenuated independently to prevent clipping.
- A separate frequency analysis weights each sound by channel level and phase. Left, Center and Right estimate positions within the electric guitar stem. Each position may include multiple players. Mono recordings and positions without meaningful energy may yield fewer choices.
- Chords uses [Spotify Basic Pitch](https://github.com/spotify/basic-pitch) on CPU with overlapping ONNX windows. Single line combines the bundled torchcrepe full model with harmonic evidence every 10 ms. A sequence search balances changes of pitch against sustained notes and silence. The detector can jump between guitarists when both are loud. Events are cached separately for each detector, stem and channel.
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

Mega temporarily needs about 3.4 GB of disk space per three minutes of audio. Once Mega is cached, local files work offline. For YouTube imports, install Node.js on PATH (tested with Node 26). To update the downloader, run `uv lock --upgrade-package yt-dlp`, then repeat your sync command.

## Try the Windows desktop prototype

With the Microsoft Edge WebView2 Runtime installed, add `--group desktop` to your usual sync command. Keep any CPU or smoke flags. For example, for CUDA run

```powershell
uv sync --locked --group desktop
.\New-FretlineShortcut.ps1
```

Double-click **Fretline** in this folder (the new shortcut, `Fretline.lnk`). You can copy the shortcut to your desktop. Regenerate it if you move the checkout. For diagnostics run `uv run --no-sync python -m fretline.desktop` or check `.session/desktop.log`.

Close the window to stop the studio. If audio preparation is in progress, wait for it to finish and close again. Export before closing because new imports are temporary. Use one launcher per checkout at a time. The [desktop evaluation](DESKTOP.md) describes what works and what remains before packaging.

## Run with Aspire

Install the [Aspire CLI](https://aspire.dev/get-started/install-cli/), Node.js with npm and the Microsoft Edge WebView2 Runtime. Tested on Windows with Aspire 17.0.2 and Node 26. After reviewing the model terms, run these commands from the repository root. The optional Aspire group includes the desktop launcher and OpenTelemetry.

```powershell
uv sync --locked --group aspire --group smoke
npm ci
aspire run
```

For CPU only, add `--no-group cuda --group cpu` to the sync command. Repeat the install commands after lockfile changes. For day-to-day work just run `aspire run`. The AppHost launches `uv run --no-sync python -m fretline.desktop` and opens Fretline in its own window. It keeps your selected Python environment, model cache and session. The desktop window and the studio URL share one server and one session.

Open the private dashboard link printed by the CLI. The dashboard uses HTTP on localhost with a login token. Keep that link private. Check **studio** in **Overview** and **Console logs**. The process can be running while the health check still fails. Wait for “Studio ready” after Night Drive analysis. The first run can take several minutes while Mega downloads. For missing packages repeat the locked sync above. For model errors check disk space and download access.

### Inspect audio work

Import a WAV, separate it, generate a tab, then change the capo and generate again. In **Traces**, open **studio** → `job.split` or `job.tab`. For a command-line view run `aspire otel spans studio --limit 200 --format Json` in another terminal in the checkout. **Structured logs** links each server stage to its span, duration, outcome and exception type on failure.

Read the waterfall from the outside in. `ui.split` measures the whole action through the final status poll and UI update. `job.split` covers the time from submission to worker completion. Inside that, `worker.queue` measures waiting and `audio.split` measures processing. The UI interval overlaps the job and is positioned approximately using the time its report arrives. Polling can add about 350 ms. Avoid adding parent and child durations together.

- **Startup and import** — `studio.prepare` covers restoring the saved session and queuing Night Drive. `audio.import` includes upload or YouTube fetch, FFmpeg decoding, waveform, key and rhythm analysis.
- **Separation** — expand `mega.load` to see download when needed, verification, construction, checkpoint loading and device transfer. A cached checkpoint still needs to load into memory. Compare with `mega.inference` (including overlap-add and temporary writes), final WAV writes, optional guitar positioning and waveform summaries.
- **Tabs** — compare `notes.detect` with `tab.fingering` and `ui.render`. Fresh detection includes reading audio, resampling when needed, chord or melody inference and event processing. A capo change can reuse detections (`cached=true`). A tab already in the browser cache skips the worker entirely.

In **Metrics**, allow five seconds for export. All instruments below start with `fretline.`. Filter by stage, action or job before comparing durations, and separate errors, demo work and cache hits where available.

| Question | Instruments and interpretation |
| --- | --- |
| Where does time go? | `startup.duration` from Python process start through demo analysis, `job.duration`, `queue.duration`, `audio.duration` by stage, and `ui.duration` by action, all in seconds. `queue.depth` and `worker.active` show backlog and activity at collection time. |
| How does work scale? | `job.realtime_factor` divides successful processing time by song duration. A value of 0.5 means 30 seconds per minute of audio. Compare similar jobs using `cache.lookups` and `analysis.outputs` for stems and placed, unplaced or filtered notes. |
| Is the machine under pressure? | Compare `process.cpu` and `system.cpu` as percentages of total CPU capacity, `process.memory` (resident bytes), `system.memory.available`, `workspace.free` and cumulative `process.io` by direction. `stage.cpu.time` is CPU seconds across threads and can exceed elapsed time. |
| Does GPU memory spike? | Compare live PyTorch `cuda.allocated` and `cuda.reserved` bytes with `cuda.peak` per job. Open a job's `cuda.peak_bytes` for the exact high-water mark including tensors already resident. CUDA instruments appear after initialization. |
| Is playback or the UI slow? | `ui.duration` includes opening, imports, processing, cached tabs, rendering, preview synthesis, switching until playable, play starts by source, metronome toggles and export preparation. Check `playback.errors`, `http.duration` and `http.response.size` by endpoint and status. HTTP timing ends at response preparation and sizes use declared content lengths. |

For short stages inspect the span's CPU seconds, change in resident bytes and OS read/write byte counts. These cover concurrent work in the Python process and exclude separate processes such as FFmpeg and WebView. OS I/O can include cached reads. A memory delta can be negative. The CUDA measurements cover PyTorch allocations only. Periodic gauges can miss short bursts.

Only Aspire launches enable export to the local dashboard. The instrumentation omits audio, song titles, paths, URLs and raw exception text. Console output can include local information. Review it before sharing.

### Iterate and stop

Restart **studio** in the dashboard to reload Python or reopen a closed window. For a browser-only session set `$env:FRETLINE_UI = 'browser'` before `aspire run` and open the studio link. Refresh the browser after frontend changes. Use `Remove-Item Env:FRETLINE_UI` for the desktop default.

Press Ctrl+C in the Aspire terminal to stop the AppHost. For a detached run use `aspire stop`. Closing the dashboard leaves the AppHost running. **Fretline.cmd** and the desktop shortcut still work independently without Aspire or npm.

Only one server may use a checkout's `.session`. Stop any previous launcher first. If another app owns port 7861, set `$env:FRETLINE_PORT = '17861'` before starting Aspire or Fretline.cmd. Use `Remove-Item Env:FRETLINE_PORT` to restore the default. The standalone desktop shortcut chooses a free port. All studio listeners bind to 127.0.0.1.

## Project layout

| Location | Responsibility |
| --- | --- |
| [fretline/audio](fretline/audio) | Demo synthesis, YouTube import, decoding and waveform summaries |
| [fretline/separation](fretline/separation) | MVSep Mega instrument separation and electric guitar stereo positions |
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

The verifier starts a private server on a free port. Chrome opens Night Drive with Mega, uploads it as a new song, separates it with Mega, downloads a stereo Keys WAV, generates and exports a retuned tab, checks playback and returns to the demo. The first run needs the Mega weights. Use `--models PATH` to reuse an existing Fretline `.models` directory. Screenshots and the exported TXT stay in a new ignored `.session/verify-*` directory. Temporary audio and the checkout are removed on exit.

Use `uv run --no-sync python -m tests.verify --working-tree` to try changes before staging. The separate `uv run --no-sync python -m tests.smoke` command targets a running studio on port 7861 and can change its session.

For the initial experiments and alternative model choices see [RESEARCH.md](RESEARCH.md).

## Review Codex sessions locally

This repository uses [Entire](https://docs.entire.com/guides/sessions/overview) to link Codex sessions to commits. Checkpoints can include prompts, responses and tool output. They stay in this clone on a normal `git push`. The `Entire-Checkpoint` ID in the commit message goes with the commit. Avoid `git push --mirror` or explicitly pushing `refs/entire/` to the public remote.

For each new Windows clone, [install Entire](https://docs.entire.com/installation), open a fresh PowerShell in the repository and run `entire enable --agent codex --skip-push-sessions --telemetry=false --yes` to install the Git hooks. Restart Codex, review and trust the hooks from `.codex/hooks.json` in **Settings > Hooks** or `/hooks` in the CLI, then start a new session.

Use `entire status --detailed` to check capture and confirm automatic checkpoint pushing is disabled. Run `entire session list` to browse past work and `entire checkpoint explain <commit>` to inspect the session behind a commit made in this clone.
