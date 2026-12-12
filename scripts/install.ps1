#requires -RunAsAdministrator
<#
.SYNOPSIS
    Installs StardewSync's loopback-only API and optional Vercel agent tasks.

.DESCRIPTION
    Removes the legacy inbound firewall rules and server task, installs the
    Python package, and registers tasks for the current Windows user. The
    local API is bound to 127.0.0.1; the Vercel agent makes outbound HTTPS
    requests and requires no user API credentials.
#>
[CmdletBinding()]
param(
    [switch]$NoStart
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $Root ".venv"
$PythonExe = Join-Path $Venv "Scripts\python.exe"
$PythonwExe = Join-Path $Venv "Scripts\pythonw.exe"
$AgentExe = Join-Path $Venv "Scripts\stardewsync-vercel-agent.exe"
$LocalConfig = Join-Path $Root "config\stardewsync.local.toml"
$AgentConfig = Join-Path $Root "config\vercel-agent.json"
$CurrentUser = [Security.Principal.WindowsIdentity]::GetCurrent().Name

function Fail($message) {
    Write-Host "ERROR: $message" -ForegroundColor Red
    exit 1
}

function Register-UserTask($Name, $Executable, $Arguments, $Description) {
    Unregister-ScheduledTask -TaskName $Name -Confirm:$false -ErrorAction SilentlyContinue
    $action = New-ScheduledTaskAction -Execute $Executable -Argument $Arguments -WorkingDirectory $Root
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $CurrentUser
    $principal = New-ScheduledTaskPrincipal -UserId $CurrentUser -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -StartWhenAvailable `
        -RestartCount 999 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -MultipleInstances IgnoreNew `
        -ExecutionTimeLimit ([TimeSpan]::Zero)
    Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trigger `
        -Principal $principal -Settings $settings -Description $Description | Out-Null
}

Write-Host "StardewSync Vercel installer" -ForegroundColor Green
Write-Host "Project: $Root"

Write-Host "`n==> Removing legacy inbound-only setup"
Stop-ScheduledTask -TaskName "StardewSync" -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName "StardewSync" -Confirm:$false -ErrorAction SilentlyContinue
foreach ($ruleName in @("StardewSync HTTPS", "StardewSync ACME")) {
    Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue |
        Remove-NetFirewallRule -ErrorAction SilentlyContinue
}

Write-Host "`n==> Locating Python 3.12+"
$pythonCommand = $null
foreach ($candidate in @("py -3.12", "py -3", "python")) {
    $parts = $candidate.Split(" ")
    $exe = $parts[0]
    $pre = @()
    if ($parts.Length -gt 1) { $pre = $parts[1..($parts.Length - 1)] }
    try {
        $version = & $exe @pre -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and [version]$version -ge [version]"3.12") {
            $pythonCommand = $candidate
            break
        }
    } catch { }
}
if (-not $pythonCommand) {
    Fail "Python 3.12 or newer was not found. Install it from https://www.python.org/downloads/windows/."
}

if (-not (Test-Path $PythonExe)) {
    Write-Host "`n==> Creating the project virtual environment"
    $parts = $pythonCommand.Split(" ")
    $exe = $parts[0]
    $pre = @()
    if ($parts.Length -gt 1) { $pre = $parts[1..($parts.Length - 1)] }
    & $exe @pre -m venv $Venv
    if ($LASTEXITCODE -ne 0) { Fail "Could not create the virtual environment." }
}

Write-Host "`n==> Installing StardewSync"
& $PythonExe -m pip install --upgrade pip --quiet
& $PythonExe -m pip install --quiet -e $Root
if ($LASTEXITCODE -ne 0) { Fail "Dependency installation failed." }

foreach ($directory in @("config", "data", "backups", "logs")) {
    New-Item -ItemType Directory -Force -Path (Join-Path $Root $directory) | Out-Null
}

if (-not (Test-Path $LocalConfig)) {
    $projectPath = $Root.Replace("\", "/")
    $config = @"
[server]
host = "127.0.0.1"
port = 8000
tls_cert = ""
tls_key = ""
max_upload_mb = 256
max_save_files = 500
trust_proxy_headers = false
admin_local_only = true

[saves]
title_id = "0100e65002bb8000"
ryujinx_save_root = ""
native_save_root = ""
active_save_id = ""
ryujinx_user_id = ""
ryujinx_save_slot = "0"
quiet_seconds = 8.0

[sync]
conflict_policy = "preserve"
install_on_upload = true
verify_after_install = true
settle_seconds = 3.0

[backup]
keep_count = 40
keep_days = 30

[paths]
data = "$projectPath/data"
backups = "$projectPath/backups"
logs = "$projectPath/logs"

[database]
path = "$projectPath/data/stardewsync.sqlite3"

[logging]
level = "INFO"
"@
    Set-Content -Path $LocalConfig -Value $config -Encoding UTF8
}

$localServerJson = & $PythonExe -c 'import json,sys,tomllib; f=open(sys.argv[1],"rb"); print(json.dumps(tomllib.load(f)["server"]))' $LocalConfig
if ($LASTEXITCODE -ne 0) { Fail "Could not read the local API settings." }
$localServer = $localServerJson | ConvertFrom-Json
if ($localServer.host -ne "127.0.0.1" -or $localServer.port -ne 8000) {
    Fail "The local API must bind to 127.0.0.1:8000. Correct server.host and server.port in $LocalConfig."
}

if (-not (Test-Path $AgentConfig)) {
    Copy-Item (Join-Path $Root "config\vercel-agent.example.json") $AgentConfig
}

Write-Host "`n==> Registering loopback API for $CurrentUser"
$localArgs = "-m stardewsync --config `"$LocalConfig`" supervise"
Register-UserTask "StardewSync Local API" $PythonwExe $localArgs "Loopback-only StardewSync API"

$agentReady = $false
try {
    $agent = Get-Content -Raw -Path $AgentConfig | ConvertFrom-Json
    $agentReady = (
        $agent.cloud_url -match "^https://[^/]+/?$" -and
        $agent.cloud_url -notmatch "your-project" -and
        $agent.local_url -eq "http://127.0.0.1:8000"
    )
} catch {
    Write-Host "Vercel agent config is not valid JSON yet; the agent task will not be registered." -ForegroundColor Yellow
}

if ($agentReady -and (Test-Path $AgentExe)) {
    Write-Host "`n==> Registering the outbound Vercel agent"
    Register-UserTask "StardewSync Vercel Agent" $AgentExe `
        "--config `"$AgentConfig`"" "Outbound StardewSync Vercel synchronization agent"
} else {
    Unregister-ScheduledTask -TaskName "StardewSync Vercel Agent" -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "`nVercel agent not registered. Configure $AgentConfig, then rerun this installer." -ForegroundColor Yellow
}

if (-not $NoStart) {
    Start-ScheduledTask -TaskName "StardewSync Local API"
    if ($agentReady -and (Test-Path $AgentExe)) {
        Start-ScheduledTask -TaskName "StardewSync Vercel Agent"
    }
}

Write-Host "`nInstallation tasks are registered for the current Windows account." -ForegroundColor Green
Write-Host "  Local API : http://127.0.0.1:8000 (not exposed to the network)"
Write-Host "  Local config: $LocalConfig"
Write-Host "  Agent config: $AgentConfig"
Write-Host "  No router port forwarding or inbound firewall rule is used."
Write-Host "  Tasks start when this Windows user logs in; they do not run as SYSTEM."
