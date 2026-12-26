# AUTO-MAS after-task hook: close Snowbreak. Its program is called Game.exe, so it is matched by its folder.
Get-Process -Name Game -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and $_.Path.EndsWith('\SNOWBREAK\Game\Binaries\Win64\Game.exe', [StringComparison]::OrdinalIgnoreCase) } |
    Stop-Process -Force -ErrorAction SilentlyContinue

# Steam may already be running from Windows startup. Ask it to exit normally.
$steam = Get-Process -Name steam -ErrorAction SilentlyContinue |
    Where-Object { $_.SessionId -eq (Get-Process -Id $PID).SessionId -and $_.Path } |
    Select-Object -First 1
if ($steam) {
    Start-Process -FilePath $steam.Path -ArgumentList '-shutdown'
}
exit 0
