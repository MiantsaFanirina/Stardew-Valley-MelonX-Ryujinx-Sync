import {
  del,
  get,
  head,
  issueSignedToken,
  list,
  presignUrl,
  put,
} from "@vercel/blob";
import type { BlobEntry, BlobStore } from "./protocol.ts";

export function createBlobStore(): BlobStore {
  return {
    async createUploadUrl(pathname, validUntil, maxSize) {
      const token = await issueSignedToken({
        pathname,
        operations: ["put"],
        validUntil,
        allowedContentTypes: ["application/zip"],
        maximumSizeInBytes: maxSize,
      });
      const result = await presignUrl(token, {
        operation: "put",
        pathname,
        access: "private",
        validUntil,
        allowedContentTypes: ["application/zip"],
        maximumSizeInBytes: maxSize,
        addRandomSuffix: false,
        allowOverwrite: false,
      });
      return result.presignedUrl;
    },

    async createDownloadUrl(pathname, validUntil) {
      const token = await issueSignedToken({
        pathname,
        operations: ["get"],
        validUntil,
      });
      const result = await presignUrl(token, {
        operation: "get",
        pathname,
        access: "private",
        validUntil,
        useCache: false,
      });
      return result.presignedUrl;
    },

    async delete(pathname) {
      await del(pathname);
    },

    async exists(pathname) {
      try {
        await head(pathname);
        return true;
      } catch (error) {
        if (error instanceof Error && /not found|404/i.test(error.message)) {
          return false;
        }
        throw error;
      }
    },

    async getJson(pathname) {
      const result = await get(pathname, { access: "private" });
      if (!result || result.statusCode !== 200 || !result.stream) {
        return null;
      }
      return await new Response(result.stream).json();
    },

    async list(prefix) {
      const result = await list({ prefix, limit: 1000 });
      return result.blobs.map((blob): BlobEntry => ({
        pathname: blob.pathname,
        size: blob.size,
        uploadedAt: blob.uploadedAt,
      }));
    },

    async putJson(pathname, value) {
      await put(pathname, JSON.stringify(value), {
        access: "private",
        addRandomSuffix: false,
        allowOverwrite: true,
        contentType: "application/json",
        cacheControlMaxAge: 0,
      });
    },
  };
}
