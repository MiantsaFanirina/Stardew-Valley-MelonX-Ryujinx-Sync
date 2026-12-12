import { NextResponse } from "next/server";
import { createBlobStore } from "../../../../src/blob-store.ts";
import { createMetadataStore } from "../../../../src/metadata-store.ts";
import { validSaveId, validVersion } from "../../../../src/protocol.ts";

export const runtime = "nodejs";

export async function GET(request: Request): Promise<Response> {
  const url = new URL(request.url);
  const saveId = url.searchParams.get("save_id");
  const version = url.searchParams.get("version");
  if (!validSaveId(saveId) || !validVersion(version)) {
    return NextResponse.json({ error: "invalid_version_identity" }, { status: 400 });
  }

  const databaseUrl = process.env.DATABASE_URL;
  if (!databaseUrl || !process.env.BLOB_READ_WRITE_TOKEN) {
    return NextResponse.json({ error: "storage_not_configured" }, { status: 503 });
  }
  const snapshot = await createMetadataStore(databaseUrl).snapshot();
  const record = snapshot.versions.find((item) =>
    item.save_id === saveId && item.version_id === version
  );
  if (!record || typeof record.blob_path !== "string") {
    return NextResponse.json({ error: "version_not_found" }, { status: 404 });
  }
  const validUntil = Date.now() + 5 * 60 * 1000;
  const downloadUrl = await createBlobStore().createDownloadUrl(record.blob_path, validUntil);
  return NextResponse.redirect(downloadUrl, { status: 303 });
}
