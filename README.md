# SwitchSync

> **SwitchSync is free and open source, and it is open to any contributor.**
> If it helped you, [buy me a coffee](https://buymeacoffee.com/miantsafanirina)
> to help keep it going.

**One save. Two devices. No more copying folders by hand.**

SwitchSync keeps your Nintendo Switch game progress in sync between **MelonX on
your iPhone** and **Ryujinx on your Windows PC**. It moves the save through the
`switchsave` folder in iCloud Drive, so you can play on the phone, come home, and
continue on the PC.

[![Latest release](https://img.shields.io/github/v/release/MiantsaFanirina/SwitchSync?label=latest%20release&color=2ea44f)](https://github.com/MiantsaFanirina/SwitchSync/releases/latest)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?logo=windows&logoColor=white)
![iPhone](https://img.shields.io/badge/iPhone-MelonX-000000?logo=apple&logoColor=white)
![Free](https://img.shields.io/badge/price-free-2ea44f)

**New here? [Start with the quick start](#quick-start).**

**Jump to:** [Quick start](#quick-start) | [Tour of the window](#a-tour-of-the-window) |
[Download](#step-1-install-switchsync) |
[iPhone setup](#step-2-set-up-your-iphone) | [iCloud on Windows](#step-3-put-icloud-drive-on-your-pc) |
[First sync](#step-4-do-the-first-sync) | [Daily use](#daily-use) |
[Troubleshooting](#troubleshooting) | [FAQ](#frequently-asked-questions)

## What SwitchSync does

You play the same game in two places. SwitchSync keeps both copies together:

| On your iPhone | In iCloud Drive | On your Windows PC |
| --- | --- | --- |
| MelonX writes the save | `switchsave` holds the newest copy | Ryujinx picks it up |
| MelonX reads the save | `switchsave` holds the PC progress | Ryujinx writes the save |

You do not need to remember which folder belongs to which game. SwitchSync reads
the game title inside the save and matches the two copies automatically.

```mermaid
flowchart LR
    phone["MelonX on iPhone"]
    cloud["iCloud Drive<br/>switchsave"]
    pc["Ryujinx on Windows"]

    phone -->|"AutoUploadMelonX<br/>when MelonX closes"| cloud
    cloud -->|"SwitchSync<br/>within 15 seconds"| pc
    pc -->|"SwitchSync<br/>when Ryujinx closes"| cloud
    cloud -->|"AutoSyncMelonX<br/>when MelonX opens"| phone
```

## A tour of the window

The window is dark, with an icon rail on the left and six pages:

| Page | What it is for |
| --- | --- |
| **Home** | The one game you are looking at, the sync controls, and the last activity. |
| **Library** | Every game as a cover, with filters and a details panel. |
| **Activity** | A plain list of every check, copy, backup, and error. |
| **Backups** | Copies kept from before a save was replaced. Older copies rotate out automatically. |
| **Settings** | The folder paths, the artwork key, the startup checkbox, and the background-sync controls. |
| **Help** | The first-time checklist and both iPhone shortcut links. |

The top bar always shows three live states: is the watcher syncing, is Ryujinx
open, and is iCloud ready. The mark on the left is the app icon: two arrows that
swap, one save between two devices.

### Home

Home shows the selected game with its large cover, its state, both folder paths,
and the buttons for that game: **Get from iPhone**, **Send to iPhone**, and
**Open PC folder**. Next to it are the controls: **Start sync**, **Stop**,
**Check now**, **Sync now**, and **Rescan games**.

### Library

Library shows one card per game: the cover from SteamGridDB, the real game icon,
the state, and which devices hold the save. Select a card to fill the details
panel on the right. Double-click a card to open its folder.

Above the covers are filters:

| Filter | Shows |
| --- | --- |
| **All** | Every game SwitchSync found. |
| **Both emulators** | Games that exist on the iPhone and on the PC. |
| **One side only** | Games that exist on one device only, so the other folder can be made. |
| **Synced** | Games whose two copies already match. |
| **Not synced** | Games with a newer side, or a save that still needs a copy. |

A search box on the right finds one game by name or title id.

The app ships with its own [SteamGridDB](https://www.steamgriddb.com/profile/preferences/api)
key, so covers work on a fresh install. You can paste a different key in
**Settings > Artwork**. Covers and icons are downloaded once and kept in
`state\artwork`.

## Before you begin

You need all of these:

- [ ] A Windows 10 or Windows 11 PC.
- [ ] Ryujinx installed, with each game opened once so a save folder exists.
- [ ] iCloud for Windows signed in with the same Apple ID as the iPhone.
- [ ] MelonX and the iOS Shortcuts app on the iPhone.
- [ ] About 15 minutes for the one-time setup.

> **Use the same Apple ID on both devices.** SwitchSync uses your own iCloud
> Drive. It does not create an account, and it does not send saves to any other
> server.

## Quick start

Do these five steps once. After that, you only need to play and close your games
normally.

| Step | What you do | Time |
| --- | --- | --- |
| 1 | [Install SwitchSync](#step-1-install-switchsync) | 2 minutes |
| 2 | [Install the two iPhone shortcuts](#step-2-set-up-your-iphone) | 5 minutes |
| 3 | [Turn on iCloud Drive on the PC](#step-3-put-icloud-drive-on-your-pc) | 3 minutes |
| 4 | [Open SwitchSync and start syncing](#step-4-do-the-first-sync) | 2 minutes |
| 5 | [Play normally](#daily-use) | every day |

## Step 1: Install SwitchSync

### Which file do I need?

Choose the download for your PC. If you are not sure, choose the **x64** file.
Most Windows 10 and Windows 11 computers are x64.

| Your PC | Download |
| --- | --- |
| **Most people:** Windows 10 or 11, Intel or AMD 64-bit | **[Download x64](https://github.com/MiantsaFanirina/SwitchSync/releases/latest/download/SwitchSync-Setup-x64.exe)** |
| 32-bit Windows 10, or an older 32-bit-only PC | **[Download x86](https://github.com/MiantsaFanirina/SwitchSync/releases/latest/download/SwitchSync-Setup-x86.exe)** |
| Windows 11 on ARM (Snapdragon, Surface Pro X, and similar) | **[Download ARM64](https://github.com/MiantsaFanirina/SwitchSync/releases/latest/download/SwitchSync-Setup-ARM64.exe)** |

The ARM64 installer contains the x64 app and runs it through the built-in
Windows 11 emulation. This is fully supported on Windows 11 ARM.

### Run the installer

1. Open the downloaded file.
2. If Windows shows a blue **"Windows protected your PC"** message, click
   **More info**, then **Run anyway**. The installer is not code-signed, so
   Windows is being careful with a new app.
3. Windows asks for administrator rights. Choose **Yes**. SwitchSync always
   runs with administrator rights, so it can read both save folders and start
   its own background watcher.
4. Leave **Start SwitchSync when I sign in to Windows** checked. This is
   recommended so background sync starts by itself.
5. **Create a desktop shortcut** is optional. Choose it if you like opening apps
   from the desktop.
6. Click **Install**, then **Finish**.

SwitchSync opens after installation. The app always runs with administrator
rights, because it reads and writes both save folders and starts its hidden
watcher. Windows asks once more the first time you open it from the Start menu.

> If you close the installer and do not see the app, open **SwitchSync** from the
> Start menu.

## Step 2: Set up your iPhone

This is the part that connects MelonX to iCloud Drive.

### Install the two shortcuts

Open these links on the iPhone. Tap **Add Shortcut** on each page.

| Shortcut | When it runs | What it does |
| --- | --- | --- |
| **[AutoSyncMelonX](https://www.icloud.com/shortcuts/c886abf067454190a38b3d2f8f49ef68)** | MelonX opens | Brings the newest iCloud save onto the phone |
| **[AutoUploadMelonX](https://www.icloud.com/shortcuts/e7b05fccf32f4676a5d094bf49b20fb7)** | MelonX closes | Sends the phone save to iCloud |

### Create the shared folder

1. Open the **Files** app on the iPhone.
2. Go to **iCloud Drive**.
3. Create a folder named exactly `switchsave`.
4. Use lowercase letters and no spaces. Put it at the top level of iCloud
   Drive, not inside another folder.

### Make the shortcuts run automatically

The shortcuts are ready, but iOS still needs permission to run them when MelonX
opens and closes. Add two automations in the **Shortcuts** app:

1. Open **Shortcuts** and tap **Automation**.
2. Tap **+** or **New Automation**.
3. Choose **App**.
4. Choose **MelonX**, then choose **Is Opened**.
5. Add the action **AutoSyncMelonX**.
6. Turn off **Ask Before Running**, or choose **Run Immediately**.
7. Tap **Done**.
8. Repeat the same steps with **Is Closed** and **AutoUploadMelonX**.

Open each shortcut once by hand and allow access to iCloud Drive if iOS asks.
That first run gives the shortcut permission to read and write the folder.

> **Short version:** MelonX opens = download the save. MelonX closes = upload the
> save. SwitchSync handles the PC side.

## Step 3: Put iCloud Drive on your PC

1. Install **iCloud for Windows** from Apple if it is not already installed.
2. Sign in with the **same Apple ID** as the iPhone.
3. Turn on **iCloud Drive** and click **Apply**.
4. Open **File Explorer**. In the left sidebar, open **iCloud Drive**.
5. Find the `switchsave` folder you created on the iPhone.
6. Right-click `switchsave` and choose **Always keep on this device**.

That last step matters. SwitchSync will not copy a file that is still only in the
cloud. It waits until iCloud has downloaded the real file to the PC.

If `switchsave` is not in iCloud Drive yet, open iCloud Drive on the phone once,
or create the folder at the top level of iCloud Drive.

## Step 4: Do the first sync

1. Open **SwitchSync** from the Start menu.
2. Wait for the first scan to finish. It may take a few seconds.
3. Open **Settings**.
4. Look at the two folder fields. SwitchSync fills them automatically when it
   finds the folders.
5. If a field is empty or wrong, click **Browse** and choose the folder yourself.
   - **iCloud folder:** the folder that contains the `save` folder, usually
     `iCloud Drive\switchsave`.
   - **Ryujinx folder:** the Ryujinx user data folder that contains
     `bis\user\save`.
6. Click **Save settings**.
7. Go back to **Dashboard** and click **Check now**. This only reads the folders;
   it does not copy anything.
8. Click **Start sync**.
9. Make sure **Start SwitchSync when I sign in to Windows** is on in Settings.

You should see:

- The **Background sync** card say it is running.
- Your games listed on the Dashboard.
- A recent message in **Activity log**.

You can close the window now. The close (X) button hides the window to the
system tray, and syncing continues in the background. To open the window
again, click the SwitchSync icon in the tray. To stop the app completely,
right-click that icon and choose **Exit**.

## Daily use

Once setup is done, you do not need to open SwitchSync again.

### Play on the iPhone

1. Open **MelonX**. AutoSyncMelonX brings the newest save from iCloud onto the
   phone.
2. Play.
3. **Close MelonX** when you finish. AutoUploadMelonX sends the save to iCloud.
4. The PC picks it up within about 15 seconds if SwitchSync is running.

### Play on the PC

1. Open **Ryujinx** and play.
2. **Close Ryujinx** when you finish. SwitchSync sends the PC save to iCloud.
3. The next time you open MelonX, AutoSyncMelonX brings that save onto the phone.

### The three golden rules

1. **Close the game before switching devices.** Give the save a moment to move.
2. **Do not play the same save on both devices at the same time.** The newest
   copy wins, and you do not want to overwrite progress by accident.
3. **Leave the PC on long enough to sync.** If the PC was asleep or off, it
   catches up the next time it is on and iCloud has downloaded the save.

### What the buttons do

| Button | What it does | When to use it |
| --- | --- | --- |
| **Start sync** | Starts the hidden background watcher | After setup, or after stopping it |
| **Stop** | Stops the background watcher | When you want to pause syncing |
| **Check now** | Reads both sides and reports what would happen | When something looks wrong |
| **Sync now** | Copies in both directions right away, newest wins | When you do not want to wait |
| **Get from iPhone** | Copies the selected game from iCloud to Ryujinx | When the phone has the save you want |
| **Send to iPhone** | Copies the selected game from Ryujinx to iCloud | When the PC has the save you want |
| **Rescan games** | Reads both save folders again, header by header, and repairs a renamed header | When a game that exists on both devices is missing from the list |
| **Refresh** | Scans the folders again | After adding a game or changing a path |
| **Backups** | Shows copies made before a save was replaced | When you need to restore an older save |
| **Activity log** | Shows what SwitchSync is doing | When you want to check that it is working |

## Is it safe?

Yes. SwitchSync is built to protect the save you already have:

- **A backup is made before a save is replaced.** Open **Backups** to restore it.
- **Every copy is checked.** SwitchSync compares file contents and verifies the
  new copy before finishing.
- **A failed copy is rolled back.** You do not lose the old save if a copy fails.
- **Nothing is copied while Ryujinx is running.** The game needs to write its own
  files.
- **A cloud placeholder is never used.** SwitchSync waits until iCloud has the
  real file on the PC.
- **Only one copy of SwitchSync runs at a time.** Two watchers cannot fight over
  the same save.
- **Your saves stay in your iCloud Drive and on your PC.** SwitchSync does not
  send them anywhere else.

If the wrong side ever wins, open **Backups**, restore the copy you want, or use
**Get from iPhone** / **Send to iPhone** to choose the side yourself.

## Troubleshooting

### The installer will not run

Windows may show **"Windows protected your PC"**. Click **More info**, then
**Run anyway**. The installer is not signed, so Windows is being cautious about a
new app.

### SwitchSync cannot find the iCloud folder

1. Open **File Explorer** and find `iCloud Drive\switchsave`.
2. Make sure the folder name is exactly `switchsave`, with no capital letters and
   no space.
3. In SwitchSync, open **Settings**, click **Browse** next to the iCloud field,
   and choose `switchsave`.
4. Click **Save settings**, then **Restart background sync**.

### SwitchSync cannot find Ryujinx

1. Open Ryujinx once so it creates its user data folder.
2. In SwitchSync, open **Settings** and click **Browse** next to the Ryujinx
   field.
3. Choose the folder that contains `bis\user\save`.
4. Click **Save settings**, then **Restart background sync**.

### A game is missing from the list

1. Open the game in Ryujinx once so its save folder exists.
2. If the save is only on the phone, open MelonX once and let AutoUploadMelonX
   upload it.
3. Wait for iCloud to download the folder.
4. Click **Rescan games** in SwitchSync. It reads both save folders again, file
   by file, and repairs a header that iCloud renamed.

A game is paired by the title id inside the save. The user id and the save type
may differ between MelonX and Ryujinx, so those do not stop a pair. If one game
is still missing, set the **Both emulators** filter: a save that exists on both
devices is listed there.

### The phone save is not on the PC yet

Open **iCloud Drive** in File Explorer, right-click `switchsave`, and choose
**Always keep on this device**. Then wait for the download to finish. SwitchSync
will copy it after the real file is on the PC.

### Nothing happens while Ryujinx is open

That is intentional. SwitchSync never copies files while the game is running.
Close Ryujinx and it will sync the save.

### Background sync stopped after I changed settings

Open **Settings** and click **Restart background sync**. You can also click
**Start sync** on the Dashboard.

### The window says it is already open

Only one SwitchSync window can run at a time. Use the window that is already
open, or close it from the taskbar and open it again.

### The wrong save won

The newest copy wins. Open **Backups**, choose the copy from the time you want,
and restore it. For one game, you can also select it on the Dashboard and use
**Get from iPhone** or **Send to iPhone**.

### I want to stop syncing completely

Click **Stop** on the Dashboard. To stop it from starting at sign-in, open
**Settings** and turn off **Start SwitchSync when I sign in to Windows**.

### I want to uninstall SwitchSync

Open **Settings** on Windows, go to **Apps**, find **SwitchSync**, and choose
**Uninstall**. Uninstalling stops background sync and removes the sign-in task.
It does not delete your saves, backups, or settings.

## Frequently asked questions

**Is SwitchSync really free?**
Yes. It is free and open source, and it is open to any contributor. If it helped
you, you can [buy me a coffee](https://buymeacoffee.com/miantsafanirina), but
that is optional.

**Do I need to keep the SwitchSync window open?**
No. The window is only a control panel. The hidden watcher keeps syncing after
you close it.

**Does the PC need to be on?**
Yes, for the PC side to sync. If it was off or asleep, it catches up when it is
on again and iCloud has finished downloading.

**Does it work with emulators other than Ryujinx?**
SwitchSync is built for Ryujinx.

**Where are my saves?**
Your saves stay in the `switchsave` folder in iCloud Drive and in the Ryujinx
save folder on your PC. SwitchSync only copies between them.

**Does SwitchSync upload my saves to a server?**
No. It uses your own iCloud Drive and your own PC. There is no SwitchSync account
and no separate cloud service.

**What happens if both sides changed?**
The newest copy wins, and the other copy is backed up first. You can restore it
from **Backups**.

**Can I use the phone shortcut by hand?**
Yes. Open the Shortcuts app and tap AutoSyncMelonX before playing, or
AutoUploadMelonX after playing.

**Can I close the window during a sync?**
The window is safe to close. The close (X) button hides it to the system tray,
and background sync continues. Click the tray icon to open it again, or choose
**Exit** in the tray menu to stop the app.

## For advanced users

Everything below is optional. You can use the app without reading it.

<details>
<summary><strong>How SwitchSync matches games and protects saves</strong></summary>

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
| A header is renamed, for example `ExtraData0(1)` | Reads it anyway, restores the plain name, and keeps the old header in `backups\renamed-headers`. |
| A numbered file matches the plain file | Moves the duplicate into `backups`. A differing numbered file is left alone. |
| Both sides changed since the last sync | The newest copy wins and the other is backed up first. |
| An iCloud file is still downloading | Copies nothing. A placeholder is never written over a real save. |

Content is compared with SHA-256, so a save is copied only when something inside
it really changed. File times choose which copy wins when the two sides differ;
they never decide whether to copy. Every write goes through a temporary file, is
verified, and replaces the old copy only after a backup. A failed copy is rolled
back. A copy is refused if less than 200 MB would remain free. Only one
SwitchSync watcher runs at a time.

</details>

<details>
<summary><strong>Settings file and folder options</strong></summary>

The Settings page writes `config.json` for you. An empty folder path means "find
it automatically".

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
  "minimum_free_bytes": 209715200,
  "steamgriddb_api_key": "",
  "use_titledb": true,
  "show_only_both": true
}
```

- `icloud_switchsave`: the folder that holds `save`. Auto-detected under
  `%USERPROFILE%\iCloudDrive\switchsave`, `%USERPROFILE%\iCloud Drive\switchsave`,
  or `iCloudDrive\switchsave` on any drive.
- `ryujinx_data`: the Ryujinx user data folder. Auto-detected under
  `%APPDATA%\Ryujinx` or `%LOCALAPPDATA%\Ryujinx`, including portable installs.
- `SWITCHSYNC_ICLOUD` / `SWITCHSYNC_RYUJINX`: environment variables that override
  the two paths.
- `ryujinx_process_names`: program names that mean "Ryujinx is open".
- `open_delay_seconds` / `close_delay_seconds`: wait for Ryujinx to finish
  writing before a check.
- `poll_interval_seconds`: how often process state is polled.
- `idle_check_seconds`: how often both sides are checked while Ryujinx is closed.
- `backup_history`: backups kept per game.
- `sync_title_ids`: title ids to handle. Empty means every game.
- `stop_file`: the file the window creates to ask the watcher to stop.
- `minimum_free_bytes`: free space that must remain after a copy.
- `steamgriddb_api_key`: the SteamGridDB key used for covers and icons. An empty
  value falls back to the key built into the app.
- `use_titledb`: read the cached Switch title list so a save that arrives from
  the phone gets a real name.
- `show_only_both`: list only games that hold a real save on both devices. An
  empty stub or a game on one device stays out of the Library. Set it to
  `false` to list every save folder. You can also change it in Settings.

</details>

<details>
<summary><strong>Command line</strong></summary>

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

</details>

<details>
<summary><strong>Files the app keeps</strong></summary>

- `logs\sync.log`: every check, copy, backup, and error.
- `state\sync_state.json`: the last synchronized version of each save. Delete it
  to start the baseline over; the next check rebuilds it without copying.
- `state\stop.request`: a one-shot request the window writes to stop the watcher.
  The watcher deletes it on exit.
- `backups\`: replaced saves, renamed headers, and moved duplicates. Old per-game
  backups are pruned to `backup_history`; header and duplicate archives are kept.

</details>

<details>
<summary><strong>Build from source</strong></summary>

```powershell
python -m pip install pyinstaller
python -m PyInstaller --onefile --windowed --name SwitchSync `
    --icon assets\switchsync.ico --add-data "assets\switchsync.ico;." `
    --distpath dist --workpath build --specpath build run_sync.py
```

`SwitchSync.exe` with no argument opens the window; `SwitchSync.exe watch` is the
hidden watcher that the sign-in task runs.

To build all three installers on one machine you need 64-bit Python 3.12, 32-bit
Python 3.12 in `%LOCALAPPDATA%\Programs\Python\Python312-32`, and Inno Setup 6:

```powershell
winget install JRSoftware.InnoSetup
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

The script writes `dist\x64`, `dist\x86`, and three installers in
`installer\output`. The ARM64 installer uses the x64 payload under Windows 11
emulation, as described above.

</details>

<details>
<summary><strong>Run the tests</strong></summary>

```powershell
python -m pytest -q
```

</details>

## Contributing and support

SwitchSync is free and open source, and it is open to any contributor. Bug
reports, ideas, and pull requests are welcome:

- [Report a problem or ask a question](https://github.com/MiantsaFanirina/SwitchSync/issues)
- [See all releases](https://github.com/MiantsaFanirina/SwitchSync/releases)
- [Buy me a coffee](https://buymeacoffee.com/miantsafanirina) if SwitchSync
  helped you. It is optional, and it helps keep the project going.
