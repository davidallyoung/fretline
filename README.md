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

Fretline runs a Rust backend on Windows x64. Follow the [native setup guide](docs/native.md) for PowerShell 7, Rust, the MSVC C++ tools and LibTorch 2.8.0. Choose the CPU or CUDA 12.8 Release SDK. Setup includes [yt-dlp and Deno for YouTube imports](docs/native.md#youtube-imports). yt-dlp bundles its own Python runtime, so you don't need to install Python. Review the [model terms](THIRD_PARTY.md#models) before downloading weights. Allow several GB for native libraries and around 3.4 GB of temporary space per three minutes of music.

```powershell
./tools/Setup.ps1 -LibTorchZip 'D:\Downloads\libtorch.zip'
./tools/Start.ps1 -NoBuild
```

Double-click **Fretline.cmd** to reopen the local studio in your browser. For a separate Edge or Chrome app window, run `./New-FretlineShortcut.ps1` once and launch **Fretline.lnk**. See [desktop behavior](docs/desktop.md) and [the Rust architecture](docs/rust.md).

## Bring a song

1. **Load song** or drop in a WAV, MP3, FLAC or M4A. Use a recording from one second to ten minutes long, up to 300 MB. For a public video you have permission to download, click **YouTube**, paste the link and choose **Import audio**.
2. Choose **Separate tracks**, then solo a stem. If two electric guitars overlap, try **Left**, **Center** and **Right** when available. Use the WAV link to save the selected stereo stem.
3. Set the tuning and capo. Choose **Single line** for a solo or **Chords** for simultaneous notes, then **Generate tab**. If you hear extra notes, try **Balanced** and listen again. It can also remove quiet notes you want to keep.
4. **Export TXT** before switching songs or closing Fretline. Turn on **Show notes** first to include pitches and times, even for notes that did not fit on the guitar.

Treat the tab as a draft. A bend can appear as several notes, and another instrument can leak into a stem. [See how the analysis works](docs/analysis.md).

### Find a guitar part

When **Separate tracks** finds distinct electric parts, each gets a waveform and an estimated role. Select the name to listen at your current position, or press the orange timestamp to play a passage where the part stands out. Short solos stay visible even when their average volume is low.

**Advanced guitar options** lets you switch between **Tone and timing** and **Audio-guided** at the same song time. The second method uses examples from this recording. Generate a tab for the selected version before comparing fingerings. **Left**, **Center** and **Right** play the broader stereo positions. If the splitter lacks enough evidence for individual parts, try those positions or the combined **Electric guitar** stem.

### Transcribe a full stem with Codex

Select a guitar stem, set the tuning and capo, then click **Transcribe full stem** once. This starts online processing immediately, regardless of the playhead. The studio shows the section count and maximum number of Codex sessions, including retries. Sign in to Codex with access to `gpt-6.3-astra`. On Windows, the launcher uses `codex.exe` on PATH first, then checks the installed Codex desktop app. Restart Fretline after installing Codex. **Generate tab** still runs locally without Codex.

Fretline uses **Astra with low reasoning effort** and runs **up to six Codex sessions in parallel** by default. Fretline skips silence. If a reply contains invalid notes, Fretline keeps going and queues that section behind the remaining work for one automatic retry. Each attempt counts toward usage limits. Connection, sign-in and setup errors still stop the job.

**Stop after active sections** lets requests in progress finish and prevents new ones. Resume the same stem with the same channel, tuning and capo before starting another Codex job. Completed sections from an interrupted run can be reused while the track remains loaded.

To [adjust speed and reasoning](docs/benchmarks/effort.md), set `FRETLINE_CODEX_WORKERS` to a number from `1` through `12` and `FRETLINE_CODEX_EFFORT` to `low`, `medium`, `high`, `xhigh` or `max` before launching. Fretline checks the model and effort before sending audio. These settings apply only to Fretline.

Fretline assembles the results in song order. If any sections still fail validation, the partial tab lists the missing section numbers. Choose **Resume transcription** to retry only those gaps with the same settings. If no usable notes remain, the previous tab stays in place. **Show local tab** compares versions. **Undo** discards the Codex result. Filters and neck guidance apply to the local version. Export TXT before reloading or switching songs. The [blind transcription results](docs/benchmarks/codex.md) cover short clips. Accuracy across whole stems still needs evaluation.

### What stays on this computer?

Separation and ordinary tab generation run locally. Clicking **Transcribe full stem** sends mono audio from the selected stem, tuning information and requested audio measurements through the configured Codex CLI. The request omits the song title, file path and existing tab. Your provider's data policies apply. The guitar note model ships with Fretline. Downloaded separation weights live in `.models` and working audio lives in `.session`. New imports are temporary. YouTube imports contact YouTube, and optional Aspire diagnostics go to a local dashboard.

To stop the desktop studio, wait for processing to finish and close the window. Closing a browser tab leaves its server running.

## Run with Aspire

See the [development guide](docs/development.md) for the optional local diagnostics dashboard.

## Checks

The Rust backend requires neither a Python installation nor .NET. The independent API and Playwright test projects use the .NET 11 SDK and Chrome. After native setup, run the Rust tests and check the staged snapshot in an isolated studio.

```powershell
cargo test --locked --release -- --include-ignored
./tests/Verify.ps1
```

See [the three-way benchmark](docs/benchmarks/backends.md) for startup, import, stem separation, tab generation and playback. The [development guide](docs/development.md) covers verification evidence and working-tree checks.

## Copyright and responsible use

Start with Night Drive or your own recordings. For other music, check your permission to download, analyze, export and share both the recording and the underlying composition. For YouTube, review [YouTube’s terms](https://www.youtube.com/static?template=terms) before importing. A public link alone does not grant permission.

## License

Fretline’s original code and documentation are available under the [MIT License](LICENSE). Imported music, third-party software and model weights have separate terms. See the [third-party notices](THIRD_PARTY.md).
