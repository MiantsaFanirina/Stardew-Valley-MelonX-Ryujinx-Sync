# StardewSync

PC-hosted save management for Stardew Valley Nintendo Switch saves used by
Ryujinx and MeloNX. The Windows service provides an authenticated API,
versioned save storage, backups, conflict handling, and a local dashboard.

## Status and limitations

- The local API, sync engine, backup/restore paths, and safety checks are
  covered by the automated tests.
- No Windows startup task has been installed or tested on this machine.
- Public inbound connectivity has not been tested; direct access requires a
  public address, router/firewall configuration, and trusted TLS. See
  [Direct internet networking](docs/NETWORKING.md).
- No tested iPhone Shortcut is included. Current iOS Shortcuts access to
  MeloNX's save folder is not sufficient for unattended synchronization. See
  [iPhone and MeloNX setup status](docs/SETUP_IPHONE.md) and the
  [MeloNX research](docs/IOS_RESEARCH.md).

Do not rely on this project for unattended remote synchronization until the
network path and iPhone file-access workflow have been verified on your own
devices. It does not use a cloud storage service, VPS, tunnel, or relay.

## Windows setup

Install Python 3.12 or newer, open an elevated PowerShell window in this
directory, and run:

```powershell
.\scripts\install.ps1
```

The installer registers a boot-time scheduled task, configures local paths,
and creates a self-signed certificate for local testing. To request a trusted
Let's Encrypt certificate, first configure direct DNS and port forwarding,
then run:

```powershell
.\scripts\install.ps1 -Domain sync.example.net -Email you@example.net
```

Review the networking and iPhone setup documents before exposing the service
to the internet. Do not publish `config/stardewsync.toml`, TLS keys, tokens,
save files, backups, or logs.

## Tests

Use the project virtual environment or install the development dependencies,
then run:

```powershell
python -m pytest
```

The suite uses generated test saves and does not modify a real farm.

## Project documentation

- [Direct internet networking](docs/NETWORKING.md)
- [iPhone and MeloNX setup status](docs/SETUP_IPHONE.md)
- [MeloNX storage and automation research](docs/IOS_RESEARCH.md)

No open-source license has been specified.
