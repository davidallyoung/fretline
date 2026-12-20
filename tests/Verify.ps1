[CmdletBinding()]
param(
    [switch]$WorkingTree,
    [string]$Models = ".models",
    [string]$Output = (".session/verify-" + (Get-Date -Format "yyyyMMdd-HHmmss-ffffff"))
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$modelsPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Models)
$evidence = [IO.Directory]::CreateDirectory($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output))
$previousModels = $env:FRETLINE_MODELS

function Invoke-FretlineCheck {
    & dotnet @args
    if ($LASTEXITCODE -ne 0) { throw "dotnet $args failed with exit code $LASTEXITCODE." }
}

function Get-FretlineIndex {
    $entries = git ls-files --stage
    if ($LASTEXITCODE -ne 0) { throw "Could not read the Git index." }
    return $entries -join "`n"
}

Push-Location -LiteralPath $root
try {
    if ($WorkingTree) {
        ./tools/Setup.ps1 -NoBuild -Offline -Models $modelsPath
        cargo build --release --locked
        if ($LASTEXITCODE) { throw "Rust build failed." }
        cargo test --release --locked -- --include-ignored
        if ($LASTEXITCODE) { throw "Rust tests failed." }
        $previousSession = $env:FRETLINE_SESSION
        $launch = $evidence.CreateSubdirectory("launch-" + [Guid]::NewGuid().ToString("N"))
        try {
            $env:FRETLINE_SESSION = $launch.FullName
            ./tools/Start.ps1 -Check -NoBuild -Models $modelsPath
        } finally {
            $env:FRETLINE_SESSION = $previousSession
            if ($launch.Parent.FullName -eq $evidence.FullName -and $launch.Name -match '^launch-[a-f0-9]{32}$') {
                Remove-Item -LiteralPath $launch.FullName -Recurse -Force
            }
        }
        $hostPath = if ($env:CARGO_TARGET_DIR) { Join-Path $env:CARGO_TARGET_DIR "release/fretline.exe" } else { "target/release/fretline.exe" }
        foreach ($project in "tests/Contracts", "tests/Studio") {
            Invoke-FretlineCheck build $project --configuration Release --disable-build-servers --nologo "-p:NuGetAudit=false"
            $arguments = @("--host", $hostPath)
            if ($project -eq "tests/Studio") { $arguments += @("--models", $modelsPath, "--output", $evidence.FullName) }
            Invoke-FretlineCheck run --project $project --configuration Release --no-build "--" @arguments
        }
        Write-Host "Studio verification passed. Evidence in $($evidence.FullName)"
        return
    }

    $before = Get-FretlineIndex
    $name = "snapshot-" + [Guid]::NewGuid().ToString("N")
    $checkout = $evidence.CreateSubdirectory($name)
    try {
        $prefix = $checkout.FullName.Replace("\", "/") + "/"
        git checkout-index --all "--prefix=$prefix"
        if ($LASTEXITCODE -ne 0) { throw "Could not export the staged source." }
        $verify = Join-Path $checkout.FullName "tests/Verify.ps1"
        if (!(Test-Path -LiteralPath $verify -PathType Leaf)) { throw "Stage tests/Verify.ps1 before verifying." }
        & $verify -WorkingTree -Models $modelsPath -Output $evidence.FullName
        if ((Get-FretlineIndex) -cne $before) { throw "Staged files changed. Verify again." }
    } finally {
        if ($checkout.Parent.FullName -eq $evidence.FullName -and $checkout.Name -eq $name) {
            Remove-Item -LiteralPath $checkout.FullName -Recurse -Force
        }
    }
    Write-Host "Staged verification passed. Evidence in $($evidence.FullName)"
} finally {
    $env:FRETLINE_MODELS = $previousModels
    Pop-Location
}
