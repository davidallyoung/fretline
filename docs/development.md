# Developing Fretline

[Back to Fretline](../README.md) · [Run with Aspire](#run-with-aspire) · [Inspect audio work](#inspect-audio-work) · [Project layout](#project-layout) · [Checks](#checks)

## Run with Aspire

Follow the [Aspire setup](../README.md#run-with-aspire) after reviewing the [model terms](../THIRD_PARTY.md#models). The Aspire group includes the desktop launcher and OpenTelemetry. The development setup was tested on Windows with Aspire 17.0.2 and Node 26.

Repeat the install commands after lockfile changes. For day-to-day work run `aspire run`. The AppHost launches `uv run --no-sync python -m fretline.desktop` and opens Fretline in its own window. It keeps your selected Python environment, model cache and session. The desktop window and the studio URL share one server and one session.

Open the private dashboard link printed by the CLI. The dashboard uses HTTP on localhost with a login token. Keep that link private. Check **studio** in **Overview** and **Console logs**. The process can be running while the health check still fails. Wait for “Studio ready” after Night Drive analysis. The first run can take several minutes while Mega downloads. For missing packages repeat the locked sync above. For model errors check disk space and download access.

## Inspect audio work

Import a WAV, separate it, generate a tab, then change the capo and generate again. In **Traces**, open **studio** → `job.split` or `job.tab`. For a command-line view run `aspire otel spans studio --limit 200 --format Json` in another terminal in the checkout. **Structured logs** link each server stage to its span, duration, outcome and exception type on failure.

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

## Iterate and stop

For standalone desktop diagnostics, start `uv run --no-sync python -m fretline.desktop` or check `.session/desktop.log`. To run just the HTTP server without opening a browser, use `uv run --no-sync python -m fretline.web.app`.

Restart **studio** in the dashboard to reload Python or reopen a closed window. For a browser-only session set `$env:FRETLINE_UI = 'browser'` before `aspire run` and open the studio link. Refresh the browser after frontend changes. Use `Remove-Item Env:FRETLINE_UI` for the desktop default.

Press Ctrl+C in the Aspire terminal to stop the AppHost. For a detached run use `aspire stop`. Closing the dashboard leaves the AppHost running. **Fretline.cmd** and the desktop shortcut still work independently without Aspire or npm.

Only one server may use a checkout's `.session`. Stop any previous launcher first. If another app owns port 7861, set `$env:FRETLINE_PORT = '17861'` before starting Aspire or Fretline.cmd. Use `Remove-Item Env:FRETLINE_PORT` to restore the default. The standalone desktop shortcut chooses a free port. All studio listeners bind to 127.0.0.1.

## Project layout

| Location | Responsibility |
| --- | --- |
| [aspire](../aspire) | TypeScript AppHost, Aspire configuration and npm dependencies |
| [fretline/audio](../fretline/audio) | Demo synthesis, YouTube import, decoding and waveform summaries |
| [fretline/separation](../fretline/separation) | MVSep Mega instrument separation and electric guitar stereo positions |
| [fretline/transcription](../fretline/transcription) | Channel selection, melody and chord detectors, key estimation and beat tracking |
| [fretline/tablature](../fretline/tablature) | Assigning detected notes to strings and frets |
| [fretline/tracks.py](../fretline/tracks.py) | Track lifecycle, analysis jobs, cached notes and session restoration |
| [fretline/web](../fretline/web) | Local Flask server, HTTP routes and background job scheduling |
| [fretline/desktop.py](../fretline/desktop.py) | WebView2 host, window lifecycle and shutdown |
| [fretline/telemetry.py](../fretline/telemetry.py) and [resources.py](../fretline/resources.py) | Aspire spans, metrics, logs and resource measurements |
| [static](../static) | Browser interface, music theory helpers, waveforms, tab playback and export |
| [tests](../tests) | Domain tests, cross-domain track tests and the browser smoke test |

[fretline/paths.py](../fretline/paths.py) keeps `.models` and `.session` at the repository root. Both directories stay local across environment rebuilds.

## Checks

After syncing, run `uv run --no-sync python -m unittest discover -v` from the repository root. For a single domain, use e.g. `uv run --no-sync python -m unittest discover -s tests/separation -v`.

Before every Codex commit, the [verification skill](../.agents/skills/fretline-verify/SKILL.md) checks the staged snapshot and the specific behavior that changed. This repository instruction leaves your Git hooks alone.

Install Chrome and add `--group smoke` to your sync command to install Playwright. Stage the intended files and run `uv run --no-sync python -m tests.verify` from the repository root.

The verifier starts a private server on a free port. Chrome opens Night Drive with Mega, uploads it as a new song, separates it with Mega, downloads a stereo Keys WAV, generates and exports a retuned tab, checks playback and returns to the demo. The first run needs the Mega weights. Use `--models PATH` to reuse an existing Fretline `.models` directory. Screenshots and the exported TXT stay in a new ignored `.session/verify-*` directory. Temporary audio and the checkout are removed on exit.

Use `uv run --no-sync python -m tests.verify --working-tree` to try changes before staging. The separate `uv run --no-sync python -m tests.smoke` command targets a running studio on port 7861 and can change its session.

See the [initial research](research.md) for experiments and alternative model choices.

## Review Codex sessions locally

This repository uses [Entire](https://docs.entire.com/guides/sessions/overview) to link Codex sessions to commits. Checkpoints can include prompts, responses and tool output. They stay in this clone on a normal `git push`. The `Entire-Checkpoint` ID in the commit message goes with the commit. Avoid `git push --mirror` or explicitly pushing `refs/entire/` to the public remote.

For each new Windows clone, [install Entire](https://docs.entire.com/installation), open a fresh PowerShell in the repository and run `entire enable --agent codex --skip-push-sessions --telemetry=false --yes` to install the Git hooks. Restart Codex, review and trust the hooks from `.codex/hooks.json` in **Settings > Hooks** or `/hooks` in the CLI, then start a new session.

Use `entire status --detailed` to check capture and confirm automatic checkpoint pushing is disabled. Run `entire session list` to browse past work and `entire checkpoint explain <commit>` to inspect the session behind a commit made in this clone.
