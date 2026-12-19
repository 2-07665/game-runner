# Healthchecks pings for the AUTO-MAS queues. One check per queue.
# AUTO-MAS runs the small Heartbeat-Queue<N>-Start.ps1 / Heartbeat-Queue<N>-End.ps1 files;
# they call this file. Start = "the queue has started", End = "the queue has ended".
# Healthchecks alerts when a start is not followed by an end within the grace time.
# The pings say nothing about task success. The URLs are kept out of git, in heartbeat-urls.psd1.
param(
    [Parameter(Mandatory)][string]$Queue,
    [switch]$Start,
    [switch]$DryRun
)

# The ping URL of each queue's check is in heartbeat-urls.psd1, next to this file.
# To add a queue: add a line there and copy two entry files.
$urlFile = Join-Path $PSScriptRoot 'heartbeat-urls.psd1'
if (-not (Test-Path $urlFile)) {
    Write-Error "Missing $urlFile. Copy heartbeat-urls.example.psd1 and fill in the URLs."
    exit 1
}
$checks = Import-PowerShellDataFile $urlFile

$name = if ($Start) { 'start' } else { 'end' }
$url = $checks[$Queue]
if (-not $url) {
    Write-Error "No heartbeat URL is set for queue '$Queue' in $PSCommandPath."
    exit 1
}
if ($Start) { $url = "$url/start" }

if ($DryRun) {
    Write-Output "Dry run: would send the $name signal for queue '$Queue'."
    exit 0
}

foreach ($attempt in 1..3) {
    try {
        $response = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 15
        Write-Output "Heartbeat $name signal for '$Queue' sent (HTTP $($response.StatusCode))."
        exit 0
    } catch {
        Write-Output "Heartbeat $name signal for '$Queue', attempt $attempt failed: $($_.Exception.Message)"
        Start-Sleep -Seconds 5
    }
}
Write-Error "Heartbeat $name signal for '$Queue' failed after 3 attempts."
exit 1
