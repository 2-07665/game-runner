# AUTO-MAS runs this before queue 2.
& (Join-Path $PSScriptRoot 'Heartbeat.ps1') -Queue Queue2 -Start
exit $LASTEXITCODE
