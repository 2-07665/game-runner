# AUTO-MAS runs this before queue 1.
& (Join-Path $PSScriptRoot 'Heartbeat.ps1') -Queue Queue1 -Start
exit $LASTEXITCODE
