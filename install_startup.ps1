# Register the synchronizer to start when you sign in to Windows.
# It runs the built SwitchSync.exe hidden. With no argument the exe starts the watcher:
# it copies saves when Ryujinx opens and when it closes.
# Run uninstall_startup.ps1 to remove it.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$exe = Join-Path $root "SwitchSync.exe"
if (-not (Test-Path -LiteralPath $exe)) {
    throw "SwitchSync.exe was not found in $root. Build it first with: python -m PyInstaller --onefile --noconsole --name SwitchSync run_sync.py"
}

$action = New-ScheduledTaskAction -Execute $exe -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1)
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

# Remove the old pythonw task from earlier versions, if it is still there.
Unregister-ScheduledTask -TaskName "StardewSync" -Confirm:$false -ErrorAction SilentlyContinue

Register-ScheduledTask `
    -TaskName "SwitchSync" `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Description "Sync MelonX iCloud saves with Ryujinx when Ryujinx opens and closes." `
    -Force | Out-Null

Write-Output "SwitchSync is scheduled to start at sign-in."
Write-Output "Program: $exe"
Write-Output "Log: $root\logs\sync.log"
