# AUTO-MAS runs this after queue 3 (night).
& (Join-Path $PSScriptRoot 'Heartbeat.ps1') -Queue Queue3
exit $LASTEXITCODE
