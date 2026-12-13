# SwitchSync

SwitchSync copies Nintendo Switch saves between the MelonX export in iCloud Drive and Ryujinx on this PC. It runs in the background, pulls from iCloud when Ryujinx opens, and pushes the PC save back to iCloud when Ryujinx closes.

Saves are matched by the game stored inside each save, not by the numbered folder name.

## Which save is which game

MelonX and Ryujinx each number save folders themselves (`0000000000000001`, `000000000000000a`, and so on). Those numbers are not title ids. The same number is a different game on the two sides:

| Game | Title id | iCloud folder | Ryujinx folder |
| --- | --- | --- | --- |
| The Legend of Zelda: Breath of the Wild | `01007ef00011e000` | `0000000000000001` | `0000000000000001` |
| Prince of Persia: The Lost Crown | `0100210019428000` | `0000000000000002` | `0000000000000002` |
| Hogwarts Legacy | `0100f7e00c70e000` | `0000000000000004` | `0000000000000004` |
| Mortal Kombat 1 | `01006560184e6000` | `0000000000000005` | `0000000000000005` |
| Animal Crossing: New Horizons (device save) | `01006f8002326000` | `0000000000000006` | `0000000000000006` |
| Animal Crossing: New Horizons (BCAT save) | `01006f8002326000` | `0000000000000007` | `0000000000000007` |
| The Legend of Zelda: Tears of the Kingdom | `0100f2c0115b6000` | `0000000000000008` | `0000000000000008` |
| Hades | `0100535012974000` | `0000000000000009` | `0000000000000009` |
| Hollow Knight | `0100633007d48000` | `000000000000000a` | not present |
| Persona 5 Royal | `01005ca01580e000` | `000000000000000b` | `000000000000000a` |
| Stardew Valley | `0100e65002bb8000` | `000000000000000c` | `000000000000000b` |

Persona 5 Royal's iCloud folder has the same name as Stardew Valley's Ryujinx folder. Copying by folder name would overwrite one game with the other.

Each save folder contains a 512-byte `ExtraData0` header. Its first 8 bytes are the Switch title id, little-endian. Byte `0x20` is the save type, and bytes `0x22-0x23` are the save index. Animal Crossing has two saves with one title id, so the type is part of the match. The game name comes from Ryujinx's `games/<title id>/gui/metadata.json`.

Inside a matched pair, the folder name stays on that emulator. The files copied are the commit directories `0` and `1`, the other save files next to them, and the `ExtraData` headers. `.lock` is left alone.

## What was found on this PC

- iCloud export: `C:\Users\miant\iCloudDrive\switchsave\save\<save id>\`
- Ryujinx saves: `C:\Users\miant\AppData\Roaming\Ryujinx\bis\user\save\<save id>\`
- Ryujinx program: `C:\Games\switch-emulator\Ryujinx.exe`

Both sides use the same shape: `ExtraData0`, `ExtraData1`, a `.lock` file, and commit folders `0` and `1`. Those two commit folders are the current and previous copy of one save, not two users. MelonX does not zip the saves.

Stardew Valley is not the same file set on both sides. iCloud has `FaniriFarm_456716343` plus `startup_preferences`. Ryujinx has `startup_preferences` only, and that file is not byte-for-byte the same. Hollow Knight exists only in the iCloud export; SwitchSync makes the missing Ryujinx folder for it in the lowest free save slot.

When the two copies differ, the newest save wins. The newest save is the one with the latest file time inside the game files. The copy that loses is backed up in `backups\` before it is replaced.

## Commands

From this folder, with Python 3:

```powershell
python -m switchsync inspect
python -m switchsync dry-run
```

`inspect` and `dry-run` do not modify saves.

When you want one side to win for a game that has no baseline yet:

```powershell
python -m switchsync adopt --direction pull --title 0100e65002bb8000
python -m switchsync adopt --direction push --title 0100e65002bb8000
```

`pull` copies iCloud into the matching Ryujinx folder. `push` copies Ryujinx into the matching iCloud folder. The destination is backed up first, written through a temporary file, and checked with SHA-256. Adopt refuses to run while Ryujinx is open. You only need `adopt` to force a side that the newest-save rule would not pick.

`sync_title_ids` in `config.json` limits which games are considered. An empty list means every save that exists on both sides.

The watcher then does this by itself:

- Ryujinx opens: pull the iCloud copy if it is the newest one.
- Ryujinx is running: do not touch the saves.
- Ryujinx closes: push the PC copy if it is the newest one.
- Ryujinx is closed: check both sides every `idle_check_seconds` (15 by default), pull a newer iCloud save, and push a newer PC save.
- A renamed header such as `ExtraData0(1)` is read anyway, and the plain name is put back. A header it replaced goes to `backups/renamed-headers`.
- A save that only one side has is copied into a new folder on the other side. A new Ryujinx folder is a pull, so it is made at open; a new iCloud folder is a push, so it is made at close.
- Both sides changed: the newest one wins, and the other is backed up.
- iCloud file still downloading: leave both copies in place.

Change detection uses SHA-256 of the save files. `ExtraData` is not part of that hash, because iCloud can rewrite header bytes without the save itself changing. File times only decide which copy wins when the contents differ; the hashes decide whether anything changed at all.

The direction rule still holds. Ryujinx opening never pushes to iCloud, and Ryujinx closing never pulls from iCloud. If the newest save is on the side the event cannot copy from, nothing is copied; that newest save is taken at the next event that can. A tie in file times counts as iCloud being newer.

## Automatic startup

The synchronizer runs as a single program file, `SwitchSync.exe`. It is built from `run_sync.py` with PyInstaller:

```powershell
python -m pip install pyinstaller
python -m PyInstaller --onefile --noconsole --name SwitchSync --distpath dist --workpath build --specpath build run_sync.py
copy dist\SwitchSync.exe .
```

The exe reads `config.json` and writes `state\`, `logs\` and `backups\` from its own folder. Keep it beside those folders.

Startup is installed on this PC: a sign-in task named `SwitchSync` runs `SwitchSync.exe` with no window. To install it again or on another PC:

```powershell
powershell -ExecutionPolicy Bypass -File .\install_startup.ps1
```

Remove it with:

```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall_startup.ps1
```

Logs are written to `logs\sync.log`. Baselines are stored in `state\sync_state.json`. Backups of any save that was about to be replaced are stored in `backups\`. The five newest backups of each game are kept.

## Troubleshooting

- **The wrong game was almost copied.** Pairing uses `ExtraData`, not the folder number. Run `inspect` and check the title id column before adopting.
- **The wrong side won.** The newest save wins. If the newest file time is wrong, use `adopt --direction pull` or `push` to force the side you want, then check the copy in `backups\`.
- **iCloud says files are not downloaded.** Pin `switchsave` in iCloud Drive so the files are on this PC, then run the sync again. An offline placeholder is never written over a local save.
- **Ryujinx was already open when Windows started.** The watcher waits for the next time it closes and opens. It does not copy during a session it did not see start.
- **Two synchronizers.** A second instance exits immediately so only one watcher is active.
- **Not enough disk space.** A copy is refused unless at least 200 MB will remain after the backup. This disk was nearly full when the tool was set up.
