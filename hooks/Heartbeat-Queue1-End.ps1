# AUTO-MAS runs this after queue 1.
try { Start-Process "$PSScriptRoot\..\.venv\Scripts\pythonw.exe" 'run.py curtain stop Queue1' -WorkingDirectory "$PSScriptRoot\.." -WindowStyle Hidden } catch { }  # black screen; never holds up the queue
& (Join-Path $PSScriptRoot 'Heartbeat.ps1') -Queue Queue1
exit $LASTEXITCODE
