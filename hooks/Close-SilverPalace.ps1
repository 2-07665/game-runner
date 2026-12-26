# AUTO-MAS after-task hook for interrupted runs.
$root = Split-Path $PSScriptRoot -Parent
& (Join-Path $root '.venv\Scripts\python.exe') (Join-Path $root 'run.py') sp close
exit $LASTEXITCODE
