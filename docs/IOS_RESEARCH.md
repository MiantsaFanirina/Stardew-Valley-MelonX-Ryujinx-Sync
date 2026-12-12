# MeloNX (iOS) — Save Data Storage & Automation Feasibility

Research date: 2026-12-12
Scope: read-only research (web + published source). No code was changed. This is the only file written.

**Legend**
- **VERIFIED** — direct source code or first-party documentation quote (URL given).
- **INFERRED** — reasoned conclusion from verified facts; not directly stated by a source.
- **UNVERIFIED** — could not confirm; treat as a hypothesis.

---

## 0. Sources & reliability note (read first)

- The original `Stossy11/MeloNX` GitHub repo and the `MeloNX-Emu` org return **404** at the time of writing.
- Primary source used here is the public mirror of the current app: **`starforgejo.dev/projects/MeloNX`** (branch `master`, `MARKETING_VERSION = 2.7`, release notes for 2.7 exist there). Raw files are served at `https://starforgejo.dev/api/v1/repos/projects/MeloNX/raw/<path>`.
- A GitHub fork **`VertexSelection/MeloVertex`** (branch `XC-ios-ht`) was used to cross-check the older layout (`com.vertexselection.MeloVertex`). Behaviour matched.
- Where a claim depends only on the fork (older build), it is marked as such.

---

## Answer table

| Q | Short answer |
|---|---|
| Q1 | Sandbox `Documents/` is the emulator root. Saves live at `Documents/bis/user/save/<saveDataId>/0/` (or `/1`). Folder name is a **save-data ID**, not the title ID; it is resolved at runtime from the title ID + save type + user. |
| Q2 | Yes. `UIFileSharingEnabled=true`, `LSSupportsOpeningDocumentsInPlace=YES`, `UISupportsDocumentBrowser=YES`. The folder appears in Files under **On My iPhone → MeloNX**. |
| Q3 | No import/export UI. MeloNX 2.7 adds a per-game **“Open Save Directory”** menu (User / Device / BCAT) that jumps to the folder in the Files app. Backups are manual via Files. |
| Q4 | Schemes `melonx` and `atariemulator`. `melonx://game?id=<titleId>` / `?name=<title>` launches a game; `melonx://gameInfo?scheme=<cb>` returns the library. There is also a Shortcuts-visible App Intent **“Launch Game”**. No save-related URL. |
| Q5 | Files/other apps can reach the folder (because of Q2 keys), but **Shortcuts cannot address another app’s On My iPhone container by path**; its file actions need a user-granted picker reference. Fully unattended read/write is not achievable with stock Shortcuts actions. |
| Q6 | Usable triggers: **App (Is Closed / Is Opened)** and **Wi-Fi (connect/disconnect, specific SSID or Any Network)**. Both are on Apple’s “can run automatically” list. There is **no** internet-reconnect trigger. |
| Q7 | `<FarmName>_<number>` + `SaveGameInfo` (both required) + `_old`/`_SVBAK` variants. The Switch game writes the main save **gzip-compressed** (`SaveGameInfo` is not). No emulator wrapper/encryption — bytes pass through verbatim. Title ID `0100E65002BB8000`. |

---

## Q1 — On-device data directory and exact save path

**Answer**
- iOS sandbox `Documents/` is the emulator base directory; there is **no** `Ryujinx/` subfolder on iOS.
- Layout directly under `Documents/`: `bis/` (emulated NAND), `sdcard/`, `games/`, `profiles/`, `system/` (keys, e.g. `prod.keys`), `config/`, `roms/`, plus logs.
- Save data: `Documents/bis/user/save/<saveDataId>/<0|1>/<game files>`.
  - `0` = committed save, `1` = working/staged save (created if `0` does not exist yet).
  - `<saveDataId>` is **16 lowercase hex digits** and is **not** the title ID.
  - Mapping title ID → save-data ID is done at runtime through LibHac’s save index, filtered by title ID, save type (`Account` / `Device` / `Bcat`) and user ID.

**Verdict: VERIFIED** (path construction + constants); the “observed folder is `0`” community detail is **VERIFIED-adjacent** (matches code).

**Evidence**
- `src/Ryujinx.Common/Configuration/AppDataManager.cs` — iOS branch uses the Documents folder as the base:
  > `if (OperatingSystem.IsIOS()) { BaseDirPath = Path.GetFullPath(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments)); Mode = LaunchMode.UserProfile; ... SetupBasePaths(); return; }`
  > `public const string DefaultNandDir = "bis";` · `public const string DefaultSdcardDir = "sdcard";` · `private const string GamesDir = "games";` · `private const string ProfilesDir = "profiles";`
  Source: https://starforgejo.dev/projects/MeloNX/blob/master/src/Ryujinx.Common/Configuration/AppDataManager.cs
- `src/Ryujinx.HLE/FileSystem/VirtualFileSystem.cs`:
  > `public static string GetNandPath() => MakeFullPath(AppDataManager.DefaultNandDir);`
  (i.e. `Documents/bis`)
- `src/Ryujinx.Library/Library.cs`, `GetSaveDataPathNative` — the authoritative runtime resolution:
  > `SaveDataFilter filter = SaveDataFilter.Make(titleId, type, userId, saveDataId: default, index: default);`
  > `string saveRootPath = Path.Combine(VirtualFileSystem.GetNandPath(), $"user/save/{saveDataId:x16}");`
  > `string committedPath = Path.Combine(saveRootPath, "0");`
  > `string workingPath = Path.Combine(saveRootPath, "1");`
  Source: https://starforgejo.dev/projects/MeloNX/blob/master/src/Ryujinx.Library/Library.cs
- `src/Ryujinx/UI/Models/SaveModel.cs` (desktop path, same shape):
  > `string saveRoot = Path.Combine(VirtualFileSystem.GetNandPath(), $"user/save/{info.SaveDataId:x16}");`
- Swift UI constants (older fork, same names): `documentsDirectory + "games"`, `"roms"`, `"system"`, `"bis"`, `"updates"`, `"dlc"`, `"mods"`.
  Source: https://github.com/VertexSelection/MeloVertex/blob/XC-ios-ht/src/MeloNX/MeloNX/Core/Ryujinx.swift
- Community confirmation of the visible path and the ordering caveat:
  > “go to meloNX, three dots, show melonx folder, go to bis, user, save, and one of those folders should be tomo, it depends on in which order you added the game, and the folder is zero”
  Source: https://www.reddit.com/r/EmulationOniOS/comments/1sk91jq/melonx_keyboard_crash

**Notes / gotchas**
- Because the folder is a save-data ID, **you cannot compute it from the Stardew title ID**. It must be discovered once (MeloNX’s “Open Save Directory” does exactly this — see Q3) or by reading the save index.
- Saves are per-user (`SaveDataType.Account` uses `LastOpenedUser.UserId`), so a different emulated account = a different save folder.
- Older builds also had `bis/user/savemeta/<id>/<index>/.meta`; treat that as **UNVERIFIED** for 2.7.

---

## Q2 — Does Documents appear in the Files app?

**Answer: Yes.** All three relevant keys are set:
- `UIFileSharingEnabled` = `true` (in `Info.plist`)
- `LSSupportsOpeningDocumentsInPlace` = `YES` (build setting)
- `UISupportsDocumentBrowser` = `YES` (build setting)

Result: the app’s `Documents/` is exposed as a folder in Files under **On My iPhone**, named after the app (`MeloNX` in 2.7; older `MeloVertex` fork showed `MeloVertex`).

**Verdict: VERIFIED**

**Evidence**
- `src/MeloNX/MeloNX/Info.plist`:
  > `<key>UIFileSharingEnabled</key><true/>`
  Source: https://starforgejo.dev/projects/MeloNX/blob/master/src/MeloNX/MeloNX/Info.plist
- `src/MeloNX/MeloNX.xcodeproj/project.pbxproj`:
  > `INFOPLIST_KEY_LSSupportsOpeningDocumentsInPlace = YES;`
  > `INFOPLIST_KEY_UISupportsDocumentBrowser = YES;`
  > `PRODUCT_BUNDLE_IDENTIFIER = com.stossy11.MeloNX`
  Source: https://starforgejo.dev/projects/MeloNX/blob/master/src/MeloNX/MeloNX.xcodeproj/project.pbxproj
- Apple, `UIDocumentBrowserViewController` (why these keys matter):
  > “The local file provider grants access to all the documents in the app’s Documents directory. Users can also access documents from another app’s Documents directory, if that app declares either the UISupportsDocumentBrowser key, or both the UIFileSharingEnabled and LSSupportsOpeningDocumentsInPlace keys in its Info.plist file. When the user opens a document from another app’s Documents directory, they edit the document in place, and save the changes to the other app’s Documents directory.”
  Source: https://developer.apple.com/documentation/uikit/uidocumentbrowserviewcontroller

**Caveat (UNVERIFIED detail):** whether iOS shows the folder when *only* `UISupportsDocumentBrowser` is set is not separately tested here; the doc above says either path is sufficient, and MeloNX sets all of them, so it is moot for this app.

---

## Q3 — Save import/export UI, or an “Open Save Folder” equivalent?

**Answer**
- **No in-app save import/export or backup UI** in the iOS app.
- **Yes to “open folder”:** MeloNX 2.7 added a per-game **“Open Save Directory”** menu with three sub-items — *User Save Directory*, *Device Save Directory*, *BCAT Save Directory*.
- Implementation resolves the exact path (Q1) and opens the Files app at it by rewriting `file://` → `shareddocuments://`.
- Older builds exposed a single **“Show MeloNX Folder”** action that opened the app root in Files.
- Consequence: the documented workflow is **manual** — open folder in Files, copy the save out/in.

**Verdict: VERIFIED**

**Evidence**
- `src/MeloNX/MeloNX/UI/Main/GamesList/Elements/GamesListView+ToolBar.swift`:
  > `ForEach(SaveDataType.allCases) { type in ... ryujinxController.openSaveDirectory(for: game, type: type) }`
  > `Label("Open Save Directory", systemImage: "folder")`
  Source: https://starforgejo.dev/projects/MeloNX/blob/master/src/MeloNX/MeloNX/UI/Main/GamesList/Elements/GamesListView%2BToolBar.swift
- `src/MeloNX/MeloNX/Common/OpenInFiles.swift`:
  > `shared = shared.replacingOccurrences(of: "file://", with: "shareddocuments://")`
  > `let path = try Ryujinx.saveDataPath(titleId: game.titleId, type: type)`
  > `AppAlerts.showSyncAlert(title: "Couldn't Open Save Directory", ...)`
- `src/MeloNX/MeloNX/Core/Ryujinx.swift`:
  > `enum SaveDataType: Int32 { case user = 0; case device = 1; case bcat = 2 }`
  > `case .user: return "User Save Directory"` / `"Device Save Directory"` / `"BCAT Save Directory"`
- Release notes 2.7:
  > “Improve Per-Game Settings” · “Open Save Folder option”
  Source: https://starforgejo.dev/projects/MeloNX/releases/tag/2.7
- Independent write-up:
  > “Other: better per-game settings, an ‘Open Save Folder’ option, and fixes such as virtual control opacity.”
  Source: https://lovegame.space/en/news/melonx-2-7-release
- Community backup instructions (manual, via Files):
  > “To back up your save data it is quite simple. Just go into your files app, find …”
  Source: https://www.reddit.com/r/EmulationOniOS/comments/1rt5i0l/melonx_tips_and_tricks_fix_crashing_and_back_up (snippet; Reddit blocks full fetch)

---

## Q4 — Registered URL scheme(s) usable from Shortcuts

**Answer**
- Registered schemes: **`melonx`** and **`atariemulator`** (the latter is a legacy alias, still declared).
- Deep-link routes (handled in `AppEnvironment.handleDeepLink`):
  - `melonx://game?id=<titleId>` — launch by title ID.
  - `melonx://game?name=<titleName>` — launch by name (exact match after a “closest name” lookup in the App Intent).
  - `melonx://gameInfo?scheme=<callbackScheme>` — returns the game library as `<callbackScheme>://melonx?games=<base64url JSON>` (array of `{titleName,titleId,developer,version,iconData,...}`).
- Thin quirk: the `gameInfo` handler calls `exit(0)` if JIT is not enabled after opening the callback URL.
- **Shortcuts integration:** an App Intent named **“Launch Game”** (`LaunchGameIntentDef`, iOS 16+) is exposed to Shortcuts, with a `Game` parameter populated from the installed library, `openAppWhenRun = true`. It ultimately opens `melonx://game?id=…` or `?name=…`.
- **No save-related URL route exists** (no “export save”, “import save”, “sync” route).

**Verdict: VERIFIED**

**Evidence**
- `Info.plist`:
  > `CFBundleURLSchemes` → `<string>melonx</string>` (URL name `com.stossy11.MeloNX`)
  > `CFBundleURLSchemes` → `<string>atariemulator</string>` (URL name `com.stossy11.MeloNX-code`)
- `src/MeloNX/MeloNX/Common/AppEnvironment.swift`:
  > `case "game": let idMatch = components.queryItems?.first(where: { $0.name == "id" })?.value; let nameMatch = ... "name" ...`
  > `let game = ryujinxController.games.first { $0.titleId == query || $0.titleName == query }`
  > `case "gameInfo": ... URL(string: "\(urlscheme)://\(scheme)?games=\(encoded)")`
  Source: https://starforgejo.dev/projects/MeloNX/blob/master/src/MeloNX/MeloNX/Common/AppEnvironment.swift
- `src/MeloNX/MeloNX/Common/Intents/LaunchGameIntent.swift`:
  > `static let title: LocalizedStringResource = "Launch Game"`
  > `static var openAppWhenRun: Bool = true`
  > `var urlString = "melonx://game?name=\(name ?? gameName)"`
  > `urlString = "melonx://game?id=\(gameTitleId)"`
  Source: https://starforgejo.dev/projects/MeloNX/blob/master/src/MeloNX/MeloNX/Common/Intents/LaunchGameIntent.swift

---

## Q5 — Can a Shortcut read/write an app’s Documents folder via Files?

**Answer**
- **Access exists at the OS level.** Because MeloNX declares the Q2 keys, its `Documents/` is a normal Files provider directory, and other apps can open documents there **in place** (edits saved back to MeloNX’s folder) — Apple quote in Q2.
- **But Shortcuts is not a file-path API.** Stock Shortcuts file actions (`Get File`, `Save File`, `Get Contents of Folder`, `Delete Files`, …) operate on **file/folder references**, not on a string path. There is no `On My iPhone/MeloNX/bis/user/save/...` address you can hardcode.
- In practice:
  - With **“Show Document Picker”** enabled, a user can navigate into another app’s local storage and select a file/folder; that grants access for that reference. This is the only public mechanism.
  - Once chosen, the reference lives in that shortcut on that device. It is **not** portable: sharing/importing the shortcut on another device breaks the path (widely reported).
- **Therefore:** a fully unattended, install-and-go Shortcut that reads/writes the MeloNX save directory is **not possible** with stock actions. Semi-automation is possible: the automation runs, then the shortcut prompts for (or reuses) a picked folder — but if it must prompt, it is no longer unattended.
- `shareddocuments://` (used by MeloNX’s own “Open Save Directory”) only **opens** the folder in Files; it cannot be used by a Shortcut to read bytes.

**Verdict:** OS-level access **VERIFIED** (Apple doc). Shortcuts limitation **VERIFIED by consistent community reports**; the exact persistence semantics of a picker-granted folder reference are **UNVERIFIED** (Apple does not document it as a stable API).

**Evidence**
- Apple (same quote as Q2) — the folder is reachable and edits write back in place:
  > “…if that app declares either the UISupportsDocumentBrowser key, or both the UIFileSharingEnabled and LSSupportsOpeningDocumentsInPlace keys… they edit the document in place, and save the changes to the other app’s Documents directory.”
  Source: https://developer.apple.com/documentation/uikit/uidocumentbrowserviewcontroller
- Automators forum thread — *the user is literally trying to sync Stardew Valley on iOS*:
  > “In some cases, I have read that Shortcuts cannot access the ‘On My iPhone’ memory of other applications outside the ‘Shortcuts’ subfolder and in other cases I have read that it is possible but no details are provided.”
  > “I am pretty sure that shortcuts cannot access any files automatically outside of the iCloud/Shortcuts folder and I do not see anyway for it to access the ‘On my ___’ folder at all.”
  Source: https://talk.automators.fm/t/is-two-way-sync-possible-between-on-my-iphone-and-icloud-dropbox-with-shortcuts/7625
- Picker workaround (comment):
  > “if you chose Get File, iCloud Drive, and then turn Document Picker on, you can go into the local storage of the other apps, and then select …”
  Source: https://www.reddit.com/r/shortcuts/comments/a914g2/get_file_from_on_my_iphone
- Fragility of stored paths when sharing:
  > “iOS Shortcuts ‘Get File’ path breaks when Shortcut is shared via iCloud”
  Source: https://www.reddit.com/r/shortcuts/comments/1rmscol/ios_shortcuts_get_file_path_breaks_when_shortcut

**Practical implication for stardewsync:** reliable automation requires *either* (a) a helper app / the emulator itself exposing a save route, *or* (b) an on-device folder that Shortcuts already owns (e.g. syncing a copy the user places in the Shortcuts/iCloud folder). A pure-Shortcuts in-place sync of `MeloNX/bis/...` is not dependable.

---

## Q6 — Reliable automation triggers and their limits

**Answer — what exists**
- **App trigger** (select MeloNX):
  - `Is Opened` — fires when you open/switch to the app.
  - `Is Closed` — fires when you close or switch away from the app.
- **Wi-Fi trigger** — fires on connect/disconnect; can target a specific network (SSID) or “Any Network”.
- These, plus Time of Day, Alarm, Sleep, Arrive/Leave, CarPlay, Email, Message, Transaction, Bluetooth, NFC, Airplane Mode, Focus, Low Power Mode, Battery Level, Charger, Sound Recognition, Apple Watch Workout, are on Apple’s **“can run automatically”** list.
- To run without a tap: enable **Allow Running When Locked** (Privacy) and disable **Notify When Run**; Apple also warns “you may need to set individual actions to run automatically”.

**Answer — what does not exist**
- **No internet / network-reachability / “reconnected” trigger.** It is absent from Apple’s trigger list. Closest substitute: Wi-Fi connect to a specific SSID (e.g. home), or Time of Day.
- No “save file changed” trigger, no filesystem watcher.

**Limits that matter here**
- `Is Closed` fires on **backgrounding/switching away**, not on process exit — so a sync can start while MeloNX is still alive. MeloNX pauses emulation on background (`sceneDidEnterBackground` → `pauseEmulation()` and flushes settings), so anything the game has already written should be on disk, but the trigger is not a “save finished” signal.
- Automations may be skipped/suppressed while the device is locked unless the privacy setting above is on; iOS also throttles/drops automations occasionally (**VERIFIED** as a documented toggle; reliability is **INFERRED** from community reports).
- A Shortcut cannot be granted the MeloNX container unattended (Q5), so trigger reliability is moot until file access is solved.
- Historically some iOS versions forced “Ask Before Running” for Wi-Fi/Bluetooth; current Apple docs list them as auto-runnable (**VERIFIED** for the documented version; version-specific behaviour **UNVERIFIED**).

**Evidence**
- Apple, “Add automations to Shortcuts on iPhone or iPad”:
  > “Some personal automations can run without asking you for confirmation when they’re triggered.”
  > “The following automations can be run automatically: Time of Day Alarm Sleep Arrive Leave CarPlay Email Message Transaction Wi-Fi Bluetooth Apple Watch Workout NFC App Airplane Mode Do Not Disturb Low Power Mode Battery Level Charger Sound Recognition”
  > “Note: You also may need to set individual actions to run automatically.”
  Source: https://support.apple.com/guide/shortcuts/apdfbdbd7123/ios
- Apple, “Setting triggers” (App trigger):
  > “*Is Opened:* Triggers your automation when you open or switch to the selected app.”
  > “*Is Closed:* Triggers your automation when you close or switch from the selected app.”
  Source: https://support.apple.com/guide/shortcuts/apde31e9638b/ios
- Wi-Fi trigger network selection (“Any Network” / specific networks):
  Source: https://laptop251.com/how-to-use-the-new-automation-triggers-in-shortcuts-on-iphone-and-ipad (secondary)
- MeloNX background behaviour:
  > `func sceneDidEnterBackground(_ scene: UIScene) { RyujinxController.shared.flushPendingSettingsSaves(); pauseEmulation() }`
  Source: https://starforgejo.dev/projects/MeloNX/blob/master/src/MeloNX/MeloNX/UI/MeloNXApp.swift

**Recommended trigger design (for later implementation):**
1. **Wi-Fi → connect to home SSID** = “I’m home, pull/push saves”.
2. **App → MeloNX Is Closed** = “I stopped playing, push the save”.
3. Time of Day as a nightly fallback.
All three must tolerate the Q5 file-access constraint.

---

## Q7 — Stardew Valley (Switch) save structure

**Answer**
- Save folder: `Saves/<FarmName>_<number>/` (e.g. `JonSnow_123456789`).
- Two required files inside:
  - `<FarmName>_<number>` — the **actual save** (main file).
  - `SaveGameInfo` — the summary used by the Load Game menu.
- Extra copies: `*_old` (PC/Android; one in-game day behind), and on iOS the mobile app uses `*_SVBAK` / `*_SVEMERG` (not relevant to Switch/MeloNX, but shows the naming family).
- **Compression:** the Switch build writes the main save **gzip-compressed**; `SaveGameInfo` is plain. The game will also **accept an uncompressed** main file on import and re-compress it on the next in-game save.
- **Encryption:** none. The apparent “encryption” is just compression.
- **Emulator wrapper:** none. Ryujinx/MeloNX store the guest-visible files verbatim as a directory tree under `bis/user/save/<saveDataId>/0/`, so the files are exactly what the game wrote (i.e. gzip-compressed main file + plain `SaveGameInfo`).
- **Switch title ID:** `0100E65002BB8000` (used to locate the game / resolve its save-data ID, not to name the folder).
- Text encoding: UTF-8 **without BOM** (community transfer guides warn about BOM).

**Verdict:** folder/file names + title ID + gzip behaviour **VERIFIED** (wiki mirror, GBAtemp, converter README). “MeloNX stores bytes verbatim” is **INFERRED** from the save-directory implementation (Q1) — no source explicitly states “no wrapper”, but the code shows a plain LibHac directory save, which is a 1:1 file mapping.

**Evidence**
- Wiki (via mirror; the wiki itself is behind Cloudflare):
  > “Each farm gets one folder named like `JonSnow_123456789`, and both files inside it are required: `JonSnow_123456789` (the actual save) and `SaveGameInfo` (the summary shown on the Load Game menu).”
  > “The game also keeps a pair of `_old` files that sit one in-game day behind your current save.”
  > “Reaching Nintendo Switch or PS Vita save files needs custom firmware.”
  Source: https://gamegeeks.net/games/stardew-valley/wiki/saves (mirror of https://stardewvalleywiki.com/Saves)
- GBAtemp (Switch compression, explicit):
  > “Don’t re-compress it. Put it on the Switch uncompressed. It’ll load fine and the next time you save the Switch will automatically compress the file.”
  Source: https://gbatemp.net/threads/stardew-valley-are-saves-still-exportable-from-pc-to-switch.583762/
- GBAtemp (it is compression, not encryption):
  > “Did you try returning the switch save to the PC? They seem to be encrypted now. EDIT: It’s less encryption, and more compression.”
  Source: https://gbatemp.net/threads/stardew-valley-save-transfer-between-pc-and-save-editing.503643/page-2
- Converter project README:
  > “A simple script for converting Stardew Valley save files ready to be compressed for Switch, or vice versa.”
  > “Currently, the save file still needs to be uncompressed and compressed first via a different application.”
  Source: https://github.com/J0shie/Stardew-File-Converter
- Title ID `0100E65002BB8000`:
  Source: https://nxnative.dev/games/stardew-valley (and https://nsw.gitbook.io/guide/huong-dan-nang-cao/su-dung-cheat)
- Transfer guide caution:
  > “Make sure your save files are encoded in UTF-8, NOT UTF-8BOM.”
  > “You do not need to compress your save file from the PC, but your folder structure is crucial …”
  Source: https://www.reddit.com/r/SwitchPirates/comments/1s4ls66/guide_how_to_transfer_stardew_valley_saves (snippet)

**Caveat:** whether **1.6.x** changed the per-file compression (vs the older 1.5.x reports) is **UNVERIFIED**. The structure (folder + `SaveGameInfo`) is stable; verify the compression byte-level before implementing a re-compressor.

---

## Implications for stardewsync (summary of constraints)

1. **The save path is discoverable but not computable.** Title ID ≠ folder name; you must resolve the save-data ID (MeloNX already does this in “Open Save Directory”).
2. **Stock Shortcuts cannot sync it in place.** Pickers grant access but are not a reliable unattended API; `shareddocuments://` only opens Files.
3. **The game’s own format is the only format.** No emulator container/encryption; if you parse/edit, you must handle gzip (main file) and plain `SaveGameInfo`.
4. **Best automation triggers:** Wi-Fi (home SSID) and App (MeloNX closed); no internet-reconnect trigger exists.
5. **A dependable product would need** an in-app save export/import hook (a URL route or App Intent that MeloNX does not currently have) — or syncing a copy the user keeps in a Shortcuts-accessible folder.

---

## Unverified / open items

- Persistence and portability of a Shortcuts picker-granted folder reference to another app’s container (no Apple documentation).
- Whether MeloNX 2.7 still writes `bis/user/savemeta/...` (older layout observation).
- Exact behaviour of the Wi-Fi trigger on iOS 18/26/27 when “Ask Before Running” is disabled (docs say auto-runnable; field reports vary).
- 1.6.x Stardew Switch compression specifics (gzip level/format changes) and whether `SaveGameInfo` is ever compressed.
- Whether the folder in Files is labelled `MeloNX` on every build (display-name dependent).

---

## 10-line summary

1. On iOS, MeloNX’s root is the sandbox `Documents/` folder; there is no `Ryujinx/` subfolder.
2. Saves live at `Documents/bis/user/save/<16-hex saveDataId>/0/` (committed) or `/1` (working), with game files inside.
3. The folder name is a **save-data ID**, not the title ID; it is resolved at runtime from title ID + save type + user.
4. `UIFileSharingEnabled`, `LSSupportsOpeningDocumentsInPlace` and `UISupportsDocumentBrowser` are all set, so the folder shows in Files under On My iPhone → MeloNX.
5. There is no save import/export UI; 2.7’s per-game “Open Save Directory” (User/Device/BCAT) just jumps to the folder in Files.
6. URL schemes are `melonx` (plus legacy `atariemulator`): `game?id=|name=` launches a game, `gameInfo?scheme=` returns the library, and a “Launch Game” App Intent is visible in Shortcuts.
7. Files and other apps can edit Documents in place, but Shortcuts cannot address another app’s On My iPhone container by path — unattended read/write is not reliable.
8. Usable triggers are App (Is Closed/Is Opened) and Wi-Fi (connect/disconnect, specific SSID or Any Network); there is no internet-reconnect trigger.
9. Stardew Switch saves are `<FarmName>_<number>` + `SaveGameInfo` (both required), the main file is gzip-compressed by the game, `SaveGameInfo` is not, and there is no encryption.
10. MeloNX stores those bytes verbatim (no wrapper); the Stardew Switch title ID is `0100E65002BB8000`, but it does not appear in the save folder name.
