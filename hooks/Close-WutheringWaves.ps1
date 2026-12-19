# AUTO-MAS after-task hook: Wuthering Waves and ok-ww may not stay open, whatever happened.
$root = Split-Path $PSScriptRoot -Parent
& (Join-Path $root '.venv\Scripts\python.exe') (Join-Path $root 'run.py') ww close
exit 0
