# Copy the newest prices from your local price database to the site's server, set up its database, or
# read saved chats, contact messages or usage numbers.
# Opens an SSH tunnel to the server's PostgreSQL for the length of the command.
#
#   deploy\refresh-remote.ps1 -Server ubuntu@1.2.3.4 -Key C:\path\key.pem -Task remote-init      once
#   deploy\refresh-remote.ps1 -Server ubuntu@1.2.3.4 -Key C:\path\key.pem                        every day
#   deploy\refresh-remote.ps1 -Server ubuntu@1.2.3.4 -Key C:\path\key.pem -Task remote-history   once: earlier prices
#   deploy\refresh-remote.ps1 -Server ubuntu@1.2.3.4 -Key C:\path\key.pem -Task chats            or feedback, or stats
#   ... -Task feedback -Options --delete,12        extra options for those three tools and remote-history
param(
    [Parameter(Mandatory)][string]$Server,
    [string]$Key,
    [ValidateSet("remote-init", "remote-refresh", "remote-history", "chats", "feedback", "stats")][string]$Task = "remote-refresh",
    [string[]]$Options = @()
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot
$sshArgs = @("-N", "-L", "5441:127.0.0.1:5432", "-o", "ExitOnForwardFailure=yes", "-o", "StrictHostKeyChecking=accept-new")
if ($Key) { $sshArgs += @("-i", $Key) }
$sshArgs += $Server
$tunnel = Start-Process ssh -ArgumentList $sshArgs -PassThru -WindowStyle Hidden
try {
    $up = $false
    for ($i = 0; $i -lt 20 -and -not $up; $i++) {
        Start-Sleep 1
        $client = New-Object System.Net.Sockets.TcpClient
        try { $client.Connect("127.0.0.1", 5441); $up = $true } catch { } finally { $client.Close() }
    }
    if (-not $up) { throw "The SSH tunnel didn't open." }
    if ($Task -in "chats", "feedback", "stats") { & "$root\.venv\Scripts\python.exe" "$root\tools\$Task.py" --remote @Options }
    else { & "$root\.venv\Scripts\python.exe" "$root\tools\site_db.py" $Task @Options }
    if ($LASTEXITCODE) { throw "$Task failed." }
} finally {
    Stop-Process -Id $tunnel.Id -Force -ErrorAction SilentlyContinue
}
