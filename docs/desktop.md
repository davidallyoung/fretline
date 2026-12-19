# Windows desktop evaluation

## Recommendation

Offer a WebView2 window as an opt-in Windows launcher. Keep the existing browser launcher as a fallback and Aspire for development. The prototype reuses the entire studio, including Web Audio playback, the metronome, file input, tab export and the Python inference pipeline. A full migration and a packaged installer are separate decisions.

| Option | Practice experience | Added installation size | Startup | Implementation and upkeep |
| --- | --- | --- | --- | --- |
| Browser | A tab and a terminal. Closing the tab leaves the server running. | No desktop dependencies. Uses an installed browser. | Can reuse a running server. A fresh start loads Python and the demo. | Already maintained. Requires browser testing. |
| Embedded WebView2 | One dedicated window. Closing it stops its studio. Native file dialogs. | About 2.85 MB of additional Python packages here, plus WebView2 if missing. | In one warm launch the window appeared in 0.65 s and the studio was ready in 3.0 s. | Small Python host. Test WebView2 updates, native dialogs, window lifetime and playback. |
| Native Windows UI | Direct control of menus, accessibility, audio and lifecycle. | Depends on the UI framework. Still needs the Python models and runtime. | Could show a shell early. Still needs audio initialization. Unmeasured. | Highest effort. Rebuild tab drawing, waveform interaction, playback and click scheduling. Two UIs to maintain if the browser stays. |

The package estimate sums the file sizes recorded by the five added distributions in the Windows Python 3.12 environment. It excludes the shared inference stack, existing runtime and caches. Timing is a single shortcut launch with CUDA, cached models, a prepared demo and a synthetic saved song. Measured from launch to the first visible window, then to both the resume request and demo readiness in the log. This is not a cold-start benchmark.

## What ran on Windows

- Opened Night Drive in WebView2 using pythonw without a separate browser or terminal. The generated tab matched all four opening pitches. Checked rendered audio against the reference WAV with the existing smoke probe. Seven clicks stayed within the 25 ms alignment tolerance across pause, resume and a change to half speed.
- Imported the generated demo WAV as a local song, separated it with MVSep Mega, generated the Keys tab (64 notes with Balanced) and saved a four-block TXT through the Windows Save As dialog.
- Tried closing during separation. Fretline asked to wait and the job finished. Closing after export stopped the Python process, released its loopback port and removed the temporary import.
- Launched the shortcut with a synthetic WAV under `.session/current`. The studio resumed Saved song. A second launch reported the session was in use and left the first window healthy. The saved WAV hash was unchanged after close.

## Installation and ownership

Follow the [prototype setup](../README.md#try-the-windows-desktop-prototype). The CPU command is `uv sync --locked --no-group cuda --group cpu --group desktop`. To update, close the app, pull the code and repeat the same sync command. Keep the existing model terms and first-run download notice. Mega needs about 1.37 GB on first use. Local files can then work offline. YouTube needs a network connection and Node.js.

The shortcut targets the checkout's pythonw. The standalone window hosts Flask on a free IPv4 loopback port in the same process. [Aspire development](../README.md#run-with-aspire) launches this same window on the configured studio port and adds local OpenTelemetry diagnostics. It never takes over an existing browser or Aspire service. All three launch paths use the checkout's session lock. A process exit releases the lock and socket even after a crash. Restart to reopen the existing saved song or demo. New imports and unexported edits are temporary. An abrupt exit may leave temporary audio on disk.

## Before making this the default

- Test a clean CPU-only machine, a cold model download, missing WebView2, offline startup, high DPI and audio device changes. Check Windows file dialogs with non-ASCII paths and interrupted downloads.
- Add cancellation or a visible finish-and-quit option for long jobs. Bring an existing window forward on a second launch. Test forced termination during imports and make abandoned work safe to clean up without touching saved songs.
- Evaluate a signed per-user installer with a CPU default, optional CUDA components and repairable updates. Keep models and user sessions outside the replaceable application files. Review redistribution terms and provide model download progress before shipping.
