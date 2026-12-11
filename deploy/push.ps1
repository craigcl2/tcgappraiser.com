# Upload the site to the server and update it. Run from anywhere; uses the last commit, so commit first.
#
#   deploy\push.ps1 -Server ubuntu@1.2.3.4 -Key C:\path\key.pem -FirstTime     once: installs the server software
#   deploy\push.ps1 -Server ubuntu@1.2.3.4 -Key C:\path\key.pem -Env data\server.env    once: sends the settings file
#   deploy\push.ps1 -Server ubuntu@1.2.3.4 -Key C:\path\key.pem                every update
param(
    [Parameter(Mandatory)][string]$Server,
    [string]$Key,
    [switch]$FirstTime,
    [string]$Env,
    [string]$Domain = "tcgappraiser.com"
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot
$keyArgs = @()
if ($Key) { $keyArgs = @("-i", $Key) }
$sshOptions = @("-o", "StrictHostKeyChecking=accept-new")

if ($Env) {
    scp @keyArgs @sshOptions $Env "${Server}:/tmp/site.env"
    if ($LASTEXITCODE) { throw "Couldn't upload the settings file." }
    ssh @keyArgs @sshOptions $Server "sudo install -m 600 -o tcg -g tcg /tmp/site.env /opt/tcgappraiser/.env && rm /tmp/site.env"
    if ($LASTEXITCODE) { throw "Couldn't install the settings file. Run with -FirstTime first." }
    Write-Host "Settings installed. Add the Bedrock key on the server: sudo nano /opt/tcgappraiser/.env"
    return
}

$archive = Join-Path $env:TEMP "tcgappraiser.tgz"
git -C $root archive --format=tar.gz -o $archive HEAD
if ($LASTEXITCODE) { throw "git archive failed." }
scp @keyArgs @sshOptions $archive "${Server}:/tmp/tcgappraiser.tgz"
if ($LASTEXITCODE) { throw "Couldn't upload the site." }

$steps = @(
    "rm -rf /tmp/site && mkdir /tmp/site && tar -xzf /tmp/tcgappraiser.tgz -C /tmp/site",
    "sed -i 's/\r$//' /tmp/site/deploy/server/*.sh"
)
if ($FirstTime) { $steps += "sudo bash /tmp/site/deploy/server/setup.sh" }
$steps += "sudo rm -rf /opt/tcgappraiser/app && sudo mkdir -p /opt/tcgappraiser/app && sudo cp -a /tmp/site/. /opt/tcgappraiser/app/"
if (-not $FirstTime) { $steps += "sudo env DOMAIN=$Domain bash /opt/tcgappraiser/app/deploy/server/update.sh" }
ssh @keyArgs @sshOptions $Server ($steps -join " && ")
if ($LASTEXITCODE) { throw "The server step failed." }
if ($FirstTime) { Write-Host "Server software installed. Next: set up the database (README, 'Hosting on AWS')." }
