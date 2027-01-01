# AUTO-MAS runs this before queue 2.
try { Start-Process "$PSScriptRoot\..\.venv\Scripts\pythonw.exe" 'run.py curtain start Queue2' -WorkingDirectory "$PSScriptRoot\.." -WindowStyle Hidden } catch { }  # black screen; never holds up the queue
& (Join-Path $PSScriptRoot 'Heartbeat.ps1') -Queue Queue2 -Start
exit $LASTEXITCODE
