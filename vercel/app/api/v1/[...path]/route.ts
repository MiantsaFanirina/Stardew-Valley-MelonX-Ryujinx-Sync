import { createApi } from "../../../../src/api.ts";
import { createBlobStore } from "../../../../src/blob-store.ts";
import { createMetadataStore } from "../../../../src/metadata-store.ts";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const databaseUrl = process.env.DATABASE_URL;
const api = createApi(createBlobStore(), {
  metadataStore: databaseUrl ? createMetadataStore(databaseUrl) : undefined,
  requireMetadataStore: true,
  blobConfigured: Boolean(process.env.BLOB_READ_WRITE_TOKEN),
});

export async function GET(request: Request): Promise<Response> {
  return api(request);
}

export async function POST(request: Request): Promise<Response> {
  return api(request);
}
