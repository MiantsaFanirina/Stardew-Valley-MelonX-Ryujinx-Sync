# Canonical Stardew Valley save format

The canonical package is a ZIP containing:

```text
manifest.json
metadata.json
integrity.json
save-data/
  SaveGameInfo
  <FarmName>_<uniqueId>
  ...other validated save files...
```

`save-data/` contains the game's files only. It never contains an absolute
path, Ryujinx title/profile/save-slot wrapper, or MeloNX save-data-ID/slot
wrapper. The Nintendo Switch save file bytes are copied unchanged; the
adapters do not convert the save to another Stardew Valley platform.

## Metadata

`manifest.json` identifies the package as `stardewsync.canonical-save` and
uses `format_version: 1`. It records the farm save ID, farm identifier,
source emulator and device label, source-format version (currently `null`
because the native files do not provide one), content-addressed version ID,
parent version ID, timestamps, and a sorted file manifest. Each file entry
contains a normalized relative path, byte size, and SHA-256 digest.

The version ID is the SHA-256 of the existing sync engine's sorted
`(relative path, file SHA-256, byte size)` list. It is independent of device
paths and metadata. `metadata.json` contains the parsed Stardew Valley save
metadata. `integrity.json` authenticates the manifest and repeats the file
manifest for cross-checking.

## Validation and installation

Readers reject unsupported schema versions, absolute or traversing paths,
duplicate/case-colliding paths, symbolic links, unlisted archive entries,
oversized archives, bad hashes, invalid save XML, and mismatched version IDs.
Archives are staged before a native install. The target is backed up before
replacement and verified after replacement; a failed verification restores
the prior directory.

## Native adapters

- **MeloNX:** the adapter accepts the committed slot
  `Documents/bis/user/save/<16-hex-save-data-id>/0/`. It does not confuse the
  MeloNX save-data ID with Stardew Valley's `<FarmName>_<uniqueId>` save ID.
  The working slot `1` is deliberately not imported or exported.
- **Ryujinx:** the adapter accepts the discovered farm directory under
  Ryujinx's user/title/save-slot hierarchy. Discovery uses the configured
  Switch title ID `0100e65002bb8000`; only the farm directory's game files
  enter the canonical package.

These directory shapes are grounded in the research and existing discovery
code, but the adapters have only been exercised with generated fixtures. No
real MeloNX or Ryujinx save was available for byte-for-byte device validation.

## iPhone limitation

The Python MeloNX adapter is a format reference and testable conversion
implementation; it cannot run inside Apple Shortcuts. Current research found
no MeloNX save API or Shortcut action, and stock Shortcuts cannot use a
hard-coded path into another app's Files container. A selected Files folder
reference may permit user-mediated access, but its persistent unattended
behavior has not been verified on an iPhone. Therefore this specification
does not imply that the iPhone conversion/install workflow is complete.
