# Healthchecks ping URL of each AUTO-MAS queue's check. Read by Heartbeat.ps1.
# Copy this file to heartbeat-urls.psd1 and fill in the URLs. That file is not
# tracked by git: a URL is the key to its check.
@{
    Queue1 = 'https://hc-ping.com/your-check-id'   # first AUTO-MAS queue
    Queue2 = 'https://hc-ping.com/your-check-id'   # second AUTO-MAS queue
}
