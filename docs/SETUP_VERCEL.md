# Vercel and Windows agent setup

The Vercel project is deployed at
<https://stardew-valley-melonx-ryujinx-sync.vercel.app>. Its production setup
uses a private Vercel Blob store and a Neon Postgres database.

## Public access

The dashboard and synchronization API do not require a login or user API key.
Anyone who has the website URL can view the dashboard and call the API,
including uploading, downloading, and changing cloud save versions. The app
still uses Vercel-managed credentials internally to access its private Blob
store and database; those are not user-facing API keys.

## Vercel resources

The production project is linked to:

- Private Blob store `stardewsync-saves`.
- Neon Postgres database `stardewsync-db` on the free plan.

The Neon and Blob integrations supply `DATABASE_URL` and
`BLOB_READ_WRITE_TOKEN` to the production runtime. The app initializes its
database tables on the first dashboard/API request; the checked-in
[`database/001_initial.sql`](../vercel/database/001_initial.sql) is the
equivalent manual schema.

Deploy code changes from the app directory:

```powershell
Push-Location vercel
npm run check
npm test
npm run build
vercel deploy --prod --yes
Pop-Location
```

## Windows agent

From an elevated PowerShell window in the repository:

```powershell
.\scripts\install.ps1
```

The installer registers the loopback-only local API and, when configured,
the outbound Vercel agent for the current Windows user. No API token or
pairing step is required.

The installer creates:

- `config\stardewsync.local.toml` — local engine settings, ignored by Git.
- `config\vercel-agent.json` — cloud URL and loopback URL, ignored by Git.

Set `cloud_url` in the agent config to:

```text
https://stardew-valley-melonx-ryujinx-sync.vercel.app
```

Keep `local_url` at `http://127.0.0.1:8000`, then rerun the installer to
register/start the agent task. It runs when the current Windows user logs in
and sends outbound HTTPS requests; Vercel never connects to the PC.

## Ryujinx save discovery

Leave `ryujinx_save_root` blank to let StardewSync search the standard
Ryujinx user-data and portable-install locations. If discovery finds multiple
possible installations with no existing Stardew save to distinguish them, it
will report the candidates rather than silently selecting one. An explicit
path can still be set in `config\stardewsync.local.toml` if needed.

## Remaining limitations

The Vercel deployment and its cloud resources are configured, but the
Windows agent has not yet been installed or connected to this PC's Ryujinx
save. No real emulator save or physical iPhone has been tested. Shortcuts
still has no verified unattended read/write access to MeloNX's save folder;
see [iPhone setup status](./SETUP_IPHONE.md).
