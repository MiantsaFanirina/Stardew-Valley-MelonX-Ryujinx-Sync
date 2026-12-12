import {
  CANONICAL_HISTORY,
  MAX_BUNDLE_BYTES,
  MAX_PENDING_UPLOADS,
  ackPath,
  canonicalPath,
  currentPath,
  incomingPath,
  parseIncomingPath,
  processedPath,
  saveIdPath,
  validSaveId,
  validUploadId,
  validVersion,
  type ApiConfig,
  type BlobStore,
  type CanonicalRecord,
  type UploadRecord,
} from "./protocol.ts";

const TOKEN_TTL_MS = 10 * 60 * 1000;
const DOWNLOAD_TTL_MS = 5 * 60 * 1000;
const COMPLETE_ACTIONS = new Set(["uploaded", "queued", "wait", "noop", "download", "conflict", "error"]);

function isProcessedStatus(status: unknown): boolean {
  return typeof status === "object" && status !== null && "state" in status && status.state === "processed";
}

function json(payload: Record<string, unknown>, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
    },
  });
}

async function readJson(request: Request): Promise<Record<string, unknown> | null> {
  try {
    const body: unknown = await request.json();
    return body !== null && typeof body === "object" && !Array.isArray(body)
      ? (body as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

function parsePath(request: Request): { pathname: string; searchParams: URLSearchParams } {
  const url = new URL(request.url);
  return { pathname: url.pathname.replace(/\/+$/, "") || "/", searchParams: url.searchParams };
}

async function phoneUploadUrl(
  request: Request,
  store: BlobStore,
  config: ApiConfig,
): Promise<Response> {
  const body = await readJson(request);
  if (!body) {
    return json({ error: "invalid_json" }, 400);
  }
  const saveId = body.save_id === undefined || body.save_id === null || body.save_id === ""
    ? null
    : body.save_id;
  if (saveId !== null && !validSaveId(saveId)) {
    return json({ error: "invalid_save_id" }, 400);
  }

  const pending = await store.list("incoming/");
  const active = [];
  for (const entry of pending) {
    const parsed = parseIncomingPath(entry.pathname);
    const status = parsed ? await store.getJson(processedPath(parsed.uploadId)) : null;
    if (parsed && !isProcessedStatus(status)) {
      active.push(entry);
    }
  }
  if (active.length >= MAX_PENDING_UPLOADS) {
    return json({ error: "pending_upload_limit", retry_after: 60 }, 429);
  }

  const uploadId = (config.makeId ?? crypto.randomUUID)();
  const pathname = incomingPath(saveId, uploadId);
  const validUntil = (config.now ?? Date.now)() + TOKEN_TTL_MS;
  const uploadUrl = await store.createUploadUrl(pathname, validUntil, MAX_BUNDLE_BYTES);
  await config.metadataStore?.recordDevice("iphone", "MeloNX iPhone", "ios");
  await config.metadataStore?.recordEvent("upload-url-issued", saveId, "iphone", { upload_id: uploadId });
  return json({
    upload_id: uploadId,
    save_id: saveId,
    upload_url: uploadUrl,
    expires_at: new Date(validUntil).toISOString(),
    max_bytes: MAX_BUNDLE_BYTES,
  });
}

async function phoneStatus(
  request: Request,
  uploadId: string,
  store: BlobStore,
  config: ApiConfig,
): Promise<Response> {
  if (!validUploadId(uploadId)) {
    return json({ error: "invalid_upload_id" }, 400);
  }

  const result = await store.getJson(processedPath(uploadId));
  if (!result) {
    return json({ upload_id: uploadId, state: "pending" }, 202);
  }
  if (typeof result === "object" && result !== null && "state" in result && result.state !== "processed") {
    return json(result as Record<string, unknown>, 202);
  }
  if (
    typeof result !== "object" ||
    !("upload_id" in result) ||
    result.upload_id !== uploadId
  ) {
    return json({ error: "invalid_status_record" }, 500);
  }
  return json(result as Record<string, unknown>);
}

async function phoneLatest(
  request: Request,
  store: BlobStore,
  config: ApiConfig,
  saveIdValue: string | null,
): Promise<Response> {
  if (!validSaveId(saveIdValue)) {
    return json({ error: "invalid_save_id" }, 400);
  }

  const current = await store.getJson(currentPath(saveIdValue));
  if (
    current === null ||
    typeof current !== "object" ||
    !("pathname" in current) ||
    !("version" in current)
  ) {
    return json({ error: "no_canonical_save" }, 404);
  }
  const record = current as CanonicalRecord;
  if (
    record.save_id !== saveIdValue ||
    !validVersion(record.version) ||
    record.pathname !== canonicalPath(record.save_id, record.version)
  ) {
    return json({ error: "invalid_canonical_record" }, 500);
  }

  const validUntil = (config.now ?? Date.now)() + DOWNLOAD_TTL_MS;
  const downloadUrl = await store.createDownloadUrl(record.pathname, validUntil);
  return json({
    save_id: record.save_id,
    version: record.version,
    metadata: record.metadata,
    download_url: downloadUrl,
    expires_at: new Date(validUntil).toISOString(),
  });
}

async function pcPending(
  request: Request,
  store: BlobStore,
  config: ApiConfig,
): Promise<Response> {
  const entries = await store.list("incoming/");
  const pending = [];
  for (const entry of entries) {
    const parsed = parseIncomingPath(entry.pathname);
    const status = parsed ? await store.getJson(processedPath(parsed.uploadId)) : null;
    if (!parsed || isProcessedStatus(status)) {
      continue;
    }
    const validUntil = (config.now ?? Date.now)() + DOWNLOAD_TTL_MS;
    pending.push({
      upload_id: parsed.uploadId,
      save_id: parsed.saveId,
      source_save_id: parsed.saveId,
      size: entry.size,
      uploaded_at: new Date(entry.uploadedAt).toISOString(),
      download_url: await store.createDownloadUrl(entry.pathname, validUntil),
    });
    if (pending.length >= MAX_PENDING_UPLOADS) {
      break;
    }
  }
  return json({ pending });
}

async function pcCurrent(
  request: Request,
  store: BlobStore,
  config: ApiConfig,
  saveIdValue: string | null,
): Promise<Response> {
  if (!validSaveId(saveIdValue)) {
    return json({ error: "invalid_save_id" }, 400);
  }
  const current = await store.getJson(currentPath(saveIdValue));
  if (current === null) {
    return json({ error: "no_canonical_save" }, 404);
  }
  if (
    typeof current !== "object" ||
    !("save_id" in current) ||
    !("version" in current) ||
    !("pathname" in current) ||
    current.save_id !== saveIdValue ||
    !validVersion(current.version) ||
    current.pathname !== canonicalPath(saveIdValue, current.version)
  ) {
    return json({ error: "invalid_canonical_record" }, 500);
  }
  return json(current as Record<string, unknown>);
}

async function pcCanonicalUploadUrl(
  request: Request,
  store: BlobStore,
  config: ApiConfig,
): Promise<Response> {
  const body = await readJson(request);
  if (!body) {
    return json({ error: "invalid_json" }, 400);
  }
  if (!validSaveId(body.save_id) || !validVersion(body.version)) {
    return json({ error: "invalid_canonical_identity" }, 400);
  }

  const pathname = canonicalPath(body.save_id, body.version);
  const validUntil = (config.now ?? Date.now)() + TOKEN_TTL_MS;
  const uploadUrl = await store.createUploadUrl(pathname, validUntil, MAX_BUNDLE_BYTES);
  return json({
    save_id: body.save_id,
    version: body.version,
    pathname,
    upload_url: uploadUrl,
    expires_at: new Date(validUntil).toISOString(),
    max_bytes: MAX_BUNDLE_BYTES,
  });
}

async function pcCommitCanonical(
  request: Request,
  store: BlobStore,
  config: ApiConfig,
): Promise<Response> {
  const body = await readJson(request);
  if (!body || !validSaveId(body.save_id) || !validVersion(body.version)) {
    return json({ error: "invalid_canonical_identity" }, 400);
  }
  const pathname = canonicalPath(body.save_id, body.version);
  if (!await store.exists(pathname)) {
    return json({ error: "canonical_bundle_missing" }, 409);
  }

  const metadata =
    body.metadata !== null && typeof body.metadata === "object" && !Array.isArray(body.metadata)
      ? (body.metadata as Record<string, unknown>)
      : {};
  const previous = await store.getJson(currentPath(body.save_id));
  if (
    typeof previous === "object" &&
    previous !== null &&
    "version" in previous &&
    previous.version !== body.version &&
    metadata.parent_version_id !== previous.version
  ) {
    await store.putJson(
      `conflicts/${saveIdPath(body.save_id)}/${body.version}.json`,
      {
        save_id: body.save_id,
        current_version: previous.version,
        incoming_version: body.version,
        detected_at: new Date((config.now ?? Date.now)()).toISOString(),
      },
    );
    if (typeof previous.version === "string" && validVersion(previous.version)) {
      await config.metadataStore?.recordConflict(body.save_id, previous.version, body.version);
    }
    await config.metadataStore?.recordEvent("canonical-conflict", body.save_id, "windows-pc", {
      current_version: previous.version,
      incoming_version: body.version,
    });
    return json({ error: "canonical_parent_mismatch", conflict: true }, 409);
  }
  const record: CanonicalRecord = {
    save_id: body.save_id,
    version: body.version,
    pathname,
    metadata,
    updated_at: new Date((config.now ?? Date.now)()).toISOString(),
  };
  await store.putJson(currentPath(body.save_id), record);

  const versions = (await store.list(`canonical/${saveIdPath(body.save_id)}/`))
    .filter((entry) => entry.pathname.endsWith(".zip"))
    .sort((left, right) => new Date(right.uploadedAt).getTime() - new Date(left.uploadedAt).getTime());
  for (const old of versions.slice(CANONICAL_HISTORY)) {
    if (old.pathname !== pathname) {
      await store.delete(old.pathname);
    }
  }

  const blob = versions.find((entry) => entry.pathname === pathname);
  await config.metadataStore?.recordVersion(record, blob?.size ?? 0);
  await config.metadataStore?.recordDevice("windows-pc", "Windows PC", "windows");
  await config.metadataStore?.recordEvent("canonical-version-committed", body.save_id, "windows-pc", {
    version: body.version,
  });
  return json({ saved: true, save_id: body.save_id, version: body.version });
}

async function phoneAck(
  request: Request,
  store: BlobStore,
  config: ApiConfig,
): Promise<Response> {
  const body = await readJson(request);
  if (!body || !validSaveId(body.save_id) || !validVersion(body.version)) {
    return json({ error: "invalid_acknowledgement" }, 400);
  }
  const current = await store.getJson(currentPath(body.save_id));
  if (typeof current !== "object" || current === null || !("version" in current) || current.version !== body.version) {
    return json({ error: "acknowledged_version_is_not_current" }, 409);
  }
  const record = {
    save_id: body.save_id,
    version: body.version,
    state: "queued",
    created_at: new Date((config.now ?? Date.now)()).toISOString(),
  };
  await store.putJson(ackPath(body.save_id, body.version), record);
  await config.metadataStore?.recordDevice("iphone", "MeloNX iPhone", "ios");
  await config.metadataStore?.recordEvent("save-acknowledged", body.save_id, "iphone", {
    version: body.version,
  });
  return json({ accepted: true, state: "queued" }, 202);
}

async function pcAcks(request: Request, store: BlobStore, config: ApiConfig): Promise<Response> {
  const pending = [];
  for (const entry of await store.list("acks/")) {
    const record = await store.getJson(entry.pathname);
    if (
      typeof record === "object" &&
      record !== null &&
      "save_id" in record &&
      "version" in record &&
      "state" in record &&
      record.state === "queued" &&
      validSaveId(record.save_id) &&
      validVersion(record.version)
    ) {
      pending.push({ save_id: record.save_id, version: record.version });
    }
  }
  return json({ pending });
}

async function pcAckComplete(
  request: Request,
  store: BlobStore,
  config: ApiConfig,
): Promise<Response> {
  const body = await readJson(request);
  if (!body || !validSaveId(body.save_id) || !validVersion(body.version)) {
    return json({ error: "invalid_acknowledgement" }, 400);
  }
  const pathname = ackPath(body.save_id, body.version);
  const record = await store.getJson(pathname);
  if (typeof record !== "object" || record === null || !("state" in record) || record.state !== "queued") {
    return json({ error: "acknowledgement_not_pending" }, 404);
  }
  await store.putJson(pathname, {
    ...record,
    state: "processed",
    processed_at: new Date((config.now ?? Date.now)()).toISOString(),
  });
  return json({ saved: true });
}

async function pcComplete(
  request: Request,
  store: BlobStore,
  config: ApiConfig,
): Promise<Response> {
  const body = await readJson(request);
  if (!body || !validUploadId(body.upload_id)) {
    return json({ error: "invalid_upload_id" }, 400);
  }
  if (!COMPLETE_ACTIONS.has(String(body.action))) {
    return json({ error: "invalid_action" }, 400);
  }
  if (body.save_id !== null && body.save_id !== undefined && !validSaveId(body.save_id)) {
    return json({ error: "invalid_save_id" }, 400);
  }
  const sourceSaveId = body.source_save_id ?? body.save_id ?? null;
  if (sourceSaveId !== null && !validSaveId(sourceSaveId)) {
    return json({ error: "invalid_source_save_id" }, 400);
  }
  if (body.version !== null && body.version !== undefined && !validVersion(body.version)) {
    return json({ error: "invalid_version" }, 400);
  }
  if (body.detail !== null && body.detail !== undefined && typeof body.detail !== "string") {
    return json({ error: "invalid_detail" }, 400);
  }

  const isQueued = body.action === "queued" || body.action === "wait";
  const record: UploadRecord = {
    upload_id: body.upload_id,
    save_id: (body.save_id as string | null | undefined) ?? null,
    source_save_id: sourceSaveId as string | null,
    state: isQueued ? "queued" : "processed",
    action: String(body.action),
    version: (body.version as string | null | undefined) ?? null,
    detail: (body.detail as string | null | undefined) ?? null,
    processed_at: new Date((config.now ?? Date.now)()).toISOString(),
  };
  await store.putJson(processedPath(record.upload_id), record);

  const incoming = incomingPath(sourceSaveId as string | null, record.upload_id);
  const preserveIncoming = isQueued || record.action === "conflict" || record.action === "error";
  if (!preserveIncoming) {
    await store.delete(incoming);
  } else if (record.action === "conflict" || record.action === "error") {
    const conflicts = [];
    for (const entry of await store.list("incoming/")) {
      const parsed = parseIncomingPath(entry.pathname);
      if (!parsed) {
        continue;
      }
      const status = await store.getJson(processedPath(parsed.uploadId));
      if (
        typeof status === "object" &&
        status !== null &&
        "state" in status &&
        status.state === "processed" &&
        "action" in status &&
        (status.action === "conflict" || status.action === "error")
      ) {
        conflicts.push(entry);
      }
    }
    conflicts.sort((left, right) => new Date(right.uploadedAt).getTime() - new Date(left.uploadedAt).getTime());
    for (const old of conflicts.slice(3)) {
      await store.delete(old.pathname);
    }
  }
  await config.metadataStore?.recordDevice("windows-pc", "Windows PC", "windows");
  await config.metadataStore?.recordEvent(`upload-${record.action}`, record.save_id, "windows-pc", {
    upload_id: record.upload_id,
    version: record.version,
  });
  return json({ saved: true, upload_id: record.upload_id });
}

export function createApi(store: BlobStore, config: ApiConfig) {
  return async function handle(request: Request): Promise<Response> {
    const { pathname, searchParams } = parsePath(request);
    try {
      if (pathname === "/api/v1/health" && request.method === "GET") {
        return json({
          status: "ok",
          storage: config.blobConfigured === false ? "not_configured" : "private_blob",
          database: config.metadataStore ? "configured" : "not_configured",
        });
      }
      if (config.blobConfigured === false) {
        return json({ error: "private_blob_not_configured" }, 503);
      }
      if (config.requireMetadataStore && !config.metadataStore) {
        return json({ error: "persistent_database_not_configured" }, 503);
      }
      if (pathname === "/api/v1/iphone/upload-url" && request.method === "POST") {
        return await phoneUploadUrl(request, store, config);
      }
      const statusMatch = /^\/api\/v1\/iphone\/status\/([^/]+)$/.exec(pathname);
      if (statusMatch && request.method === "GET") {
        return await phoneStatus(request, statusMatch[1], store, config);
      }
      if (pathname === "/api/v1/iphone/latest" && request.method === "GET") {
        return await phoneLatest(request, store, config, searchParams.get("save_id"));
      }
      if (pathname === "/api/v1/iphone/ack" && request.method === "POST") {
        return await phoneAck(request, store, config);
      }
      if (pathname === "/api/v1/pc/pending" && request.method === "GET") {
        return await pcPending(request, store, config);
      }
      if (pathname === "/api/v1/pc/acks" && request.method === "GET") {
        return await pcAcks(request, store, config);
      }
      if (pathname === "/api/v1/pc/ack-complete" && request.method === "POST") {
        return await pcAckComplete(request, store, config);
      }
      if (pathname === "/api/v1/pc/current" && request.method === "GET") {
        return await pcCurrent(request, store, config, searchParams.get("save_id"));
      }
      if (pathname === "/api/v1/pc/canonical-upload-url" && request.method === "POST") {
        return await pcCanonicalUploadUrl(request, store, config);
      }
      if (pathname === "/api/v1/pc/canonical-commit" && request.method === "POST") {
        return await pcCommitCanonical(request, store, config);
      }
      if (pathname === "/api/v1/pc/complete" && request.method === "POST") {
        return await pcComplete(request, store, config);
      }
      return json({ error: "not_found" }, 404);
    } catch (error) {
      console.error("Vercel sync API operation failed", error);
      return json({ error: "storage_operation_failed" }, 503);
    }
  };
}
