export type Game = {
  identity_key: string
  game_name: string
  title_id: string
  save_type: string
  save_index: number
  user_id: string
  icloud_id: string
  ryujinx_id: string
  icloud_path: string
  ryujinx_path: string
  state: string
  detail: string
  last_sync_utc: string
  direction: string
  icloud_time: number
  ryujinx_time: number
  paired: boolean
  has_progress: boolean
}

export type Snapshot = {
  icloud_dir: string
  ryujinx_dir: string
  ryujinx_data: string
  games: Game[]
  icloud_count: number
  ryujinx_count: number
  paired_count: number
  awaiting_first_sync: number
  icloud_only_count: number
  ryujinx_only_count: number
  icloud_newer_count: number
  pc_newer_count: number
  conflict_count: number
  error: string
}

export type StatusPayload = {
  snapshot: Snapshot
  env_error: string
  ryujinx_running: boolean
  service_running: boolean
  startup_installed: boolean
  config: any
}

declare global {
  interface Window {
    pywebview?: { api: any }
  }
}

async function waitForApi(): Promise<any> {
  if (window.pywebview?.api) return window.pywebview.api
  await new Promise<void>((resolve) => {
    window.addEventListener('pywebviewready', () => resolve(), { once: true })
  })
  return window.pywebview!.api
}

export const api = {
  async getStatus(): Promise<StatusPayload> { return (await waitForApi()).get_status() },
  async getAppInfo() { return (await waitForApi()).get_app_info() },
  async saveSettings(payload: any) { return (await waitForApi()).save_settings(payload) },
  async syncNow() { return (await waitForApi()).sync_now() },
  async checkNow() { return (await waitForApi()).check_now() },
  async syncSelected(identityKey: string, direction: string) { return (await waitForApi()).sync_selected(identityKey, direction) },
  async getBackups() { return (await waitForApi()).get_backups() },
  async openBackupsFolder() { return (await waitForApi()).open_backups_folder() },
  async getLog(tail = 500) { return (await waitForApi()).get_log(tail) },
  async openLogFile() { return (await waitForApi()).open_log_file() },
  async clearLog() { return (await waitForApi()).clear_log() },
  async startBackground() { return (await waitForApi()).start_background_sync() },
  async stopBackground() { return (await waitForApi()).stop_background_sync() },
  async toggleStartup(enabled: boolean) { return (await waitForApi()).toggle_startup(enabled) },
  async pickFolder(title: string) { return (await waitForApi()).pick_folder(title) },
  async openPath(path: string) { return (await waitForApi()).open_path(path) },
  async rebuildNames() { return (await waitForApi()).rebuild_name_cache_action() },
  async dedupeNow() { return (await waitForApi()).dedupe_now() },
  async getArtwork(names: string[]) { return (await waitForApi()).get_artwork_for_names(names) },
  async clearArtwork() { return (await waitForApi()).clear_artwork_cache() },
}
