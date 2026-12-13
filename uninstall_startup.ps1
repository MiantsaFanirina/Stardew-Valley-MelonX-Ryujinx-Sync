# Remove the SwitchSync sign-in task. Save files are not touched.

$ErrorActionPreference = "Stop"
Unregister-ScheduledTask -TaskName "SwitchSync" -Confirm:$false -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName "StardewSync" -Confirm:$false -ErrorAction SilentlyContinue
Write-Output "SwitchSync startup task removed."
