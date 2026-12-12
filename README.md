# StardewSync

An in-progress cross-device save-sync system for Stardew Valley on MeloNX
(iPhone) and Ryujinx (Windows). Its design uses a canonical, versioned save
package, a Next.js/Vercel API with private Blob storage and Postgres metadata,
and a Windows agent that connects to Vercel over outbound HTTPS.

## Status: not ready for unattended use

- The canonical package, emulator adapter scaffolding, Vercel API/dashboard,
  Windows cloud agent, and generated-fixture tests are implemented.
- The Vercel app is deployed with private Blob storage and a Neon database.
- The dashboard and sync API are intentionally public and require no user
  login or API key. Anyone with the URL can view and change cloud save data.
- The Windows agent and local service have not been tested end-to-end against
  the deployed environment.
- MeloNX has no verified Shortcuts export/import interface for unattended
  access to its Files save directory. There is no ready-to-import Shortcut.
- No physical iPhone or real MeloNX/Ryujinx save has been tested. Current
  adapter tests use generated fixtures and do not prove emulator compatibility.

Therefore the requested automatic iPhone ↔ PC synchronization is not yet
available. Do not rely on it for real saves without verified device tests.

## Architecture

MeloNX/Ryujinx-native files are normalized into a canonical ZIP package that
preserves the Switch save bytes. Vercel stores canonical versions in private
Blob storage, records version ancestry and activity in Postgres, and presents
a public dashboard. The Windows agent polls Vercel and hands
validated packages to the existing local sync engine, which provides staging,
backup, and conflict safety. The local API binds only to `127.0.0.1`; there is
no inbound internet listener, router forwarding, or PC-hosted TLS requirement.

## Setup documentation

- [Vercel deployment and Windows agent setup](docs/SETUP_VERCEL.md)
- [Canonical save package](docs/CANONICAL_FORMAT.md)
- [iPhone and MeloNX limitations](docs/SETUP_IPHONE.md)
- [MeloNX storage research](docs/IOS_RESEARCH.md)

Vercel's Blob and database credentials are supplied internally by its storage
integrations; no user-facing API tokens are configured.

## Development and tests

Python:

```powershell
python -m pytest
```

Vercel app:

```powershell
Push-Location vercel
npm install
npm run check
npm test
npm run build
Pop-Location
```

The tests use generated save data and test doubles. They are not substitutes
for tests with real emulator saves, a deployed cloud environment, and a
physical iPhone.

No open-source license has been specified.
