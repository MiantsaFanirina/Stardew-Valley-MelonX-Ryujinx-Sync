import { neon } from "@neondatabase/serverless";
import type { CanonicalRecord, SyncMetadataStore } from "./protocol.ts";

export function createMetadataStore(connectionString: string): SyncMetadataStore {
  if (!connectionString) {
    throw new Error("DATABASE_URL is required for persistent synchronization metadata");
  }
  const sql = neon(connectionString);
  let initialized: Promise<void> | undefined;

  async function ensureSchema(): Promise<void> {
    if (!initialized) {
      initialized = (async () => {
        await sql`
          CREATE TABLE IF NOT EXISTS sync_devices (
            device_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            platform TEXT NOT NULL,
            first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            last_sync_at TIMESTAMPTZ
          )
        `;
        await sql`
          CREATE TABLE IF NOT EXISTS save_versions (
            save_id TEXT NOT NULL,
            version_id TEXT NOT NULL,
            parent_version_id TEXT,
            source_device TEXT NOT NULL,
            source_emulator TEXT NOT NULL,
            format_version INTEGER NOT NULL,
            created_at TIMESTAMPTZ NOT NULL,
            blob_path TEXT NOT NULL,
            size_bytes BIGINT NOT NULL,
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            is_current BOOLEAN NOT NULL DEFAULT FALSE,
            PRIMARY KEY (save_id, version_id)
          )
        `;
        await sql`
          CREATE TABLE IF NOT EXISTS sync_events (
            event_id BIGSERIAL PRIMARY KEY,
            event_type TEXT NOT NULL,
            save_id TEXT,
            device_id TEXT,
            detail JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
          )
        `;
        await sql`
          CREATE TABLE IF NOT EXISTS sync_conflicts (
            conflict_id BIGSERIAL PRIMARY KEY,
            save_id TEXT NOT NULL,
            current_version TEXT NOT NULL,
            incoming_version TEXT NOT NULL,
            detected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            status TEXT NOT NULL DEFAULT 'open',
            UNIQUE (save_id, current_version, incoming_version)
          )
        `;
        await sql`CREATE INDEX IF NOT EXISTS save_versions_history ON save_versions (save_id, created_at DESC)`;
        await sql`CREATE INDEX IF NOT EXISTS sync_events_history ON sync_events (created_at DESC)`;
      })();
    }
    await initialized;
  }

  return {
    async recordDevice(deviceId: string, name: string, platform: string): Promise<void> {
      await ensureSchema();
      await sql`
        INSERT INTO sync_devices (device_id, name, platform)
        VALUES (${deviceId}, ${name}, ${platform})
        ON CONFLICT (device_id) DO UPDATE
        SET name = EXCLUDED.name, platform = EXCLUDED.platform, last_seen_at = NOW()
      `;
    },

    async recordVersion(record: CanonicalRecord, size: number): Promise<void> {
      await ensureSchema();
      const metadata = record.metadata ?? {};
      const parentVersion =
        typeof metadata.parent_version_id === "string" ? metadata.parent_version_id : null;
      const sourceDevice =
        typeof metadata.source_device === "string" ? metadata.source_device : "windows-pc";
      const sourceEmulator =
        typeof metadata.source_emulator === "string" ? metadata.source_emulator : "unknown";
      const formatVersion =
        typeof metadata.format_version === "number" ? metadata.format_version : 1;
      const createdAt =
        typeof metadata.created_at === "string" ? metadata.created_at : record.updated_at;
      await sql`
        UPDATE save_versions SET is_current = FALSE WHERE save_id = ${record.save_id}
      `;
      await sql`
        INSERT INTO save_versions (
          save_id, version_id, parent_version_id, source_device, source_emulator,
          format_version, created_at, blob_path, size_bytes, metadata, is_current
        )
        VALUES (
          ${record.save_id}, ${record.version}, ${parentVersion}, ${sourceDevice},
          ${sourceEmulator}, ${formatVersion}, ${createdAt}, ${record.pathname},
          ${size}, ${JSON.stringify(metadata)}::jsonb, TRUE
        )
        ON CONFLICT (save_id, version_id) DO UPDATE SET
          blob_path = EXCLUDED.blob_path,
          size_bytes = EXCLUDED.size_bytes,
          metadata = EXCLUDED.metadata,
          is_current = TRUE
      `;
    },

    async recordEvent(
      eventType: string,
      saveId: string | null,
      deviceId: string | null,
      detail: unknown = {},
    ): Promise<void> {
      await ensureSchema();
      await sql`
        INSERT INTO sync_events (event_type, save_id, device_id, detail)
        VALUES (${eventType}, ${saveId}, ${deviceId}, ${JSON.stringify(detail)}::jsonb)
      `;
    },

    async recordConflict(saveId: string, currentVersion: string, incomingVersion: string): Promise<void> {
      await ensureSchema();
      await sql`
        INSERT INTO sync_conflicts (save_id, current_version, incoming_version)
        VALUES (${saveId}, ${currentVersion}, ${incomingVersion})
        ON CONFLICT (save_id, current_version, incoming_version) DO NOTHING
      `;
    },

    async snapshot() {
      await ensureSchema();
      const [devices, versions, events, conflicts] = await Promise.all([
        sql`SELECT device_id, name, platform, first_seen_at, last_seen_at, last_sync_at
            FROM sync_devices ORDER BY last_seen_at DESC`,
        sql`SELECT save_id, version_id, parent_version_id, source_device, source_emulator,
                   format_version, created_at, blob_path, size_bytes, metadata, is_current
            FROM save_versions ORDER BY created_at DESC LIMIT 100`,
        sql`SELECT event_id, event_type, save_id, device_id, detail, created_at
            FROM sync_events ORDER BY created_at DESC LIMIT 100`,
        sql`SELECT conflict_id, save_id, current_version, incoming_version, detected_at, status
            FROM sync_conflicts WHERE status = 'open' ORDER BY detected_at DESC`,
      ]);
      return {
        devices: devices as Record<string, unknown>[],
        versions: versions as Record<string, unknown>[],
        events: events as Record<string, unknown>[],
        conflicts: conflicts as Record<string, unknown>[],
      };
    },
  };
}
