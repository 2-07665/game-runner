# AUTO-MAS after-task hook: close Snowbreak. Its program is called Game.exe, so it is matched by its folder.
Get-Process -Name Game -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and $_.Path.EndsWith('\SNOWBREAK\Game\Binaries\Win64\Game.exe', [StringComparison]::OrdinalIgnoreCase) } |
    Stop-Process -Force -ErrorAction SilentlyContinue
exit 0
