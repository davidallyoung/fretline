$ErrorActionPreference = "Stop"
$path = Join-Path $PSScriptRoot 'Fretline.lnk'
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
$link.TargetPath = (Get-Command pwsh.exe).Source
$link.WorkingDirectory = $PSScriptRoot
$link.Arguments = '-NoProfile -WindowStyle Hidden -File "tools\Start.ps1" -Mode desktop'
$link.IconLocation = (Join-Path $PSScriptRoot 'static\fretline.ico') + ',0'
$link.Save()
