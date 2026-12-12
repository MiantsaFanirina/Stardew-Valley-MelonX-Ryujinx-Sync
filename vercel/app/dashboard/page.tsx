import { createBlobStore } from "../../src/blob-store.ts";
import { createMetadataStore } from "../../src/metadata-store.ts";
import { parseIncomingPath, processedPath } from "../../src/protocol.ts";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

function formatDate(value: unknown): string {
  if (typeof value !== "string" && !(value instanceof Date)) {
    return "Not yet";
  }
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Not yet" : date.toLocaleString();
}

function formatBytes(value: unknown): string {
  if (typeof value !== "number" && typeof value !== "string") {
    return "—";
  }
  const bytes = Number(value);
  if (!Number.isFinite(bytes) || bytes < 0) {
    return "—";
  }
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default async function DashboardPage() {
  const databaseUrl = process.env.DATABASE_URL;
  if (!databaseUrl || !process.env.BLOB_READ_WRITE_TOKEN) {
    return (
      <main className="page-shell">
        <section className="notice-card">
          <div className="eyebrow">SETUP REQUIRED</div>
          <h1>Storage is not connected</h1>
          <p>Configure the persistent database and private Vercel Blob store before using the dashboard.</p>
        </section>
      </main>
    );
  }

  const snapshot = await createMetadataStore(databaseUrl).snapshot();
  const currentVersions = snapshot.versions.filter((item) => item.is_current === true);
  const blobStore = createBlobStore();
  const pendingUploads = [];
  for (const entry of await blobStore.list("incoming/")) {
    const parsed = parseIncomingPath(entry.pathname);
    if (!parsed) continue;
    const status = await blobStore.getJson(processedPath(parsed.uploadId));
    if (!(typeof status === "object" && status !== null && "state" in status && status.state === "processed")) {
      pendingUploads.push(entry);
    }
  }
  const openConflicts = snapshot.conflicts.length;

  return (
    <main className="page-shell">
      <header className="topbar">
        <div>
          <div className="eyebrow">STARDEW SYNC · PUBLIC</div>
          <h1>Save synchronization</h1>
          <p>Canonical Nintendo Switch saves shared between MeloNX and Ryujinx.</p>
        </div>
      </header>

      <section className="metrics-grid" aria-label="Synchronization summary">
        <article className="metric-card">
          <span>Current saves</span>
          <strong>{currentVersions.length}</strong>
          <small>Canonical versions in Blob storage</small>
        </article>
        <article className="metric-card">
          <span>Paired devices</span>
          <strong>{snapshot.devices.length}</strong>
          <small>Last contact recorded in the database</small>
        </article>
        <article className="metric-card">
          <span>Upload activity</span>
          <strong>{pendingUploads.length}</strong>
          <small>Uploads waiting for the PC agent</small>
        </article>
        <article className="metric-card">
          <span>Open conflicts</span>
          <strong>{openConflicts}</strong>
          <small>Versions are preserved; conflicts are not auto-merged</small>
        </article>
      </section>

      <section className="content-card">
        <div className="section-heading">
          <div>
            <div className="eyebrow">CANONICAL SAVE HISTORY</div>
            <h2>Versions</h2>
          </div>
          <span className="section-count">{snapshot.versions.length} records</span>
        </div>
        {snapshot.versions.length === 0 ? (
          <p className="empty-state">No canonical save has been synchronized yet.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Farm / version</th>
                  <th>Source</th>
                  <th>Updated</th>
                  <th>Size</th>
                  <th>Status</th>
                  <th>Backup</th>
                </tr>
              </thead>
              <tbody>
                {snapshot.versions.map((item, index) => (
                  <tr key={`${String(item.save_id)}-${String(item.version_id)}-${index}`}>
                    <td>
                      <strong>{String(item.save_id)}</strong>
                      <code>{String(item.version_id).slice(0, 16)}</code>
                    </td>
                    <td>{String(item.source_device)}<small>{String(item.source_emulator)}</small></td>
                    <td>{formatDate(item.created_at)}</td>
                    <td>{formatBytes(item.size_bytes)}</td>
                    <td><span className={item.is_current ? "status-pill current" : "status-pill"}>{item.is_current ? "Current" : "Backup"}</span></td>
                    <td>
                      <a
                        className="download-link"
                        href={`/api/dashboard/download?save_id=${encodeURIComponent(String(item.save_id))}&version=${encodeURIComponent(String(item.version_id))}`}
                      >
                        Download ZIP
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <div className="two-column">
        <section className="content-card">
          <div className="section-heading">
            <div>
              <div className="eyebrow">DEVICES</div>
              <h2>Last contact</h2>
            </div>
          </div>
          {snapshot.devices.length === 0 ? (
            <p className="empty-state">No device has contacted the service yet.</p>
          ) : snapshot.devices.map((device) => (
            <div className="device-row" key={String(device.device_id)}>
              <div className="device-mark">{device.platform === "ios" ? "iP" : "PC"}</div>
              <div><strong>{String(device.name)}</strong><small>{String(device.platform)}</small></div>
              <time>{formatDate(device.last_seen_at)}</time>
            </div>
          ))}
        </section>

        <section className="content-card">
          <div className="section-heading">
            <div>
              <div className="eyebrow">CONFLICTS</div>
              <h2>Needs review</h2>
            </div>
          </div>
          {snapshot.conflicts.length === 0 ? (
            <p className="empty-state">No unresolved cloud version ancestry conflicts.</p>
          ) : snapshot.conflicts.map((conflict) => (
            <div className="conflict-row" key={String(conflict.conflict_id)}>
              <strong>{String(conflict.save_id)}</strong>
              <small>Current {String(conflict.current_version).slice(0, 12)} · incoming {String(conflict.incoming_version).slice(0, 12)}</small>
              <time>{formatDate(conflict.detected_at)}</time>
            </div>
          ))}
        </section>
      </div>

      <section className="content-card">
        <div className="section-heading">
          <div>
            <div className="eyebrow">ACTIVITY</div>
            <h2>Recent events</h2>
          </div>
        </div>
        {snapshot.events.length === 0 ? (
          <p className="empty-state">No synchronization events have been recorded.</p>
        ) : (
          <div className="activity-list">
            {snapshot.events.slice(0, 20).map((event) => (
              <div className="activity-row" key={String(event.event_id)}>
                <span className="activity-dot" />
                <div><strong>{String(event.event_type).replaceAll("-", " ")}</strong><small>{String(event.save_id ?? "Service")}</small></div>
                <time>{formatDate(event.created_at)}</time>
              </div>
            ))}
          </div>
        )}
      </section>
    </main>
  );
}
