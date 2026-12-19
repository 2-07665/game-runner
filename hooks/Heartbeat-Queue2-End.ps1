# AUTO-MAS runs this after queue 2.
& (Join-Path $PSScriptRoot 'Heartbeat.ps1') -Queue Queue2
exit $LASTEXITCODE
