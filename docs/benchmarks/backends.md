# Fretline backend comparison

**Rust opened the studio and separated the song fastest in all five rounds.** The median split took 6.04 seconds, saving 4.04 seconds against Python and 2.12 seconds against .NET 11 Release. The .NET split varied by 1.41 seconds across runs. Generate tab, play and seek had overlapping ranges across hosts.

The tables show medians with the minimum and maximum in parentheses. Lower is better. [All 15 observations](backends.jsonl) include output checks, request counts and trial order.

## Startup and analysis

| Milliseconds | Python | .NET 11 Release | Rust Release |
| --- | ---: | ---: | ---: |
| URL announced, empty | 3192.4 (3177.9–3379.9) | 1375.3 (1354.7–1425.8) | 301.9 (300.1–368.8) |
| Usable demo, empty | 13698.7 (13330.4–14381.4) | 8707.7 (8641.6–9737.0) | 6447.5 (6417.9–6482.5) |
| URL announced, cached | 3263.7 (3224.7–3271.8) | 1445.2 (1290.9–1478.3) | 511.8 (507.3–519.6) |
| Usable demo, cached | 3761.7 (3724.8–3773.2) | 1976.5 (1834.6–2014.7) | 960.5 (956.2–972.3) |
| Import | 199.8 (189.0–220.4) | 564.0 (261.0–637.4) | 136.3 (125.3–141.8) |
| Separate stems | 10083.6 (10004.9–10423.1) | 8161.7 (6781.4–8188.9) | 6040.0 (6032.6–6042.5) |
| Split response to frame | 11.9 (10.5–12.6) | 12.6 (12.0–13.2) | 13.5 (12.5–14.0) |
| Generate and render tab | 379.2 (375.6–398.2) | 375.0 (373.9–381.3) | 374.2 (372.8–378.8) |
| Tab response to frame | 10.9 (10.2–11.3) | 12.6 (10.9–14.7) | 13.8 (10.7–14.1) |
| Change capo and regenerate | 21.7 (21.0–22.0) | 21.6 (20.6–22.6) | 21.0 (20.5–21.3) |
| Capo response to frame | 10.6 (10.6–12.0) | 13.2 (11.8–13.8) | 13.0 (12.4–13.1) |
| Regenerate via API | 10.6 (10.5–12.1) | 13.9 (13.2–14.7) | 2.609 (2.509–2.827) |

Startup begins at process launch and ends at the first Chrome frame with frets and export enabled. Each trial starts a fresh session, then launches a new server on the same cached demo. Import runs from choosing a WAV until the split control becomes available. Splitting includes checkpoint verification, model construction, 53 masks, WAV writes, waveform summaries and the first usable Keys frame. Each host uses the same 16-second Night Drive WAV at 44.1 kHz. Chrome launch, SDK setup, builds and model downloads are excluded.

A separate Rust process profile reached the separation stage at 359 ms and waveform construction at 5,800 ms. Loading, window inference and stem writing occupied about 5.44 seconds of a 6.27-second server preparation. The process consumed 6.39 CPU seconds including concurrent work. The remaining windows advanced every 0.69–0.73 seconds. GPU acceleration was active. This profile identifies the dominant stage. It cannot attribute the difference between implementations to a particular kernel or language.

The browser made two status requests for every first tab, with a 350 ms delay between them. That delay alone explains about 94% of the Rust median. The final response to frame is included in the total. Changing capo reuses detections and normally takes one status request. The direct API measurement polls immediately and excludes painting. Rust's cached API median was 2.61 ms, about 12% of the 21.0 ms browser median for a capo change.

## Playback

| Milliseconds | Python | .NET 11 Release | Rust Release |
| --- | ---: | ---: | ---: |
| Play to playing event | 7.4 (7.3–8.2) | 7.5 (6.8–8.2) | 7.7 (6.9–7.8) |
| Fret click to seeked | 6.4 (6.0–7.3) | 6.3 (5.5–6.9) | 6.2 (6.0–6.8) |
| Absolute seek error | 0.274 (0.274–0.274) | 0.274 (0.274–0.274) | 0.274 (0.274–0.274) |
| Switch to Tab | 30.1 (29.7–30.8) | 30.5 (29.3–34.7) | 30.8 (29.3–31.5) |
| Switch to Stem | 36.5 (16.0–37.6) | 15.3 (14.2–16.3) | 11.9 (11.5–15.1) |
| Switch to Mix | 10.6 (9.9–16.4) | 13.8 (11.7–15.6) | 14.5 (12.7–15.1) |
| Largest switch clock error | 31.4 (16.0–36.7) | 15.6 (14.2–16.3) | 14.7 (11.5–15.1) |
| Unrequested buffering | 0.000 (0.000–0.000) | 0.000 (0.000–0.000) | 0.000 (0.000–0.000) |
| Mean absolute click error | 0.413 (0.095–1.279) | 0.562 (0.095–1.424) | 0.590 (0.095–1.451) |
| Largest click error | 1.156 (0.113–2.971) | 2.041 (0.113–2.971) | 2.585 (0.113–2.971) |

Playback starts with buffered audio. Seek uses the middle rendered fret. Switching measures until the new audio plays, including synthesis on the first switch to Tab. The clock error compares media-time movement with elapsed wall time. Five metronome clicks are checked against the 120 BPM demo. All runs had zero unrequested buffering. These measurements cover Chrome events on this clip. They cannot establish audible speaker latency or long-session stability.

## Correctness and limits

All 15 final trials completed without error. The harness checks request counts, actual render state, 13 stems, 64 tab groups, exact Balanced and capo tabs, WAV ranges and download content. All 13 Rust demo WAVs matched Python byte for byte. The .NET demo stems measured 81.36–91.31 dB of signal relative to sample differences and at most 0.001 difference in normalized waveform peaks. The [API suite](../../tests/Contracts/Program.cs) additionally covers tuning, melody, release during processing and saved guitar. On the generated Repicks recording, Chords recovered 24 of 24 target attacks and Single line recovered 12 of 24 at the correct pitch within 50 ms, matching the Python responses.

Five rotated rounds ran on 20 December 2026 on Windows x64, Ryzen 7 9800X3D, 16 logical processors, RTX 3080 Ti 12 GB and Chrome 159.0.8154.60 headless at 1440 × 990. Models were cached on disk, Aspire was off and no host retained Mega between splits. The machine was shared. An earlier development pass measured a 7.11-second .NET split median and a 6.04-second Rust median. The final .NET observations ranged from 6.78 to 8.19 seconds. The size of that gap is sensitive to run conditions.

Python 3.12.10 used the unmodified backend at `cd73a93` and PyTorch 2.8.0. Rust 1.96.0 used LibTorch 2.8.0 through native C++ bindings. The separate .NET worktree supplied its published Release build with TorchSharp 0.105.2 and LibTorch 2.7.1. All used ONNX Runtime 1.32.0. These are end-to-end results for the tested configurations. They do not isolate language overhead or predict full-length songs, other hardware or CPU-only use.

| Measured build | SHA-256 |
| --- | --- |
| Rust fretline.exe | `61BD11A8B0DE548479F1F9F49C1B8EBEB545309D89CF49593DA8117810B03F9A` |
| .NET Fretline.dll | `D6C195FDAE99F454A7041F86B0DD709D94A3084D41EC813929FA2ACC6E95ECF6` |

## Repeat the comparison

Complete [native setup](../native.md) and install the .NET 11 SDK and Chrome. The Python and .NET experiments have been retired. Replaying all three requires separately supplied hosts that accept `--parent`, honor `FRETLINE_SESSION` and `FRETLINE_MODELS`, and print their loopback URL. If .NET uses external native libraries set `FRETLINE_LIBTORCH` to the directory with its matching DLLs. Rust uses `LIBTORCH` for the SDK root. The [original comparison adapter](https://github.com/davidallyoung/fretline/blob/adbfd15510323c9b644ee1391040bfe7be2c5182/tests/Studio/ReferenceHost.cs) documents the historical Python launch procedure.

```powershell
./tests/Compare.ps1 -PythonHost D:\reference\Fretline.exe -DotnetHost D:\release\Fretline.exe -Models .models -Trials 5
```

The [runner](../../tests/Studio/Program.cs) rotates host order and fails on errors or changed outputs. See the [browser actions](../../tests/Studio/Workflow.cs), [audio comparison](../../tests/Studio/ReferenceHost.cs) and [playback probe](../../tests/Studio/Playback.cs).
