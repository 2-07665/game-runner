# AUTO-MAS runs this before queue 3 (night).
& (Join-Path $PSScriptRoot 'Heartbeat.ps1') -Queue Queue3 -Start
exit $LASTEXITCODE
