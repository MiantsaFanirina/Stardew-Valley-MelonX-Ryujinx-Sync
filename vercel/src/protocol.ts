export const MAX_BUNDLE_BYTES = 50 * 1024 * 1024;
export const MAX_PENDING_UPLOADS = 5;
export const CANONICAL_HISTORY = 3;

export interface BlobEntry {
  pathname: string;
  size: number;
  uploadedAt: Date | string;
}

export interface BlobStore {
  createUploadUrl(pathname: string, validUntil: number, maxSize: number): Promise<string>;
  createDownloadUrl(pathname: string, validUntil: number): Promise<string>;
  delete(pathname: string): Promise<void>;
  exists(pathname: string): Promise<boolean>;
  getJson(pathname: string): Promise<unknown | null>;
  list(prefix: string): Promise<BlobEntry[]>;
  putJson(pathname: string, value: unknown): Promise<void>;
}

export interface ApiConfig {
  metadataStore?: SyncMetadataStore;
  requireMetadataStore?: boolean;
  blobConfigured?: boolean;
  now?: () => number;
  makeId?: () => string;
}

export interface UploadRecord {
  upload_id: string;
  save_id: string | null;
  source_save_id: string | null;
  state: "queued" | "processed";
  action: string;
  version: string | null;
  detail: string | null;
  processed_at: string;
}

export interface AckRecord {
  save_id: string;
  version: string;
  state: "queued" | "processed";
  created_at: string;
  processed_at?: string;
}

export interface CanonicalRecord {
  save_id: string;
  version: string;
  pathname: string;
  metadata: Record<string, unknown>;
  updated_at: string;
}

export interface SyncMetadataStore {
  recordDevice(deviceId: string, name: string, platform: string): Promise<void>;
  recordVersion(record: CanonicalRecord, size: number): Promise<void>;
  recordEvent(eventType: string, saveId: string | null, deviceId: string | null, detail?: unknown): Promise<void>;
  recordConflict(saveId: string, currentVersion: string, incomingVersion: string): Promise<void>;
  snapshot(): Promise<{
    devices: Record<string, unknown>[];
    versions: Record<string, unknown>[];
    events: Record<string, unknown>[];
    conflicts: Record<string, unknown>[];
  }>;
}

export function validSaveId(value: unknown): value is string {
  return (
    typeof value === "string" &&
    value.length > 0 &&
    value.length <= 120 &&
    !/[\/\\:*?"<>|\u0000-\u001f\u007f]/.test(value) &&
    !value.startsWith(".") &&
    value !== "." &&
    value !== ".."
  );
}

export function validVersion(value: unknown): value is string {
  return typeof value === "string" && /^[a-f0-9]{64}$/i.test(value);
}

export function validUploadId(value: unknown): value is string {
  return typeof value === "string" && /^[0-9a-f-]{36}$/i.test(value);
}

export function incomingPath(saveId: string | null, uploadId: string): string {
  return `incoming/${saveId === null ? "auto" : saveIdPath(saveId)}/${uploadId}.zip`;
}

export function currentPath(saveId: string): string {
  return `current/${saveIdPath(saveId)}.json`;
}

export function canonicalPath(saveId: string, version: string): string {
  return `canonical/${saveIdPath(saveId)}/${version}.zip`;
}

export function processedPath(uploadId: string): string {
  return `processed/${uploadId}.json`;
}

export function saveIdPath(saveId: string): string {
  if (!validSaveId(saveId)) {
    throw new TypeError("invalid save identifier");
  }
  return `id-${encodeURIComponent(saveId)}`;
}

export function ackPath(saveId: string, version: string): string {
  return `acks/${saveIdPath(saveId)}/${version}.json`;
}

export function parseIncomingPath(pathname: string): { saveId: string | null; uploadId: string } | null {
  const match = /^incoming\/(auto|id-[^/]{1,360})\/([0-9a-f-]{36})\.zip$/i.exec(pathname);
  if (!match) {
    return null;
  }
  let saveId: string | null = null;
  if (match[1] !== "auto") {
    try {
      saveId = decodeURIComponent(match[1].slice(3));
    } catch {
      return null;
    }
    if (!validSaveId(saveId)) {
      return null;
    }
  }
  return {
    saveId,
    uploadId: match[2],
  };
}
