# Third-party software and model notices

[Fretline’s MIT license](LICENSE) applies to its original code and documentation. The source repository contains no pretrained weights or third-party music. Installation fetches Python packages, some of which include models or native binaries. The studio downloads other weights on demand. Each component retains its own terms.

## Models

The first three entries are downloaded into `.models/`. The last two are installed with their Python packages. A package license alone may not establish permission to redistribute a particular checkpoint.

| Model and source | When it runs | Upstream license information |
| --- | --- | --- |
| [MVSep Mega 53 stems v1](https://github.com/ZFTurbo/Music-Source-Separation-Training/releases/tag/v1.0.21) by ZFTurbo | Night Drive at startup and the default separator for new imports | The [author confirms MIT for the 53-stem weights](https://github.com/ZFTurbo/Music-Source-Separation-Training/issues/245) and discusses limitations concerning training data. See the [upstream license](https://github.com/ZFTurbo/Music-Source-Separation-Training/blob/main/LICENSE). |
| [BS-RoFormer SW Fixed](https://huggingface.co/Blakus/bs_roformer_sw_6stem) by jarredou, reuploaded by Blakus | When you separate with BS-RoFormer | The hosting page lists MIT and identifies the file as a reupload. Check the original terms before redistributing the weights. |
| [Lead/rhythm Mel-Band RoFormer](https://huggingface.co/listra92/MyModels/tree/main/misc) by Dry Paint Dealer Undr | Additional guitar analysis with BS-RoFormer | The [hosting repository](https://huggingface.co/listra92/MyModels) lists OpenRAIL++. The terms for this specific checkpoint remain unverified. Confirm permitted uses and redistribution terms with the author. |
| [Basic Pitch](https://github.com/spotify/basic-pitch) by Spotify, `icassp_2022/nmp.onnx` | Chords detection, including the demo tab | The package includes the [Apache License 2.0](https://github.com/spotify/basic-pitch/blob/main/LICENSE). |
| [torchcrepe](https://github.com/maxrmorrison/torchcrepe) by Max Morrison, full model | Single line detection | The package is MIT licensed. See also the [original CREPE project](https://github.com/marl/crepe). |

The download URLs and checksums are in [mega.py](fretline/separation/mega.py), [sw.py](fretline/separation/sw.py) and [lead.py](fretline/separation/lead.py). A checksum verifies file identity only.

## Software

These are the direct dependencies in [pyproject.toml](pyproject.toml), plus selected runtime components. See [uv.lock](uv.lock) for the resolved versions and transitive dependencies. The installed packages include license files and notices for their respective builds.

| Component | License or terms |
| --- | --- |
| [bs-roformer](https://github.com/lucidrains/BS-RoFormer) | MIT |
| [PyTorch](https://github.com/pytorch/pytorch) and [TorchAudio](https://github.com/pytorch/audio) | BSD-3-Clause and BSD-2-Clause respectively. GPU builds also include components with [NVIDIA terms](https://docs.nvidia.com/cuda/eula/). |
| [ONNX Runtime](https://github.com/microsoft/onnxruntime) | MIT, with separate third-party notices |
| [NumPy](https://github.com/numpy/numpy) and [SciPy](https://github.com/scipy/scipy) | BSD-3-Clause for the main projects, with additional licenses for bundled components |
| [librosa](https://github.com/librosa/librosa) | ISC |
| [SoundFile](https://github.com/bastibe/python-soundfile) and [libsndfile](https://github.com/libsndfile/libsndfile) | BSD-3-Clause for SoundFile. The Windows package includes libsndfile and its LGPL notices. |
| [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) and [FFmpeg](https://ffmpeg.org/legal.html) | BSD-2-Clause for the wrapper. The Windows FFmpeg executable installed with imageio-ffmpeg 0.8.2 reports GPL-3.0-or-later. The exact terms depend on the build. |
| [Flask](https://github.com/pallets/flask) and [Werkzeug](https://github.com/pallets/werkzeug) | BSD-3-Clause |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) and [yt-dlp-ejs](https://github.com/yt-dlp/ejs) | Unlicense for the core projects. Components and packaged distributions may carry other terms. [YouTube’s terms](https://www.youtube.com/static?template=terms) separately govern access to the service. |
| [Node.js](https://github.com/nodejs/node/blob/main/LICENSE) | MIT and included third-party notices. Installed separately for YouTube imports. |
| [Python](https://docs.python.org/3.12/license.html) and [uv](https://github.com/astral-sh/uv) | Python Software Foundation license and included notices for Python. MIT or Apache-2.0 for uv. |
| [Playwright](https://github.com/microsoft/playwright-python) and [Chrome](https://www.google.com/chrome/terms/) | Apache-2.0 for Playwright. Verification uses a separately installed copy of Chrome under its own terms. |

## Before distributing a build

If you package a virtual environment, executable or model cache, review the actual files you ship. Preserve required copyright, license and attribution notices. Check for source distribution obligations, particularly for FFmpeg and other native libraries. This inventory covers the source checkout. A binary distribution needs its own review.

To check the installed FFmpeg executable in PowerShell after setup, run

```powershell
uv run --no-sync python -c "import imageio_ffmpeg, subprocess; subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-L'], check=True)"
```
