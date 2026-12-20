# Rust studio architecture

A player can change the capo while keeping every detected attack at its original time. This sets the boundary between detection and fingering. A track owns a cache indexed by part, channel and detector. Changing tuning, threshold, neck position or capo only reruns the fingering search.

```mermaid
flowchart LR
  Player[Chrome or Edge app window] <-->|loopback HTTP| Routes
  subgraph Fretline[Rust process]
    Routes[Axum routes] --> Tracks[Studio and track registry]
    Tracks --> Imports[Two import slots]
    Tracks --> Jobs[One ordered inference queue]
    Jobs --> Mega[53 instrument masks]
    Mega --> Parts[Spatial and guitar analysis]
    Jobs --> Detection[Pitch detection]
    Detection --> Notes[Track note cache]
    Notes --> Frets[Fingering search]
    Jobs --> Consent[Opt-in stem job]
  end
  Imports -->|one video| Y[Optional yt-dlp or youtubedr]
  Imports --> F[FFmpeg]
  F --> WAV[(Session audio)]
  Parts --> WAV
  WAV -->|WAV byte ranges| Player
  Mega --> Torch[LibTorch via C++]
  Detection --> Torch
  Detection --> ORT[ONNX Runtime]
  Consent --> CLI[Codex CLI]
```

## A song through the studio

| Player action | Owner and observable result |
| --- | --- |
| Open | The launcher starts the Rust process. A file lock protects the session directory. The studio restores the saved mix, materializes the bundled demo if needed and regenerates its Keys tab. |
| Load | The server accepts a local upload or an individual video. FFmpeg decodes a bounded stereo WAV. The mix analysis returns waveform, level, key, beats and meter. Unsuccessful imports release their temporary directory. |
| Separate | The worker checks the checkpoint digest, performs overlapping inference, filters inactive stems, derives guitar parts and publishes the completed catalog. The HTTP runtime remains available for progress and playback. |
| Generate | Basic Pitch uses ONNX Runtime. The guitar refiner and CREPE use native tensor operations. Rust handles events, filtering, placement, dropped notes and cached regeneration. |
| Listen and export | The existing browser controls the media clock, synthesis, metronome, seek and text export. Only registered parts can be streamed. |
| Transcribe online | Explicit consent is required for the full selected guitar stem. Section workers skip silence, use the configured Codex CLI and retain completed sections after interruption. |
| Release | Removing the registry entry expires the ID. A queued job holds the track until it drains. The last owner releases temporary audio. Demo and saved files persist. |

## Design review

Three independent proposals converged on one worker in the Rust process. The detector proposal supplied the bounded queue and import semaphore. The analysis proposal kept notes with their track, preventing a process-wide cache from retaining released songs. The separation proposal emphasized immutable publication after all WAV writes and durable versus temporary directories. The detector proposal met all five criteria. The other two omitted a queue bound, and the separation proposal needed explicit cache eviction. All three covered release, saved state and a narrow HTTP interface. No cross-vendor judge was available.

A subprocess would isolate native crashes but introduce another protocol and cancellation path. Concurrent inference per HTTP request could duplicate large GPU allocations. The chosen approach keeps HTTP concurrent with a single inference queue. A native runtime crash can still end the process.

The [contract suite](../tests/Contracts/Program.cs) replays captured Python responses, including release during separation. The [browser workflow](../tests/Studio/Workflow.cs) checks the player against the service. See [native setup](native.md) and [three-way measurements](benchmarks/backends.md).
