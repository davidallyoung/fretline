# Run once after syncing the desktop group. Keep the shortcut beside this checkout.
$python = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
if (!(Test-Path -LiteralPath $python) -or
    !(Test-Path -LiteralPath (Join-Path $PSScriptRoot '.venv\Lib\site-packages\webview'))) {
    throw 'Sync the Fretline desktop environment first.'
}
$path = Join-Path $PSScriptRoot 'Fretline.lnk'
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
$link.TargetPath = $python
$link.WorkingDirectory = $PSScriptRoot
$link.Arguments = '-m fretline.desktop'
$link.IconLocation = (Join-Path $PSScriptRoot 'static\fretline.ico') + ',0'
$link.Save()
