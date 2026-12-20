[CmdletBinding()]
param(
    [ValidateSet("desktop","browser","server")][string]$Mode = "browser",
    [string]$Models = $(if ($env:FRETLINE_MODELS) { $env:FRETLINE_MODELS } else { ".models" }),
    [switch]$NoBuild,
    [switch]$Check
)

$ErrorActionPreference = "Stop"
$originalPath = $env:Path
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    . ./tools/Environment.ps1 -Models $Models
    $originalPort = $env:FRETLINE_PORT
    $port = if ($env:FRETLINE_PORT) { [int]$env:FRETLINE_PORT } else { 7861 }
    if ($port -lt 1 -or $port -gt 65535) { throw 'FRETLINE_PORT must be an integer from 1 to 65535.' }
    $url = "http://127.0.0.1:$port"
    if ($Check) {
        if (!$env:FRETLINE_SESSION) { throw "Set FRETLINE_SESSION to an isolated folder for the launch check." }
        $env:FRETLINE_PORT = '0'
    } elseif ($Mode -ne "server") {
        $page = $null
        try {
            $page = Invoke-WebRequest "$url/" -TimeoutSec 2 -MaximumRedirection 0 -NoProxy
        } catch [System.Net.Http.HttpRequestException], [System.OperationCanceledException] {
            # Windows can time out before it reports a refused loopback connection.
        }
        if ($page) {
            if (!$page.Content.Contains('<title>Fretline')) { throw "Another program is using $url." }
            Start-Process -FilePath $url
            return
        }
    }
    if (!$NoBuild) {
        cargo build --locked --release
        if ($LASTEXITCODE) { throw "Could not build the Rust studio." }
    }
    $target = if ($env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR } else { "target" }
    $binary = (Resolve-Path "$target/release/fretline.exe").Path
    if ($IsWindows -and !(Get-Command codex.exe -CommandType Application -ErrorAction SilentlyContinue)) {
        try {
            $package = Get-AppxPackage -Name OpenAI.Codex -ErrorAction Stop |
                Where-Object PackageFamilyName -eq 'OpenAI.Codex_2p2nqsd0c76g0' |
                Select-Object -First 1
            if ($package.InstallLocation) {
                $resources = Join-Path $package.InstallLocation 'app/resources'
                if (Test-Path -LiteralPath (Join-Path $resources 'codex.exe') -PathType Leaf) {
                    $env:Path += ";$resources"
                }
            }
        } catch {
            Write-Verbose "Codex desktop discovery unavailable. Local transcription is still available."
        }
    }
    if ($Mode -eq "server" -and !$Check) {
        & $binary
        if ($LASTEXITCODE) { throw "Fretline exited with code $LASTEXITCODE." }
        return
    }
    $start = [Diagnostics.ProcessStartInfo]::new($binary, "--parent")
    $start.RedirectStandardInput = $true
    $start.RedirectStandardOutput = $true
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $process = [Diagnostics.Process]::Start($start)
    try {
        $address = $process.StandardOutput.ReadLine()
        if ($Check) {
            if ($address -notmatch '^http://127\.0\.0\.1:[0-9]+$') { throw "No isolated studio URL." }
            $deadline = [DateTime]::UtcNow.AddMinutes(5)
            do {
                Start-Sleep -Milliseconds 150
                $state = Invoke-RestMethod "$address/status/demo" -NoProxy -TimeoutSec 10
                if ($state.error) { throw $state.error }
                if ([DateTime]::UtcNow -gt $deadline) { throw "Launcher timed out." }
            } until ($state.ready)
            if (!$state.tab.groups.Count -or !$state.versions.mega.keys) { throw "Missing demo tab or Keys stem." }
            Write-Host "Launcher returned $($state.tab.groups.Count) demo groups."
            return
        }
        if ($address -cne $url) { throw "The studio did not start on $url." }
        Write-Host "Fretline is listening at $url"
        if ($Mode -eq "browser") {
            Start-Process -FilePath $url
            while (!$process.WaitForExit(500)) {}
        } else {
            $browser = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
                         "$env:ProgramFiles\Google\Chrome\Application\chrome.exe") |
                Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
            if (!$browser) { throw "Install Edge or Chrome for desktop mode." }
            $profile = Join-Path (Get-Location) ".session/desktop"
            $window = Start-Process -FilePath $browser -ArgumentList "--app=$url", "--user-data-dir=`"$profile`"", "--no-first-run", "--disable-background-mode" -PassThru
            while (!$process.HasExited) {
                if (!$window.WaitForExit(500)) { continue }
                # Edge can relaunch itself on first use of a profile.
                $successor = Get-CimInstance Win32_Process -Filter "ParentProcessId=$($window.Id)" |
                    Where-Object {
                        $_.ExecutablePath -eq $browser -and $_.CommandLine.Contains("--app=$url") -and
                        $_.CommandLine.Contains($profile) -and $_.CommandLine -notmatch '--type='
                    } | Select-Object -First 1
                if (!$successor) { break }
                $window = Get-Process -Id $successor.ProcessId -ErrorAction SilentlyContinue
                if (!$window) { break }
            }
        }
    } finally {
        if (!$process.HasExited) {
            $process.StandardInput.Close()
            $process.WaitForExit()
        }
        $process.Dispose()
    }
} finally {
    if ($Check) { $env:FRETLINE_PORT = $originalPort }
    $env:Path = $originalPath
    Pop-Location
}
