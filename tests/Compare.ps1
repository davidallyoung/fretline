[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$PythonRoot,
    [Parameter(Mandatory)][string]$PythonExe,
    [Parameter(Mandatory)][string]$DotnetHost,
    [string]$Models = ".models",
    [ValidateRange(1,100)][int]$Trials = 5,
    [string]$Output = (".session/compare-" + (Get-Date -Format "yyyyMMdd-HHmmss-ffffff"))
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$source = (Resolve-Path -LiteralPath $PythonRoot).Path
$python = (Resolve-Path -LiteralPath $PythonExe).Path
$dotnet = (Resolve-Path -LiteralPath $DotnetHost).Path
$destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
if (!(Test-Path -LiteralPath "$source/fretline/web/app.py")) { throw "Use the Python reference checkout at cd73a93." }
if (Test-Path -LiteralPath "$destination/results.jsonl") { throw "Choose a new evidence directory." }
$cache = $env:NUMBA_CACHE_DIR
$originalPath = $env:Path
Push-Location -LiteralPath $root
try {
    . ./tools/Environment.ps1 -Models $Models
    if (!$cache) { $env:NUMBA_CACHE_DIR = [IO.Directory]::CreateDirectory("$root/.session/numba").FullName }
    cargo build --locked --release
    if ($LASTEXITCODE) { throw "Rust build failed." }
    dotnet build tests/Studio --configuration Release --disable-build-servers -p:NuGetAudit=false
    if ($LASTEXITCODE) { throw "Browser harness build failed." }
    dotnet tests/Studio/bin/Release/net11.0/Studio.dll --compare "python=$python" "dotnet=$dotnet" "rust=target/release/fretline.exe" --models $env:FRETLINE_MODELS --python-root $source --trials $Trials --output $destination
    if ($LASTEXITCODE) { throw "Comparison failed. See $destination." }
    $rows = @(Get-Content -LiteralPath "$destination/results.jsonl" | ConvertFrom-Json)
    if ($rows.Count -ne 3 * $Trials -or @($rows | Where-Object error).Count -or ($rows.device | Sort-Object -Unique).Count -ne 1) {
        throw "Incomplete run, failed action or inconsistent inference devices."
    }
    foreach ($metric in ($rows[0].PSObject.Properties.Name | Where-Object { $_.EndsWith('_ms') })) {
        $summary = [ordered]@{ Measurement = $metric }
        foreach ($side in 'python','dotnet','rust') {
            $values = @($rows | Where-Object side -eq $side | Select-Object -ExpandProperty $metric | Sort-Object)
            $median = ($values[[math]::Floor(($Trials-1)/2)] + $values[[math]::Floor($Trials/2)]) / 2
            $summary[$side] = '{0:N2} ({1:N2}–{2:N2})' -f $median,$values[0],$values[-1]
        }
        [pscustomobject]$summary
    }
} finally {
    $env:NUMBA_CACHE_DIR = $cache
    $env:Path = $originalPath
    Pop-Location
}
