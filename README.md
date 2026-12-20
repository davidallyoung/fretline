# <img src="static/pick.svg" alt="" width="30"> Fretline

Learn a guitar part from a recording. Fretline separates the instruments, suggests a six-string tab and plays it back so you can check it against the original. It's free, open source and runs locally on Windows.

[Install on Windows](#fresh-installation) · [Play the demo](#play-the-night-drive-riff) · [Bring a song](#bring-a-song) · [Develop with Aspire](#run-with-aspire)

![Night Drive in Fretline with Keys selected, the full mix at three-quarter speed and the metronome on](docs/images/studio.png)

## Play the Night Drive riff

Fretline opens with **Night Drive**, a 16-second demo. A synth plays the riff, so look for **Keys** in the list of isolated tracks (stems). The demo includes a guitar tab for that part.

1. Press **Play**. Switch between **Full mix** and **Keys** to hear how the riff fits over the bass and drums.
2. Set the speed to **0.75×** and turn on **Metronome**. The click follows the recording as you slow down or jump to a different beat.
3. Under **Tablature**, turn on **Show notes** and click a fret. Switch between **Stem** and **Tab** to compare the isolated part with the suggested fingering at the same point in the song.

![Opening bars of the Keys tab with E4 selected and six possible string and fret positions listed](docs/images/tablature.png)

At 1.24 seconds, try the open high E string. Then play the same E4 at fret 5 on the B string. To keep the next phrase under your hand, choose **Neck position from here**. The [practice guide](docs/practice.md) covers position changes, alternate tunings and how to check a transcription by ear.

## Fresh installation

Fretline currently runs from a source checkout. Download and extract the [ZIP](https://github.com/davidallyoung/fretline/archive/refs/heads/main.zip) or clone the repository. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) on **64-bit Windows (x86-64)**. Open PowerShell in the folder containing `pyproject.toml`. The project pins Python 3.12.

**Before you start**, review the [model terms](THIRD_PARTY.md#models). The first launch downloads about **1.37 GB** of MVSep Mega weights and prepares the demo. Allow several GB for dependencies and about **3.4 GB** of temporary working space per three minutes of music. Once the model is cached, you can practice with local files offline.

### Try the Windows desktop prototype

The desktop window needs the [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/). Choose **one** setup command for your machine.

| Hardware | PowerShell |
| --- | --- |
| NVIDIA GPU with a driver that supports CUDA 12.8 | `uv sync --locked --group desktop` |
| CPU only, or unsure | `uv sync --locked --no-group cuda --group cpu --group desktop` |

Run the shortcut script once, then double-click **Fretline** in the project folder.

```powershell
.\New-FretlineShortcut.ps1
```

![Fretline desktop splash screen reading Opening your practice studio](docs/images/splash.png)

The first launch can take several minutes. You can copy the shortcut to your desktop. If you move the project folder, recreate the shortcut. For a launch with console output, run `uv run --no-sync python -m fretline.desktop`.

### Prefer a browser?

Use the same setup command without `--group desktop`, then double-click **Fretline.cmd**. It opens [the local studio](http://127.0.0.1:7861/) and reuses a running server. Keep the server terminal open and press **Ctrl+C** there to stop it.

Use one launcher per checkout. After a dependency update, close Fretline and repeat your chosen sync command. See the [desktop evaluation](docs/desktop.md) for details on the Windows prototype.

## Bring a song

1. **Load song** or drop in a WAV, MP3, FLAC or M4A. Use a recording from one second to ten minutes long, up to 300 MB. For an authorized single-video import, **YouTube** also needs [Node.js](https://nodejs.org/) on your PATH.
2. Choose **Separate tracks**, then solo a stem. If two electric guitars overlap, try **Left**, **Center** and **Right** when available. Use the WAV link to save the selected stereo stem.
3. Set the tuning and capo. Choose **Single line** for a solo or **Chords** for simultaneous notes, then **Generate tab**. If you hear extra notes, try **Balanced** and listen again. It can also remove quiet notes you want to keep.
4. **Export TXT** before switching songs or closing Fretline. Turn on **Show notes** first to include pitches and times, even for notes that did not fit on the guitar.

Treat the tab as a draft. A bend can appear as several notes, and another instrument can leak into a stem. [See how the analysis works](docs/analysis.md).

### Find a guitar part

When **Separate tracks** finds distinct electric parts, each gets a waveform and an estimated role. Select the name to listen at your current position, or press the orange timestamp to play a passage where the part stands out. Short solos stay visible even when their average volume is low.

**Advanced guitar options** lets you switch between **Tone and timing** and **Audio-guided** at the same song time. The second method uses examples from this recording. Generate a tab for the selected version before comparing fingerings. **Left**, **Center** and **Right** play the broader stereo positions. If the splitter lacks enough evidence for individual parts, try those positions or the combined **Electric guitar** stem.

### Transcribe a full stem with Codex

Select a guitar stem, set the tuning and capo, then click **Transcribe full stem** once. This starts online processing immediately, regardless of the playhead. The button shows the maximum number of Codex sessions for that stem. It requires a signed-in Codex CLI on your PATH with an audio-capable model. **Generate tab** still runs locally without Codex.

Fretline skips silence and by default processes one section at a time. **Stop after section** prevents further requests. Resume the same stem with the same channel, tuning and capo before starting another Codex job. Completed sections from an interrupted run can be reused while the track remains loaded.

For [experimental speed settings](docs/benchmarks/effort.md), set `FRETLINE_CODEX_WORKERS` to `2` or `3` before launching the studio. **Stop after active sections** lets those requests finish. Each active section uses its own Codex session and counts toward usage limits. The studio assembles replies in song order. Set `FRETLINE_CODEX_EFFORT` to `low`, `medium`, `high`, `xhigh` or `max` to request a supported reasoning level. Leave it unset to use the CLI default. These settings do not edit the CLI configuration.

The new tab appears when the entire stem is ready. **Show local tab** compares versions. **Undo** discards the Codex result. Filters and neck guidance apply to the local version. Export TXT before reloading or switching songs. The [blind transcription results](docs/benchmarks/codex.md) cover short clips. Accuracy across whole stems still needs evaluation.

### What stays on this computer?

Separation and ordinary tab generation run locally. Clicking **Transcribe full stem** sends mono audio from the selected stem, tuning information and requested audio measurements through the configured Codex CLI. The request omits the song title, file path and existing tab. Your provider's data policies apply. The guitar note model ships with Fretline. Downloaded separation weights live in `.models` and working audio lives in `.session`. New imports are temporary. YouTube imports contact YouTube, and optional Aspire diagnostics go to a local dashboard.

To stop the desktop studio, wait for processing to finish and close the window. Closing a browser tab leaves its server running.

## Run with Aspire

For development, install the [Aspire CLI](https://aspire.dev/get-started/install-cli/), Node.js with npm and WebView2. From the repository root, run the following commands. For CPU only, append `--no-group cuda --group cpu` to the first command.

```powershell
uv sync --locked --group aspire --group smoke
npm ci --prefix aspire
aspire run
```

After setup, just run `aspire run`. The desktop app and the dashboard's studio link share a session. Keep the dashboard login link private. Restart **studio** after Python changes, refresh for frontend edits and press **Ctrl+C** to stop Aspire.

### Inspect audio work

In **Traces**, open `job.split` to compare queue time, model setup and inference with the time you waited. The [Aspire guide](docs/development.md#inspect-audio-work) explains the trace waterfall, cache hits and CPU, memory and GPU metrics.

## Checks

[Choose a benchmark](docs/benchmarks/README.md) to check tab accuracy on short passages, compare controlled duets or follow individual guitars through full rock songs.

Install Chrome and include `--group smoke` in your sync command. Run the unit tests, stage your intended changes, then verify that snapshot in an isolated studio.

```powershell
uv run --no-sync python -m unittest discover -v
uv run --no-sync python -m tests.verify
```

See the [development guide](docs/development.md) for the project layout, verification screenshots and troubleshooting.

## Copyright and responsible use

Start with Night Drive or your own recordings. For other music, check your permission to download, analyze, export and share both the recording and the underlying composition. For YouTube, review [YouTube’s terms](https://www.youtube.com/static?template=terms) before importing. A public link alone does not grant permission.

## License

Fretline’s original code and documentation are available under the [MIT License](LICENSE). Imported music, third-party software and model weights have separate terms. See the [third-party notices](THIRD_PARTY.md).
