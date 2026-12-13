# SwitchSync

SwitchSync keeps one Nintendo Switch save the same on two devices: **MelonX on
the iPhone** and **Ryujinx on the Windows PC**. It moves saves through the
`switchsave` folder in iCloud Drive, backed by SHA-256 checks and automatic
backups.

It ships as a normal Windows app with an installer, a desktop window, and a
hidden background watcher. After setup you just play: the phone saves, the PC
picks the save up, and the next phone session gets the PC progress back.

## The window

Open **SwitchSync** from the Start menu. The window is the control panel for the
hidden watcher; it is safe to close it while syncing continues.

- **Dashboard** - the live sync state of every game, with the iCloud folder id,
  the Ryujinx folder id, the newest side, changed file counts, and the last sync
  time. The four cards at the top show background sync, whether Ryujinx is open,
  the iCloud connection, and the number of games found.
- **Start sync / Stop** - start or stop the hidden watcher without touching
  Windows settings.
- **Check now** - reads both sides and reports what a sync would do. It never
  changes a save file.
- **Sync now** - copies in both directions immediately, newest side wins, and
  backs up every file it replaces.
- **Get from iPhone / Send to iPhone** - copy one selected game in the direction
  you choose. This is the explicit override when you know which side should win.
- **Backups** - every save that was about to be replaced, every renamed header,
  and every removed duplicate copy, newest first. Double-click a row to open it.
- **Activity log** - the same log the background watcher writes, refreshed while
  the window is open.
- **Settings** - folder pickers for the iCloud export and the Ryujinx data
  folder, auto-detection when a field is empty, delays, poll interval, backups
  kept, free-space guard, process names, title filters, a **Run background
  sync** checkbox, and a **Start SwitchSync when I sign in to Windows**
  checkbox.
- **Setup & help** - the first-time checklist, both iPhone shortcut links, and
  the safety rules in one place.

Closing the window asks whether to keep or stop background sync. Turning off
background sync stops the watcher but leaves the sign-in task installed, so it
starts again at the next sign-in unless you also clear the startup checkbox.

## How it decides what to copy

Saves are matched by the game title stored inside each save, not by the numbered
folder name. SwitchSync reads the 512-byte `ExtraData0` header: the first 8 bytes
are the Switch title id, byte `0x20` is the save type, and bytes `0x22-0x23` are
the save index. A game can have more than one save, and each is paired on its
own.

| When | What happens |
| --- | --- |
| Ryujinx opens | Pulls the iCloud save only if that copy is the newest. Never pushes. |
| Ryujinx runs | Touches no save file. The game is writing them. |
| Ryujinx closes | Pushes the PC save only if that copy is the newest. Never pulls. |
| Ryujinx is closed | Checks both sides every 15 seconds, so a save from the phone arrives without opening a game. |
| One side has the game | Creates the missing folder and copies the save into it. |
| A header is renamed, e.g. `ExtraData0(1)` | Reads it anyway, restores the plain name, and keeps the old header in `backups\renamed-headers`. |
| A numbered file matches the plain file | Moves the duplicate into `backups`. A differing numbered file is left alone. |
| Both sides changed since the last sync | The newest copy wins and the other is backed up first. |
| An iCloud file is still downloading | Copies nothing. A placeholder is never written over a real save. |

Content is compared with SHA-256, so a save is copied only when something inside
it really changed. File times choose which copy wins when the two sides differ;
they never decide whether to copy. Every write goes through a temporary file,
is verified, and replaces the old copy only after a backup. A failed copy is
rolled back. A copy is refused if less than 200 MB would remain free. Only one
SwitchSync watcher runs at a time.

## What it needs

- Windows 10 or 11 (x64, x86, or Windows 11 on ARM).
- Ryujinx, with each game played once so a save folder exists.
- iCloud for Windows, signed in with the same Apple ID as the phone, with a
  top-level `switchsave` folder inside iCloud Drive.
- One of the installers below, or Python 3.10+ to run from source.

## Install

Download the installer for the PC from the
[releases page](https://github.com/MiantsaFanirina/SwitchSync/releases):

| File | Use it on |
| --- | --- |
| `SwitchSync-Setup-x64.exe` | Most Windows 10 and 11 PCs (Intel or AMD 64-bit). |
| `SwitchSync-Setup-x86.exe` | 32-bit Windows 10, or a 32-bit-only PC. |
| `SwitchSync-Setup-ARM64.exe` | Windows 11 on ARM (Snapdragon, Surface Pro X, etc.). |

The ARM64 installer contains the x64 build and runs it through the x64 emulation
built into Windows 11 ARM. A native ARM64 build is not produced because
PyInstaller cannot cross-compile ARM64 on an x64 build machine. On ARM64 Windows
11 this is fully supported; on older ARM Windows it is not.

Run the installer and choose:

- **Create a desktop shortcut** (optional).
- **Start SwitchSync when I sign in to Windows** (recommended). This registers a
  per-user Task Scheduler task named `SwitchSync` that runs the hidden watcher.

The installer does not need administrator rights. It installs under
`%LOCALAPPDATA%\Programs\SwitchSync` and keeps `config.json`, `logs`, `state`,
and `backups` there. Uninstalling stops the watcher and removes the sign-in
task; it never deletes your saves, backups, or settings.

The portable alternative is `dist\x64\SwitchSync.exe` (or the x86 build) with
`config.json` beside it. Run `SwitchSync.exe install-startup` to register the
task by hand.

## First-time setup

Do these three things in order.

### 1. The iPhone

Install both shortcuts in the iOS **Shortcuts** app. Tap each link on the phone
and choose **Add Shortcut**:

- [AutoSyncMelonX](https://www.icloud.com/shortcuts/c886abf067454190a38b3d2f8f49ef68)
  - runs **when MelonX opens**. It brings the newest save from iCloud onto the
  phone before you play.
- [AutoUploadMelonX](https://www.icloud.com/shortcuts/e7b05fccf32f4676a5d094bf49b20fb7)
  - runs **when MelonX closes**. It sends the phone save to iCloud so the PC can
  pick it up.

Then create the shared folder:

1. Open the **Files** app and go to **iCloud Drive**.
2. Create a folder named exactly `switchsave` - lowercase, no space - at the top
   level of iCloud Drive, not inside another folder.

If a shortcut does not run automatically, add it to the MelonX open/close
automation in the Shortcuts app, or run it by hand around each session. Open each
shortcut once and check its steps so you know which folder it reads and writes.

### 2. iCloud Drive on Windows

Install **iCloud for Windows**, sign in with the same Apple ID, and turn on
**iCloud Drive**. When `switchsave` appears in File Explorer, right-click it and
choose **Always keep on this device**. SwitchSync can only read files that iCloud
has downloaded to the PC; it never copies a file that exists only in the cloud.

### 3. SwitchSync

1. Open SwitchSync. The first scan may take a moment.
2. Open **Settings**. Both folder fields show what auto-detection found. Use
   **Browse** to correct either one, then **Save settings**.
3. On the Dashboard, click **Check now** to confirm every game is paired.
4. In **Settings**, turn on **Start SwitchSync when I sign in to Windows** if the
   installer did not already do it.
5. Turn on **Run background sync** (or click **Start sync** on the Dashboard).

Now play. Close Ryujinx when you stop playing so the newest save can go to
iCloud.

## Daily use

- **Phone → PC:** play in MelonX, close it so **AutoUploadMelonX** uploads the
  save. The PC watcher checks every 15 seconds; the save appears in Ryujinx
  without opening the app.
- **PC → phone:** close Ryujinx after playing. The watcher pushes the PC save to
  iCloud. **AutoSyncMelonX** puts it back on the phone the next time MelonX
  opens.
- **Unsure which side is right:** open SwitchSync, select the game, and use
  **Get from iPhone** or **Send to iPhone**. Close Ryujinx first. The replaced
  copy is backed up.

## Settings

`config.json` sits next to the program. An empty folder path means "find it
automatically". The Settings page writes this file for you.

```json
{
  "icloud_switchsave": "",
  "ryujinx_data": "",
  "ryujinx_process_names": ["Ryujinx.exe", "Ryujinx.Ava.exe"],
  "open_delay_seconds": 8,
  "close_delay_seconds": 5,
  "poll_interval_seconds": 3,
  "idle_check_seconds": 15,
  "backup_history": 5,
  "sync_title_ids": [],
  "state_file": "state/sync_state.json",
  "log_file": "logs/sync.log",
  "backup_dir": "backups",
  "stop_file": "state/stop.request",
  "minimum_free_bytes": 209715200
}
```

- `icloud_switchsave` - the folder that holds `save`. Auto-detected under
  `%USERPROFILE%\iCloudDrive\switchsave`, `%USERPROFILE%\iCloud Drive\switchsave`,
  or `iCloudDrive\switchsave` on any drive.
- `ryujinx_data` - the Ryujinx user-data folder. Auto-detected under
  `%APPDATA%\Ryujinx` or `%LOCALAPPDATA%\Ryujinx`, including portable installs.
- `SWITCHSYNC_ICLOUD` / `SWITCHSYNC_RYUJINX` - environment variables that
  override the two paths.
- `ryujinx_process_names` - program names that mean "Ryujinx is open".
- `open_delay_seconds` / `close_delay_seconds` - wait for Ryujinx to finish
  writing before a check.
- `poll_interval_seconds` - how often process state is polled.
- `idle_check_seconds` - how often both sides are checked while Ryujinx is
  closed.
- `backup_history` - backups kept per game.
- `sync_title_ids` - title ids to handle. Empty means every game.
- `stop_file` - the file the window creates to ask the watcher to stop.
- `minimum_free_bytes` - free space that must remain after a copy.

## The iPhone shortcuts

| Shortcut | When it runs | What it does |
| --- | --- | --- |
| [AutoSyncMelonX](https://www.icloud.com/shortcuts/c886abf067454190a38b3d2f8f49ef68) | MelonX opens | Copies the newest save from `switchsave` into MelonX before play. |
| [AutoUploadMelonX](https://www.icloud.com/shortcuts/e7b05fccf32f4676a5d094bf49b20fb7) | MelonX closes | Copies the MelonX save into `switchsave` so the PC can pick it up. |

The PC side works whether or not the shortcuts run automatically; they only
decide how fresh the phone copy is around a session.

## Commands

Run these from the program folder, or use `SwitchSync.exe` instead of
`python -m switchsync`.

```powershell
python -m switchsync gui            # open the window (the exe default)
python -m switchsync watch          # run the hidden watcher in this console
python -m switchsync inspect        # show folders and save pairing
python -m switchsync dry-run        # show what a session would do, change nothing
python -m switchsync dedupe         # list numbered copies that repeat a plain file
python -m switchsync dedupe --apply # move those copies into backups
python -m switchsync adopt --direction pull --title <title id>  # iCloud wins, now
python -m switchsync adopt --direction push --title <title id>  # PC wins, now
python -m switchsync stop           # ask the watcher to stop
python -m switchsync install-startup
python -m switchsync uninstall-startup
python -m switchsync startup-status
```

`install_startup.ps1` and `uninstall_startup.ps1` in the program folder call the
same commands. The sign-in task runs `SwitchSync.exe watch`.

## Files the app keeps

- `logs\sync.log` - every check, copy, backup, and error.
- `state\sync_state.json` - the last synchronized version of each save. Delete it
  to start the baseline over; the next check rebuilds it without copying.
- `state\stop.request` - a one-shot request the window writes to stop the
  watcher. The watcher deletes it on exit.
- `backups\` - replaced saves, renamed headers, and moved duplicates. Old
  per-game backups are pruned to `backup_history`; header and duplicate
  archives are kept.

## Build from source

```powershell
python -m pip install pyinstaller
python -m PyInstaller --onefile --windowed --name SwitchSync `
    --icon assets\switchsync.ico --add-data "assets\switchsync.ico;." `
    --distpath dist --workpath build --specpath build run_sync.py
```

`SwitchSync.exe` with no argument opens the window; `SwitchSync.exe watch` is
the hidden watcher that the sign-in task runs.

To build all three installers on one machine you need 64-bit Python 3.12,
32-bit Python 3.12 in `%LOCALAPPDATA%\Programs\Python\Python312-32`, and Inno
Setup 6:

```powershell
winget install JRSoftware.InnoSetup
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

The script writes `dist\x64`, `dist\x86`, and three installers in
`installer\output`. The ARM64 installer uses the x64 payload under Windows 11
emulation, as described above.

## Troubleshooting

- **A game is missing.** Start it once in Ryujinx so its save folder exists, or
  use the phone once so the iCloud export exists. Then click **Refresh**.
- **"Could not find the iCloud switchsave folder".** Check the folder name in
  Explorer, then choose it in **Settings → Browse**.
- **"Could not find Ryujinx user data".** Run Ryujinx once, then choose the
  folder that contains `bis\user\save` in Settings.
- **A phone save is not on the PC yet.** Open iCloud Drive, right-click
  `switchsave`, choose **Always keep on this device**, and wait for the download.
  SwitchSync deliberately waits instead of copying a cloud placeholder.
- **The wrong side won.** The newest copy wins. Restore from **Backups**, or use
  **Get from iPhone / Send to iPhone** to force one side.
- **Nothing happens while Ryujinx runs.** That is intentional; the game holds the
  save files.
- **Background sync stopped after a settings change.** Use **Restart background
  sync** on the Settings page, or **Start sync** on the Dashboard.
- **The window is already open.** Only one window runs at a time; the second copy
  says so and exits.

## Tests

```powershell
python -m pytest -q
```

## Support SwitchSync

SwitchSync is free and open source, and it is open to any contributor. If it
helped you, buying me a coffee would help keep it going:

https://buymeacoffee.com/miantsafanirina
