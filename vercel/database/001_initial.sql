CREATE TABLE IF NOT EXISTS sync_devices (
  device_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  platform TEXT NOT NULL,
  first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  last_sync_at TIMESTAMPTZ
);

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
);

CREATE TABLE IF NOT EXISTS sync_events (
  event_id BIGSERIAL PRIMARY KEY,
  event_type TEXT NOT NULL,
  save_id TEXT,
  device_id TEXT,
  detail JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS sync_conflicts (
  conflict_id BIGSERIAL PRIMARY KEY,
  save_id TEXT NOT NULL,
  current_version TEXT NOT NULL,
  incoming_version TEXT NOT NULL,
  detected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  status TEXT NOT NULL DEFAULT 'open',
  UNIQUE (save_id, current_version, incoming_version)
);

CREATE INDEX IF NOT EXISTS save_versions_history ON save_versions (save_id, created_at DESC);
CREATE INDEX IF NOT EXISTS sync_events_history ON sync_events (created_at DESC);
