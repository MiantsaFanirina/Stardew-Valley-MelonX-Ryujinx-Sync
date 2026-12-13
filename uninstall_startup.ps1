# Ask the watcher to stop, then remove the SwitchSync sign-in task.
# Save files, logs, settings, and backups are not touched.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$exe = Join-Path $root "SwitchSync.exe"

if (Test-Path -LiteralPath $exe) {
    Start-Process -FilePath $exe -ArgumentList "stop" `
        -Wait -WindowStyle Hidden | Out-Null
    $process = Start-Process -FilePath $exe -ArgumentList "uninstall-startup" `
        -Wait -PassThru -WindowStyle Hidden
    exit $process.ExitCode
}

Push-Location $root
try {
    python -m switchsync stop | Out-Null
    python -m switchsync uninstall-startup
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
