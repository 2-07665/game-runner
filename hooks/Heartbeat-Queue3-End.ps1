# AUTO-MAS runs this after queue 3 (night).
try { Start-Process "$PSScriptRoot\..\.venv\Scripts\pythonw.exe" 'run.py curtain stop Queue3' -WorkingDirectory "$PSScriptRoot\.." -WindowStyle Hidden } catch { }  # black screen; never holds up the queue
& (Join-Path $PSScriptRoot 'Heartbeat.ps1') -Queue Queue3
exit $LASTEXITCODE
