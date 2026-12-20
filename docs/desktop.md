# Desktop and browser launchers

Run [native setup](native.md) first, then run `./New-FretlineShortcut.ps1` in PowerShell 7 to create Fretline.lnk in the checkout. Recreate it after moving the directory. The shortcut starts `tools/Start.ps1 -Mode desktop` in a hidden console. To see build errors, run that command directly in PowerShell.

Desktop uses an Edge or Chrome app window with a dedicated profile under `.session/desktop`. The window displays the same player served by Rust. Closing the window closes the server input pipe and lets active work drain. Browser mode uses your default browser and keeps the server console open until Ctrl+C. If a studio is already listening on the selected port, the launcher opens that studio in the default browser.

Use `FRETLINE_PORT` to choose a different port and `FRETLINE_SESSION` to isolate tracks. Never point two servers at the same session directory. Browser profile data is separate from the model cache. This prototype replaces the original embedded WebView and splash window.
