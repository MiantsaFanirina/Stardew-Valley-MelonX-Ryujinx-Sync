# iPhone and MeloNX setup status

## What is verified

The MeloNX research in [IOS_RESEARCH.md](./IOS_RESEARCH.md) describes the
published app's `Documents/bis/user/save/<save-data-id>/0/` layout and its
**Open Save Directory → User Save Directory** menu. The save-data ID is
resolved by MeloNX; it is not the Stardew Valley title ID. The Switch save
contains `SaveGameInfo` and the farm file, which must be kept together.

MeloNX exposes its Documents folder in Files, but it does not provide a save
sync URL, import/export API, or Shortcuts action. Stock Shortcuts cannot use a
hard-coded path to read or replace another app's private container. The Files
picker may grant access to a selected location, but that is a user-mediated
reference and is not a verified unattended sync interface.

Shortcuts has app-closed and Wi-Fi automation triggers, but there is no
internet-reconnected trigger. “MeloNX is closed” can mean it was backgrounded,
not that every save write has finished.

## Current limitation

There is **no ready-to-import Shortcut** in this project, and this server has
not been tested with a physical iPhone. Pairing an iPhone token does not grant
Shortcuts access to MeloNX's save folder. Therefore the project cannot
currently provide the requested fully automatic, no-confirmation,
bidirectional iPhone synchronization without additional app support or a
reliable user-mediated file handoff.

Do not configure an automation that overwrites MeloNX files based only on an
app-closed event. Do not use a self-signed HTTPS certificate for an
internet-facing Shortcut connection.

## Safest available workflow

Until a supported file-access workflow is available:

1. Close Stardew Valley and wait for MeloNX to finish writing.
2. In MeloNX, open the Stardew Valley game's menu and select
   **Open Save Directory → User Save Directory**.
3. Use Files to inspect or make a manual backup of the selected save folder.
   Keep `SaveGameInfo` and the matching farm file together.
4. Do not copy a PC save over the iPhone save, or vice versa, unless both
   versions are backed up and you have verified which one should win.

These steps are manual file inspection/backup, **not synchronization**. The
server's authenticated API includes manifest-based sync and ZIP bundle
endpoints, but this project does not ship a tested Shortcut that safely maps
those endpoints to MeloNX's Files location.

## What would unblock automation

At least one supported on-device integration is needed: for example, MeloNX
providing a documented export/import action or App Intent, or a verified
Shortcuts workflow with persistent read/write access to the selected save
folder. Neither capability is established by the current research. Do not
install an additional iPhone app, profile, VPN, or background service as a
workaround.
