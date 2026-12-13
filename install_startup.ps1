# Register SwitchSync to start when you sign in to Windows.
# The task runs the hidden `watch` command. Open the app window any time to
# check games, change settings, or stop background sync.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$exe = Join-Path $root "SwitchSync.exe"

if (Test-Path -LiteralPath $exe) {
    $process = Start-Process -FilePath $exe -ArgumentList "install-startup" `
        -Wait -PassThru -WindowStyle Hidden
    exit $process.ExitCode
}

Push-Location $root
try {
    python -m switchsync install-startup
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
