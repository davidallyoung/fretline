[CmdletBinding()]
param(
    [string] $Models = $env:FRETLINE_MODELS,
    [string] $LibTorchZip,
    [switch] $NoBuild,
    [switch] $Offline
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if (!$Models) { $Models = Join-Path $root ".models" }
$Models = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Models)
[IO.Directory]::CreateDirectory($Models) | Out-Null
Add-Type -AssemblyName System.IO.Compression.FileSystem

function Test-AssetDigest([string]$File, [string]$Digest) {
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $File).Hash -ne $Digest) {
        throw "SHA-256 mismatch for $File. Check the source and move the bad file aside before retrying."
    }
}

function Install-Asset([string]$Name, [string]$Digest, [string]$Url, [string]$Member) {
    $destination = Join-Path $Models $Name
    if ($Name -eq "onnxruntime.dll" -and $env:ORT_DYLIB_PATH) {
        $destination = (Resolve-Path -LiteralPath $env:ORT_DYLIB_PATH).Path
    }
    if (Test-Path -LiteralPath $destination -PathType Leaf) {
        Test-AssetDigest $destination $Digest
        return
    }
    $temp = $destination + "." + [Guid]::NewGuid().ToString("N")
    $archive = $temp + ".zip"
    try {
        if (!$Url) {
            [IO.File]::Copy((Join-Path $root "assets/$Name"), $temp)
        } else {
            if ($Offline) { throw "Missing asset in offline mode. Expected $destination." }
            Write-Host "Downloading $Name"
            $download = if ($Member) { $archive } else { $temp }
            & curl.exe --fail --silent --show-error --location --retry 3 --output $download $Url
            if ($LASTEXITCODE) { throw "Download failed for $Name." }
            if ($Member) {
                $zip = [IO.Compression.ZipFile]::OpenRead($archive)
                try {
                    $entry = $zip.GetEntry($Member)
                    if (!$entry) { throw "Missing archive entry $Member" }
                    [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $temp)
                } finally { $zip.Dispose() }
            }
        }
        Test-AssetDigest $temp $Digest
        [IO.File]::Move($temp, $destination)
    } finally {
        [IO.File]::Delete($temp)
        [IO.File]::Delete($archive)
    }
}

$torch = Join-Path $Models "libtorch"
if ($LibTorchZip) {
    if (Test-Path -LiteralPath $torch) { throw "A LibTorch directory already exists at $torch." }
    $archivePath = (Resolve-Path -LiteralPath $LibTorchZip).Path
    $staging = Join-Path $Models ("torch-" + [Guid]::NewGuid().ToString("N"))
    [IO.Compression.ZipFile]::ExtractToDirectory($archivePath, $staging)
    [IO.Directory]::Move((Join-Path $staging "libtorch"), $torch)
    [IO.Directory]::Delete($staging)
} elseif ($env:LIBTORCH) {
    $torch = (Resolve-Path -LiteralPath $env:LIBTORCH).Path
}
foreach ($file in "include/ATen/ATen.h", "lib/torch_cpu.lib", "lib/c10.lib", "lib/torch_cpu.dll", "lib/c10.dll") {
    if (!(Test-Path -LiteralPath (Join-Path $torch $file) -PathType Leaf)) {
        throw "Missing $file under $torch. Supply the Windows x64 LibTorch 2.8.0 Release SDK via -LibTorchZip or LIBTORCH."
    }
}
$version = Get-Content -Raw -LiteralPath (Join-Path $torch "include/torch/csrc/api/include/torch/version.h")
if ($version -notmatch '"2\.8\.0(\+[^"]+)?"') { throw "Expected LibTorch 2.8.0 under $torch." }

$packages = "https://files.pythonhosted.org/packages"
Install-Asset "guitar.npz" "86A23B1B79E77FA2464C49A64778B5BFBC13690E89FC050FCE94B74FD8E450E2"
Install-Asset "nmp.onnx" "2C3C1D144BFA61AD236E92E169C13535C880469A12A047D4E73451F2C059A0EC" `
    "$packages/99/0e/3a36d22562daeb0ae3c78ac78da3f8dba96543c5576ed57d4acb8ddbab5b/basic_pitch-0.4.0-py2.py3-none-any.whl" `
    "basic_pitch/saved_models/icassp_2022/nmp.onnx"
Install-Asset "full.pth" "133225604DEDD2E4005F8BBD1BD0A2EC073BA8B7A6CD31FF6D5EDBBFA3539986" `
    "$packages/9b/a9/799d00b9dc7a18bb0ff53fccc187b1d83c690e337d078345c17ec0a1a224/torchcrepe-0.0.24-py3-none-any.whl" `
    "torchcrepe/assets/full.pth"
Install-Asset "ffmpeg.exe" "3256173F3F8BFFD7DF12227C68ADF68025EDB1832273A9530688A7BB1ED8EDEC" `
    "$packages/d9/07/73b19acba7237928a8199c5526d9370b842bf51db457c4cbe835d7d2b9cd/imageio_ffmpeg-0.8.2-py3-none-win_amd64.whl" `
    "imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe"
Install-Asset "onnxruntime.dll" "348C3D29D6995EEE37E3451825EADDB7EA7400BE3AFDA6CA2286B12BC775F042" `
    "https://api.nuget.org/v3-flatcontainer/microsoft.ml.onnxruntime/1.32.0/microsoft.ml.onnxruntime.1.32.0.nupkg" `
    "runtimes/win-x64/native/onnxruntime.dll"
Install-Asset "mega.ckpt" "C62820893BBF86D4E734F966BD142D9157CFC8BB8E79E9D8F9EA553F3FF3519F" `
    "https://github.com/ZFTurbo/Music-Source-Separation-Training/releases/download/v1.0.21/mvsep_mega_model_bs_roformer_53_stems_v1.ckpt"

Install-Asset "yt-dlp.exe" "4ECF269CF8D492DF9A1E5C8B52658A2B531BB18CB7739045229707FA3D8C76B6" `
    "https://github.com/yt-dlp/yt-dlp/releases/download/2026.12.12/yt-dlp.exe"

Install-Asset "deno.exe" "0C4AF03C7512CD49FB3133539A75D4DF13359EA4DC60FBF0029C8303EC061B88" `
    "https://github.com/denoland/deno/releases/download/v2.9.9/deno-x86_64-pc-windows-msvc.zip" `
    "deno.exe"

$env:LIBTORCH = $torch
if ($env:ORT_DYLIB_PATH) { $env:ORT_DYLIB_PATH = (Resolve-Path -LiteralPath $env:ORT_DYLIB_PATH).Path }
. "$PSScriptRoot/Environment.ps1" -Models $Models
Write-Host "Verified models, native runtime and YouTube tools in $Models and $torch"
if (!$NoBuild) {
    Push-Location -LiteralPath $root
    try {
        $flags = @("build", "--release", "--locked")
        if ($Offline) { $flags += "--offline" }
        & cargo @flags
        if ($LASTEXITCODE) { throw "Rust build failed." }
    } finally { Pop-Location }
}
