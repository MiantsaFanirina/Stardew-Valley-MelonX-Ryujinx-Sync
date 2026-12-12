import assert from "node:assert/strict";
import test from "node:test";
import { createApi } from "../src/api.ts";
import {
  canonicalPath,
  currentPath,
  incomingPath,
  parseIncomingPath,
  validSaveId,
  validUploadId,
  validVersion,
  type BlobEntry,
  type BlobStore,
} from "../src/protocol.ts";

class MemoryBlobStore implements BlobStore {
  blobs = new Map<string, { value: unknown; size: number; uploadedAt: Date }>();

  async createUploadUrl(pathname: string, validUntil: number, maxSize: number): Promise<string> {
    return `https://blob.invalid/put/${encodeURIComponent(pathname)}?until=${validUntil}&max=${maxSize}`;
  }

  async createDownloadUrl(pathname: string, validUntil: number): Promise<string> {
    return `https://blob.invalid/get/${encodeURIComponent(pathname)}?until=${validUntil}`;
  }

  async delete(pathname: string): Promise<void> {
    this.blobs.delete(pathname);
  }

  async exists(pathname: string): Promise<boolean> {
    return this.blobs.has(pathname);
  }

  async getJson(pathname: string): Promise<unknown | null> {
    return this.blobs.get(pathname)?.value ?? null;
  }

  async list(prefix: string): Promise<BlobEntry[]> {
    return Array.from(this.blobs.entries())
      .filter(([pathname]) => pathname.startsWith(prefix))
      .map(([pathname, entry]) => ({
        pathname,
        size: entry.size,
        uploadedAt: entry.uploadedAt,
      }));
  }

  async putJson(pathname: string, value: unknown): Promise<void> {
    this.blobs.set(pathname, {
      value,
      size: JSON.stringify(value).length,
      uploadedAt: new Date(),
    });
  }
}

const saveId = "Farm_123";
const uploadId = "123e4567-e89b-12d3-a456-426614174000";
const version = "a".repeat(64);

function setup() {
  const store = new MemoryBlobStore();
  const api = createApi(store, {
    now: () => 1_700_000_000_000,
    makeId: () => uploadId,
  });
  return { store, api };
}

function request(
  path: string,
  method: string,
  body?: Record<string, unknown>,
): Request {
  return new Request(`https://sync.example${path}`, {
    method,
    headers: {
      ...(body ? { "content-type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
}

test("validates object-key components before constructing blob paths", () => {
  assert.equal(validSaveId(saveId), true);
  assert.equal(validSaveId("../other"), false);
  assert.equal(validSaveId("Farm:123"), false);
  assert.equal(validSaveId("Été Farm_123"), true);
  assert.equal(validVersion(version), true);
  assert.equal(validVersion("short"), false);
  assert.equal(validUploadId(uploadId), true);
  assert.equal(parseIncomingPath(incomingPath(saveId, uploadId))?.saveId, saveId);
  assert.equal(canonicalPath(saveId, version), `canonical/id-${saveId}/${version}.zip`);
});

test("issues a bounded upload URL without an API token", async () => {
  const { api } = setup();
  const accepted = await api(request(
    "/api/v1/iphone/upload-url",
    "POST",
    { save_id: saveId },
  ));

  assert.equal(accepted.status, 200);
  const result = await accepted.json();
  assert.equal(result.upload_id, uploadId);
  assert.equal(result.max_bytes, 50 * 1024 * 1024);
  assert.match(result.upload_url, /incoming%2Fid-Farm_123%2F123e4567/);
});

test("PC receives unprocessed uploads and processing status is visible to the phone", async () => {
  const { api, store } = setup();
  await store.putJson(incomingPath(saveId, uploadId), { uploaded: true });

  const pending = await api(request("/api/v1/pc/pending", "GET"));
  assert.equal(pending.status, 200);
  assert.equal((await pending.json()).pending[0].upload_id, uploadId);

  const complete = await api(request(
    "/api/v1/pc/complete",
    "POST",
    { upload_id: uploadId, save_id: saveId, source_save_id: saveId, action: "uploaded", version },
  ));
  const status = await api(request(
    `/api/v1/iphone/status/${uploadId}`,
    "GET",
  ));

  assert.equal(complete.status, 200);
  assert.equal(status.status, 200);
  assert.equal((await status.json()).action, "uploaded");
  assert.equal(store.blobs.has(incomingPath(saveId, uploadId)), false);
});

test("canonical saves require an uploaded object before commit and issue private download URLs", async () => {
  const { api, store } = setup();
  const uploadUrl = await api(request(
    "/api/v1/pc/canonical-upload-url",
    "POST",
    { save_id: saveId, version },
  ));
  const missingCommit = await api(request(
    "/api/v1/pc/canonical-commit",
    "POST",
    { save_id: saveId, version },
  ));
  assert.equal(uploadUrl.status, 200);
  assert.equal(missingCommit.status, 409);

  await store.putJson(canonicalPath(saveId, version), { uploaded: true });
  const commit = await api(request(
    "/api/v1/pc/canonical-commit",
    "POST",
    { save_id: saveId, version, metadata: { day: 8 } },
  ));
  const latest = await api(request(
    `/api/v1/iphone/latest?save_id=${saveId}`,
    "GET",
  ));
  const current = await api(request(
    `/api/v1/pc/current?save_id=${saveId}`,
    "GET",
  ));
  const latestResult = await latest.json();
  const currentResult = await current.json();

  assert.equal(commit.status, 200);
  assert.equal(latest.status, 200);
  assert.equal(latestResult.version, version);
  assert.match(latestResult.download_url, /canonical%2Fid-Farm_123/);
  assert.equal(currentResult.version, version);
});

test("conflict uploads are retained while completed non-conflicts are deleted", async () => {
  const { api, store } = setup();
  const path = incomingPath(saveId, uploadId);
  await store.putJson(path, { uploaded: true });

  const response = await api(request(
    "/api/v1/pc/complete",
    "POST",
    { upload_id: uploadId, save_id: saveId, source_save_id: saveId, action: "conflict", version },
  ));

  assert.equal(response.status, 200);
  assert.equal(store.blobs.has(path), true);
});

test("uploads queued by the PC remain available for retry", async () => {
  const { api, store } = setup();
  const path = incomingPath(saveId, uploadId);
  await store.putJson(path, { uploaded: true });

  const response = await api(request(
    "/api/v1/pc/complete",
    "POST",
    {
      upload_id: uploadId,
      save_id: saveId,
      source_save_id: saveId,
      action: "queued",
      version,
    },
  ));
  const pending = await api(request("/api/v1/pc/pending", "GET"));

  assert.equal(response.status, 200);
  assert.equal(store.blobs.has(path), true);
  assert.equal((await pending.json()).pending.length, 1);
});

test("a stale canonical commit records a conflict instead of replacing current", async () => {
  const { api, store } = setup();
  const currentVersion = "b".repeat(64);
  const nextVersion = "c".repeat(64);
  await store.putJson(canonicalPath(saveId, currentVersion), { current: true });
  await store.putJson(canonicalPath(saveId, nextVersion), { next: true });
  await store.putJson(currentPath(saveId), {
    save_id: saveId,
    version: currentVersion,
    pathname: canonicalPath(saveId, currentVersion),
  });

  const response = await api(request(
    "/api/v1/pc/canonical-commit",
    "POST",
    { save_id: saveId, version: nextVersion, metadata: { parent_version_id: "d".repeat(64) } },
  ));
  const current = await store.getJson(currentPath(saveId));
  const conflicts = await store.list("conflicts/");

  assert.equal(response.status, 409);
  assert.deepEqual(current, {
    save_id: saveId,
    version: currentVersion,
    pathname: canonicalPath(saveId, currentVersion),
  });
  assert.equal(conflicts.length, 1);
});

test("the phone can acknowledge only the canonical version and the PC can relay it locally", async () => {
  const { api, store } = setup();
  await store.putJson(currentPath(saveId), {
    save_id: saveId,
    version,
    pathname: canonicalPath(saveId, version),
  });

  const accepted = await api(request(
    "/api/v1/iphone/ack",
    "POST",
    { save_id: saveId, version },
  ));
  const pending = await api(request("/api/v1/pc/acks", "GET"));
  const completed = await api(request(
    "/api/v1/pc/ack-complete",
    "POST",
    { save_id: saveId, version },
  ));
  const noPending = await api(request("/api/v1/pc/acks", "GET"));
  const stale = await api(request(
    "/api/v1/iphone/ack",
    "POST",
    { save_id: saveId, version: "f".repeat(64) },
  ));

  assert.equal(accepted.status, 202);
  assert.equal((await pending.json()).pending.length, 1);
  assert.equal(completed.status, 200);
  assert.equal((await noPending.json()).pending.length, 0);
  assert.equal(stale.status, 409);
});
