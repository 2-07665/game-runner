# AUTO-MAS after-task hook: Azur Promilia, ok-ap and AutoPilot may not stay open, whatever happened.
$root = Split-Path $PSScriptRoot -Parent
& (Join-Path $root '.venv\Scripts\python.exe') (Join-Path $root 'run.py') ap close
exit 0
