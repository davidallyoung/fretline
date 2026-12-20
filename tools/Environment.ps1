param([string]$Models = ".models")
$env:FRETLINE_MODELS = (Resolve-Path -LiteralPath $Models).Path
if (!$env:LIBTORCH) { $env:LIBTORCH = Join-Path $env:FRETLINE_MODELS "libtorch" }
if (!$env:ORT_DYLIB_PATH) { $env:ORT_DYLIB_PATH = Join-Path $env:FRETLINE_MODELS "onnxruntime.dll" }
$env:LIBTORCH = (Resolve-Path -LiteralPath $env:LIBTORCH).Path
$runtime = Join-Path $env:LIBTORCH "lib"
foreach ($file in @($env:ORT_DYLIB_PATH, "$runtime/torch_cpu.dll", "$env:FRETLINE_MODELS/ffmpeg.exe", "$env:FRETLINE_MODELS/yt-dlp.exe", "$env:FRETLINE_MODELS/deno.exe", "$env:FRETLINE_MODELS/nmp.onnx", "$env:FRETLINE_MODELS/mega.ckpt", "$env:FRETLINE_MODELS/guitar.npz", "$env:FRETLINE_MODELS/full.pth")) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file. See docs/native.md for setup." }
}
$env:Path = "$runtime;$env:Path"
