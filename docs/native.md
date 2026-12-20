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

Standard setup downloads [yt-dlp 2026.12.12 for Windows x64](https://github.com/yt-dlp/yt-dlp/releases/tag/2026.12.12) and [Deno 2.9.9](https://github.com/denoland/deno/releases/tag/v2.9.9) into the model directory and verifies both SHA-256 digests. Only YouTube imports run these tools. yt-dlp bundles its own Python runtime and uses the installed copy of Deno for JavaScript. Fretline does not supply browser cookies. Use a single public recording you have permission to download.

If you installed an earlier version, run `./tools/Setup.ps1` again and restart Fretline. Reuse your existing model directory and LibTorch SDK. To use an independently managed yt-dlp release, set `FRETLINE_YTDLP` to its absolute executable path before starting the studio.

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
| `yt-dlp.exe` and `deno.exe` | YouTube audio imports |

Setup extracts individual model files and FFmpeg from upstream distribution archives and the ONNX Runtime DLL from Microsoft's NuGet package. Rust verifies the Mega and CREPE checkpoints before reading their contiguous weights. The studio runs inference in process. CUDA is selected when available.

Separation writes temporary stereo floats for 53 estimates, then emits active stems as PCM24. Its disk check reserves 432 bytes per input frame plus 512 MiB. A 16-second demo requires about 803 MiB free. To keep Mega weights resident for repeat splits, set `$env:FRETLINE_KEEP_MEGA = '1'` before launching. The worker still verifies the checkpoint on each split and clears song tensors before caching the model.
