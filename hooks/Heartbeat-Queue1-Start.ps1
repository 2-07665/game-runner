# AUTO-MAS runs this before queue 1.
try { Start-Process "$PSScriptRoot\..\.venv\Scripts\pythonw.exe" 'run.py curtain start Queue1' -WorkingDirectory "$PSScriptRoot\.." -WindowStyle Hidden } catch { }  # black screen; never holds up the queue
& (Join-Path $PSScriptRoot 'Heartbeat.ps1') -Queue Queue1 -Start
exit $LASTEXITCODE
