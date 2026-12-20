# Third-party software and model notices

[Fretline’s MIT license](LICENSE) applies to its original code and documentation. The repository includes Fretline's guitar note model. The training recordings stay outside the repository. Setup downloads MVSep Mega and extracts model data, ONNX Runtime and FFmpeg from upstream archives. Each component retains its own terms.

## Models

Fretline downloads MVSep Mega into `.models/`. Basic Pitch and torchcrepe supply their weights in release archives. A package license alone may not establish permission to redistribute a particular checkpoint.

| Model and source | When it runs | Upstream license information |
| --- | --- | --- |
| [MVSep Mega 53 stems v1](https://github.com/ZFTurbo/Music-Source-Separation-Training/releases/tag/v1.0.21) by ZFTurbo | Night Drive at startup and **Separate tracks** for imported songs | The [author confirms MIT for the 53-stem weights](https://github.com/ZFTurbo/Music-Source-Separation-Training/issues/245) and discusses limitations concerning training data. See the [upstream license](https://github.com/ZFTurbo/Music-Source-Separation-Training/blob/main/LICENSE). |
| [Basic Pitch](https://github.com/spotify/basic-pitch) by Spotify, `icassp_2022/nmp.onnx` | Chords detection, including the demo tab | The package includes the [Apache License 2.0](https://github.com/spotify/basic-pitch/blob/main/LICENSE). |
| [Fretline guitar refiner](docs/guitar-model.md), `guitar.npz` | Chords on guitar stems | Trained locally using Basic Pitch outputs, generated exercises and [GuitarSet and EGSet12](docs/benchmarks/real.md) recordings and annotations under CC BY 4.0. |
| [torchcrepe](https://github.com/maxrmorrison/torchcrepe) by Max Morrison, full model | Single line detection | The package is MIT licensed. See also the [original CREPE project](https://github.com/marl/crepe). |

The asset URLs and SHA-256 checksums are in [Setup.ps1](tools/Setup.ps1). A checksum verifies file identity only.

## Software

For exact package versions see [Cargo.lock](Cargo.lock) and [browser checks](tests/Studio/Studio.csproj). Review the notices included with the builds you use.

| Component | Source and notices |
| --- | --- |
| Rust server | [Rust](https://www.rust-lang.org/), [Tokio](https://tokio.rs/) and [Axum](https://github.com/tokio-rs/axum) |
| Model inference | [ort](https://github.com/pykeio/ort), [LibTorch](https://github.com/pytorch/pytorch), [CUDA](https://docs.nvidia.com/cuda/eula/) and [ONNX Runtime](https://github.com/microsoft/onnxruntime) |
| Audio processing | [RustFFT](https://github.com/ejmahler/RustFFT), [hound](https://github.com/ruuda/hound), [FFmpeg](https://ffmpeg.org/legal.html) distributed by [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg). The Windows executable in 0.8.2 reports GPL-3.0-or-later. |
| Video imports | [yt-dlp Windows standalone build](https://github.com/yt-dlp/yt-dlp/releases/tag/2026.12.12) (includes Python), [yt-dlp distribution notices](https://github.com/yt-dlp/yt-dlp#licensing), [Deno 2.9.9](https://github.com/denoland/deno/releases/tag/v2.9.9) and [YouTube terms](https://www.youtube.com/static?template=terms) |
| Diagnostics | [OpenTelemetry](https://opentelemetry.io/) and [Aspire](https://github.com/microsoft/aspire) |
| Desktop and tests | [Edge](https://www.microsoft.com/edge), [.NET test runtime](https://github.com/dotnet/runtime), [Playwright](https://github.com/microsoft/playwright-dotnet), [Chrome](https://www.google.com/chrome/terms/) |

## Before distributing a build

If you package an executable or model cache, review the actual files you ship. Preserve required copyright, license and attribution notices. Check for source distribution obligations, particularly for FFmpeg and other native libraries. This inventory covers the source checkout. A binary distribution needs its own review.

To check the installed FFmpeg executable in PowerShell after setup, run

```powershell
& .\.models\ffmpeg.exe -L
```
