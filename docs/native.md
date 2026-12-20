# Build the Rust studio on Windows x64

Use PowerShell 7, a stable Rust toolchain for `x86_64-pc-windows-msvc`, Visual Studio 2022 Build Tools with Desktop development with C++ and a Windows SDK. The browser launcher uses the default browser. Desktop mode needs Edge or Chrome.

## First run

Obtain the **LibTorch 2.8.0 Windows x64 Release ZIP with dependencies** from the [PyTorch distribution site](https://download.pytorch.org/libtorch/). Choose the [CUDA 12.8 build](https://download.pytorch.org/libtorch/cu128/) for a compatible NVIDIA driver or the [CPU build](https://download.pytorch.org/libtorch/cpu/). Keep enough disk space for both the ZIP and extracted SDK. The model checkpoint alone takes 1.37 GB.

Run these commands from the repository root. Replace the example path with the ZIP you downloaded.

```powershell
./tools/Setup.ps1 -LibTorchZip 'D:\Downloads\libtorch.zip'
./tools/Start.ps1 -NoBuild
```

Setup extracts the SDK to `.models/libtorch`, verifies the SDK layout and version, downloads missing assets, verifies their SHA-256 digests and runs `cargo build --locked --release`. It checks existing model files on every setup run. A failed digest check leaves any existing file in place for investigation. Use a trusted source for the SDK ZIP itself. The script checks the SDK version and does not authenticate the ZIP.

To use an existing SDK or a shared model folder, set the paths in the shell used to launch the studio. `LIBTORCH` points at the folder containing `include` and `lib`. The same models can be shared across linked worktrees.

```powershell
$env:LIBTORCH = 'D:\sdks\libtorch'
$env:FRETLINE_MODELS = 'D:\Fretline\models'
./tools/Setup.ps1
./tools/Start.ps1 -Mode desktop -NoBuild
```

The setup script sets process environment variables for the current shell. In new shells, set any custom paths again. Use `./tools/Start.ps1 -Mode server` for the loopback server alone. The default address is [127.0.0.1:7861](http://127.0.0.1:7861). Stop the server with Ctrl+C.

## YouTube imports

Local files and the demo work without a downloader. For permitted public videos, run the following once in the same PowerShell environment used for native setup. Restart the studio afterward.

```powershell
./tools/Setup.ps1 -WithYouTube -NoBuild
```

This installs [yt-dlp 2026.12.12 for Windows x64](https://github.com/yt-dlp/yt-dlp/releases/tag/2026.12.12) into the selected model directory and verifies its SHA-256 digest. The optional executable bundles Python internally. It runs as a separate process only for YouTube imports. A system Python installation is unnecessary. To check the pinned file offline, add `-Offline` to the command.

To use an independently managed release, set `FRETLINE_YTDLP` to the absolute path of the executable before starting the studio. For a Python-free setup, omit `-WithYouTube` and use local files or install [youtubedr](https://github.com/kkdai/youtube/releases/tag/v2.10.8). Some videos return HTTP 403 with youtubedr even when metadata is available.

The studio checks `FRETLINE_YTDLP`, then `FRETLINE_YOUTUBEDR`, then `yt-dlp.exe` in the model directory, then `youtubedr` on PATH. Set only one override. The selected helper handles the request once. Fretline does not supply browser cookies or retry a restricted video with another helper.

## Offline checks

With all assets present, verify them without downloading or building. Use an absolute `ORT_DYLIB_PATH` if ONNX Runtime lives outside the model folder.

```powershell
./tools/Setup.ps1 -Offline -NoBuild
cargo test --release --locked --offline
```

Cargo needs its dependencies cached for the offline test. To change LibTorch installations, update `LIBTORCH` and rebuild. The C++ build uses the SDK headers and import libraries. At launch, the SDK's `lib` directory must supply the matching DLLs.

## What runs locally

| Asset | Purpose |
| --- | --- |
| `libtorch` | ATen tensor operations for Mega, CREPE and the guitar refiner |
| `mega.ckpt` | MVSep Mega 53 instrument separation weights |
| `full.pth` | CREPE pitch model |
| `guitar.npz` | Repository guitar refiner weights |
| `nmp.onnx` and `onnxruntime.dll` | Basic Pitch with ONNX Runtime 1.32.0 |
| `ffmpeg.exe` | Audio conversion |

Setup extracts individual model files and FFmpeg from upstream distribution archives and the ONNX Runtime DLL from Microsoft's NuGet package. It installs no package interpreters. Rust verifies the Mega and CREPE checkpoints before reading their contiguous weights. The studio runs inference in process. CUDA is selected when available.

Separation writes temporary stereo floats for 53 estimates, then emits active stems as PCM24. Its disk check reserves 432 bytes per input frame plus 512 MiB. A 16-second demo requires about 803 MiB free. To keep Mega weights resident for repeat splits, set `$env:FRETLINE_KEEP_MEGA = '1'` before launching. The worker still verifies the checkpoint on each split and clears song tensors before caching the model.
