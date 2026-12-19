# AUTO-MAS runs this after queue 1.
& (Join-Path $PSScriptRoot 'Heartbeat.ps1') -Queue Queue1
exit $LASTEXITCODE
