import { useEffect, useMemo, useRef, useState } from 'react'
import { Home, LayoutGrid, ScrollText, Archive, Settings as SettingsIcon, CircleHelp, X, Loader2, RefreshCw } from 'lucide-react'
import { api, Game, StatusPayload } from './lib/api'

type Page = 'home' | 'library' | 'activity' | 'backups' | 'settings' | 'help'

const NAV: { id: Page; label: string; icon: any }[] = [
  { id: 'home', label: 'Home', icon: Home },
  { id: 'library', label: 'Library', icon: LayoutGrid },
  { id: 'activity', label: 'Activity', icon: ScrollText },
  { id: 'backups', label: 'Backups', icon: Archive },
  { id: 'settings', label: 'Settings', icon: SettingsIcon },
  { id: 'help', label: 'Help', icon: CircleHelp },
]

function fmtTime(ts?: number) {
  if (!ts) return '—'
  const d = new Date(ts * 1000)
  return d.toLocaleString()
}

function stateTone(state: string) {
  const s = state.toLowerCase()
  if (s.includes('sync') || s === 'ready to sync' || s === 'in sync') return 'ok'
  if (s.includes('conflict') || s.includes('both changed') || s.includes('differ')) return 'warn'
  if (s.includes('only') || s.includes('waiting') || s.includes('no save')) return 'muted'
  return 'muted'
}

export default function App() {
  const [page, setPage] = useState<Page>('home')
  const [status, setStatus] = useState<StatusPayload | null>(null)
  const [busy, setBusy] = useState('')
  const [notice, setNotice] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('all')
  const [selected, setSelected] = useState<string>('')
  const [art, setArt] = useState<Record<string, { cover?: string; icon?: string }>>({})
  const [logText, setLogText] = useState('')
  const [backups, setBackups] = useState<any[]>([])
  const [settingsDraft, setSettingsDraft] = useState<any>(null)
  const [artLoading, setArtLoading] = useState(true)
  const [initialLoading, setInitialLoading] = useState(true)
  const artNamesKey = useRef('')
  const hasLoaded = useRef(false)
  const bootStart = useRef(Date.now())

  async function loadArtwork(names: string[]) {
    setArtLoading(true)
    try {
      const a = await api.getArtwork(names)
      if (a?.ok) setArt(a.artwork || {})
    } catch {
      // Artwork is optional. Keep the letter tiles on failure.
    } finally {
      setArtLoading(false)
    }
  }

  async function loadStatus(silent = false) {
    try {
      if (!silent) setBusy('Loading…')
      const s = await api.getStatus()
      setStatus(s)
      setSettingsDraft(s.config)
      const names = s.snapshot.games.map(g => g.game_name)
      if (names.length) {
        const key = names.join('|')
        if (key !== artNamesKey.current) {
          artNamesKey.current = key
          loadArtwork(names)
        }
      } else {
        setArtLoading(false)
      }
      if (!selected && s.snapshot.games[0]) setSelected(s.snapshot.games[0].identity_key)
    } catch (e: any) {
      setNotice({ kind: 'err', text: e?.message || String(e) })
    } finally {
      if (!silent) setBusy('')
      if (!hasLoaded.current) {
        hasLoaded.current = true
        // Keep the boot screen visible for at least 5 seconds.
        const wait = Math.max(0, 5000 - (Date.now() - bootStart.current))
        window.setTimeout(() => setInitialLoading(false), wait)
      }
    }
  }

  async function loadLog() {
    const r = await api.getLog(500)
    if (r?.ok) setLogText(r.text || '')
  }
  async function loadBackups() {
    const r = await api.getBackups()
    if (r?.ok) setBackups(r.backups || [])
  }

  useEffect(() => { loadStatus() }, [])
  useEffect(() => { if (page === 'activity') loadLog(); if (page === 'backups') loadBackups() }, [page])
  useEffect(() => {
    const t = setInterval(() => { loadStatus(true); if (page === 'activity') loadLog() }, 8000)
    return () => clearInterval(t)
  }, [page])

  const games = status?.snapshot.games || []
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    return games.filter(g => {
      if (q && !`${g.game_name} ${g.title_id}`.toLowerCase().includes(q)) return false
      switch (filter) {
        case 'both': return !!g.icloud_path && !!g.ryujinx_path
        case 'one': return !(g.icloud_path && g.ryujinx_path)
        case 'synced': return g.state.toLowerCase().includes('in sync')
        case 'attention': return !g.state.toLowerCase().includes('in sync')
        default: return true
      }
    })
  }, [games, query, filter])

  const selectedGame = games.find(g => g.identity_key === selected) || filtered[0] || games[0] || null

  function applyServiceStatus(r: any) {
    const st = r?.status
    if (!st) return
    setStatus(prev => prev ? {
      ...prev,
      service_running: !!st.running,
      startup_installed: !!st.startup_installed,
      ryujinx_running: st.ryujinx_running ?? prev.ryujinx_running,
    } : prev)
  }

  async function run(action: () => Promise<any>, okMsg?: string, after?: () => Promise<any>) {
    try {
      setBusy('Working…')
      const r = await action()
      if (r?.ok === false) setNotice({ kind: 'err', text: r.message || 'Action failed.' })
      else { if (okMsg) setNotice({ kind: 'ok', text: okMsg }); if (after) await after(); else await loadStatus(true) }
    } catch (e: any) {
      setNotice({ kind: 'err', text: e?.message || String(e) })
    } finally { setBusy('') }
  }

  const snap = status?.snapshot
  if (initialLoading) {
    return (
      <div className="boot">
        <div className="bootLogo"><img src="./logo.png" alt="" /></div>
        <div className="bootName">SwitchSync</div>
        <div className="bootSub">Loading your saves…</div>
        <div className="bootBar"><span /></div>
      </div>
    )
  }
  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <div className="brandMark logoMark">
            <img src="./logo.png" alt="SwitchSync logo" className="brandLogo" />
          </div>
          <div>
            <div className="brandName">SwitchSync</div>
            <div className="brandSub">Save sync for MelonX & Ryujinx</div>
          </div>
        </div>
        <nav className="nav">
          {NAV.map(n => (
            <button key={n.id} className={`navItem ${page === n.id ? 'active' : ''}`} onClick={() => setPage(n.id)}>
              <span className="navIcon"><n.icon size={18} strokeWidth={1.8} /></span>
              <span>{n.label}</span>
            </button>
          ))}
        </nav>
        <div className="sidebarFoot">
          <div className={`statusDot ${status?.service_running ? 'on' : ''}`} />
          <div>
            <div className="sideFootLabel">{status?.service_running ? 'Background sync running' : 'Background sync stopped'}</div>
            <div className="sideFootSub">{status?.ryujinx_running ? 'Ryujinx is running' : 'Ryujinx not running'}</div>
          </div>
        </div>
      </aside>

      <main className="main">
        <header className="topbar">
          <div>
            <div className="pageTitle">{NAV.find(n=>n.id===page)?.label}</div>
            <div className="pageSub">
              {page === 'home' && 'Overview of your saves and sync status.'}
              {page === 'library' && 'All detected games. Pick one to inspect or sync manually.'}
              {page === 'activity' && 'Recent sync activity and logs.'}
              {page === 'backups' && 'Backups created before overwriting saves.'}
              {page === 'settings' && 'Folders, sync behavior, and app options.'}
              {page === 'help' && 'How SwitchSync works and how to fix common issues.'}
            </div>
          </div>
          <div className="topbarActions">
            {busy && <span className="busyPill"><Loader2 size={14} className="spin" /><span>{busy}</span></span>}
            <button className="btn ghost" onClick={() => run(() => api.checkNow(), 'Check completed.')}>Check now</button>
            <button className="btn primary" onClick={() => run(() => api.syncNow(), 'Sync completed.')}>Sync now</button>
          </div>
        </header>

        {notice && (
          <div className={`notice ${notice.kind}`}>
            <span>{notice.text}</span>
            <button className="iconBtn" aria-label="Dismiss" onClick={() => setNotice(null)}><X size={16} /></button>
          </div>
        )}
        {status?.snapshot.error && <div className="notice warn"><span>{status.snapshot.error}</span></div>}

        <div className="content">
          {page === 'home' && (
            <div className="page pageEnter">
              <div className="stats">
                <Stat label="Paired games" value={snap?.paired_count ?? 0} />
                <Stat label="iCloud saves" value={snap?.icloud_count ?? 0} />
                <Stat label="Ryujinx saves" value={snap?.ryujinx_count ?? 0} />
                <Stat label="Need attention" value={(snap?.conflict_count ?? 0) + (snap?.icloud_newer_count ?? 0) + (snap?.pc_newer_count ?? 0)} tone="warn" />
              </div>
              <div className="grid2">
                <section className="panel">
                  <div className="panelHead">
                    <div><div className="panelTitle">Recent games</div><div className="panelSub">Games detected on this PC / iCloud.</div></div>
                    <button className="btn ghost" onClick={() => setPage('library')}>Open library</button>
                  </div>
                  <div className="list">
                    {games.slice(0, 8).map(g => (
                      <button key={g.identity_key} className="listRow" onClick={() => { setSelected(g.identity_key); setPage('library') }}>
                        <div className="listMain">
                          <div className="listTitle">{g.game_name}</div>
                          <div className="listMeta">{g.state} · {g.icloud_path ? 'iCloud' : ''}{g.icloud_path && g.ryujinx_path ? ' + ' : ''}{g.ryujinx_path ? 'Ryujinx' : ''}</div>
                        </div>
                        <span className={`pill ${stateTone(g.state)}`}>{g.state}</span>
                      </button>
                    ))}
                    {!games.length && <div className="empty">No saves found yet. Check your folders in Settings.</div>}
                  </div>
                </section>

                <section className="panel">
                  <div className="panelHead">
                    <div><div className="panelTitle">Background sync</div><div className="panelSub">The watcher syncs when Ryujinx opens/closes.</div></div>
                  </div>
                  <div className="kv">
                    <Row label="Service" value={status?.service_running ? 'Running' : 'Stopped'} />
                    <Row label="Run at sign-in" value={status?.startup_installed ? 'Enabled' : 'Disabled'} />
                    <Row label="Ryujinx" value={status?.ryujinx_running ? 'Running' : 'Not running'} />
                    <Row label="iCloud folder" value={snap?.icloud_dir || 'Not set'} mono />
                    <Row label="Ryujinx saves" value={snap?.ryujinx_dir || 'Not found'} mono />
                  </div>
                  <div className="panelActions">
                    {status?.service_running
                      ? <button className="btn" onClick={() => run(async () => { const r = await api.stopBackground(); applyServiceStatus(r); return r }, 'Background sync stopped.')}>Stop background sync</button>
                      : <button className="btn primary" onClick={() => run(async () => { const r = await api.startBackground(); applyServiceStatus(r); return r }, 'Background sync started.')}>Start background sync</button>}
                    <button className="btn ghost" onClick={() => run(async () => { const r = await api.toggleStartup(!status?.startup_installed); applyServiceStatus(r); return r }, status?.startup_installed ? 'Startup disabled.' : 'Startup enabled.')}>
                      {status?.startup_installed ? 'Disable startup' : 'Enable startup'}
                    </button>
                  </div>
                </section>
              </div>
            </div>
          )}

          {page === 'library' && (
            <div className="page libraryLayout pageEnter">
              <section className="panel">
                <div className="panelHead">
                  <div><div className="panelTitle">Library</div><div className="panelSub">{filtered.length} of {games.length} games</div></div>
                </div>
                <div className="toolbar">
                  <input className="input search" placeholder="Search games..." value={query} onChange={e => setQuery(e.target.value)} />
                  <div className="filters">
                    {['all','both','one','synced','attention'].map(f => (
                      <button key={f} className={`chip ${filter===f?'active':''}`} onClick={() => setFilter(f)}>
                        {{all:'All',both:'Both sides',one:'One side',synced:'In sync',attention:'Needs attention'}[f]}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="cards">
                  {filtered.map(g => {
                    const entry = art[g.game_name]
                    const cover = entry?.cover
                    const coverLoading = artLoading && !cover
                    return (
                      <button key={g.identity_key} className={`gameCard ${selectedGame?.identity_key===g.identity_key?'selected':''}`} onClick={() => setSelected(g.identity_key)}>
                        <div className="cover">
                          <div className="coverFallback"><span>{(g.game_name || '?').slice(0,1).toUpperCase()}</span></div>
                          {coverLoading && <div className="coverSkeleton skeleton" />}
                          {cover && !coverLoading && <img className="coverImg" src={cover} alt="" onError={e => { e.currentTarget.style.display = 'none' }} />}
                          <span className={`pill coverPill ${stateTone(g.state)}`}>{g.state}</span>
                          {entry?.icon && <img className="gameIcon" src={entry.icon} alt="" onError={e => { e.currentTarget.style.display = 'none' }} />}
                        </div>
                        <div className="cardBody">
                          <div className="cardTitle" title={g.game_name}>{g.game_name}</div>
                          <div className="cardMeta">{g.save_type || 'Save'} · {g.icloud_path && g.ryujinx_path ? 'iCloud + PC' : g.icloud_path ? 'iCloud only' : 'PC only'}</div>
                        </div>
                      </button>
                    )
                  })}
                  {!filtered.length && <div className="empty">No games match this filter.</div>}
                </div>
              </section>

              <section className="panel detailPanel">
                <div className="panelHead"><div><div className="panelTitle">Details</div><div className="panelSub">Selected save profile.</div></div></div>
                {selectedGame ? (
                  <div className="detail">
                    <div className="detailHero">
                      <div className="detailCoverWrap">
                        <div className="detailCover fallback">{(selectedGame.game_name || '?').slice(0,1).toUpperCase()}</div>
                        {artLoading && !art[selectedGame.game_name]?.cover && <div className="detailCover skeleton" />}
                        {art[selectedGame.game_name]?.cover && <img className="detailCover detailCoverImg" src={art[selectedGame.game_name]?.cover} alt="" onError={e => { e.currentTarget.style.display = 'none' }} />}
                      </div>
                      <div>
                        <div className="detailName">{selectedGame.game_name}</div>
                        <div className="detailId">{selectedGame.title_id || selectedGame.identity_key}</div>
                        <span className={`pill ${stateTone(selectedGame.state)}`}>{selectedGame.state}</span>
                      </div>
                    </div>
                    <div className="kv">
                      <Row label="iPhone / iCloud" value={selectedGame.icloud_path ? 'Present' : 'Missing'} />
                      <Row label="Ryujinx / PC" value={selectedGame.ryujinx_path ? 'Present' : 'Missing'} />
                      <Row label="Last iCloud change" value={fmtTime(selectedGame.icloud_time)} />
                      <Row label="Last PC change" value={fmtTime(selectedGame.ryujinx_time)} />
                      <Row label="Last sync" value={selectedGame.last_sync_utc || 'Never'} />
                      <Row label="iCloud path" value={selectedGame.icloud_path || '—'} mono />
                      <Row label="Ryujinx path" value={selectedGame.ryujinx_path || '—'} mono />
                    </div>
                    <div className="detailText">{selectedGame.detail || 'No details.'}</div>
                    <div className="panelActions wrap">
                      <button className="btn" disabled={!selectedGame.icloud_path} onClick={() => run(() => api.syncSelected(selectedGame.identity_key,'icloud_to_ryujinx'), 'Copied iCloud → PC.')}>Use iCloud save on PC</button>
                      <button className="btn" disabled={!selectedGame.ryujinx_path} onClick={() => run(() => api.syncSelected(selectedGame.identity_key,'ryujinx_to_icloud'), 'Copied PC → iCloud.')}>Use PC save on iPhone</button>
                      {selectedGame.icloud_path && <button className="btn ghost" onClick={() => api.openPath(selectedGame.icloud_path)}>Open iCloud folder</button>}
                      {selectedGame.ryujinx_path && <button className="btn ghost" onClick={() => api.openPath(selectedGame.ryujinx_path)}>Open PC folder</button>}
                    </div>
                  </div>
                ) : <div className="empty">Select a game.</div>}
              </section>
            </div>
          )}

          {page === 'activity' && (
            <div className="page pageEnter">
              <section className="panel">
                <div className="panelHead">
                  <div><div className="panelTitle">Activity log</div><div className="panelSub">What SwitchSync did recently.</div></div>
                  <div className="rowGap">
                    <button className="btn ghost" onClick={loadLog}><RefreshCw size={14} /> Refresh</button>
                    <button className="btn ghost" onClick={() => run(() => api.openLogFile(), undefined, async()=>{})}>Open log file</button>
                    <button className="btn ghost" onClick={() => run(() => api.clearLog(), 'Log cleared.', loadLog)}>Clear</button>
                  </div>
                </div>
                <pre className="logView">{logText || 'No log entries yet.'}</pre>
              </section>
            </div>
          )}

          {page === 'backups' && (
            <div className="page pageEnter">
              <section className="panel">
                <div className="panelHead">
                  <div><div className="panelTitle">Backups</div><div className="panelSub">Created automatically before a save is overwritten.</div></div>
                  <div className="rowGap">
                    <button className="btn ghost" onClick={loadBackups}><RefreshCw size={14} /> Refresh</button>
                    <button className="btn ghost" onClick={() => run(() => api.openBackupsFolder(), undefined, async()=>{})}>Open backups folder</button>
                  </div>
                </div>
                <div className="tableWrap">
                  <table className="table">
                    <thead><tr><th>Game</th><th>When</th><th>Folder</th><th></th></tr></thead>
                    <tbody>
                      {backups.map((b, i) => (
                        <tr key={i}>
                          <td>{b.game_name || b.name || 'Backup'}</td>
                          <td className="muted">{b.time || b.date || b.modified || '—'}</td>
                          <td className="muted mono">{b.path || b.folder || ''}</td>
                          <td className="right">{(b.path || b.folder) && <button className="btn ghost small" onClick={() => api.openPath(b.path || b.folder)}>Open</button>}</td>
                        </tr>
                      ))}
                      {!backups.length && <tr><td colSpan={4} className="muted">No backups yet.</td></tr>}
                    </tbody>
                  </table>
                </div>
              </section>
            </div>
          )}

          {page === 'settings' && settingsDraft && (
            <div className="page pageEnter">
              <section className="panel">
                <div className="panelHead"><div><div className="panelTitle">Folders</div><div className="panelSub">Where SwitchSync reads and writes saves.</div></div></div>
                <div className="form">
                  <Field label="iCloud switchsave folder" hint="The folder that contains MelonX save data.">
                    <div className="rowGap grow">
                      <input className="input" value={settingsDraft.icloud_switchsave || ''} onChange={e => setSettingsDraft({...settingsDraft, icloud_switchsave: e.target.value})} />
                      <button className="btn ghost" onClick={async()=>{ const r = await api.pickFolder('Select iCloud switchsave folder'); if(r?.ok && r.path) setSettingsDraft({...settingsDraft, icloud_switchsave:r.path}) }}>Browse</button>
                    </div>
                  </Field>
                  <Field label="Ryujinx data folder" hint="Usually %AppData%/Ryujinx.">
                    <div className="rowGap grow">
                      <input className="input" value={settingsDraft.ryujinx_data || ''} onChange={e => setSettingsDraft({...settingsDraft, ryujinx_data: e.target.value})} />
                      <button className="btn ghost" onClick={async()=>{ const r = await api.pickFolder('Select Ryujinx data folder'); if(r?.ok && r.path) setSettingsDraft({...settingsDraft, ryujinx_data:r.path}) }}>Browse</button>
                    </div>
                  </Field>
                </div>
              </section>

              <div className="grid2">
                <section className="panel">
                  <div className="panelHead"><div><div className="panelTitle">Background sync</div><div className="panelSub">Control the watcher service and Windows startup.</div></div></div>
                  <div className="form">
                    <ToggleRow
                      label="Background sync"
                      hint={status?.service_running ? 'Watcher is running and will sync when Ryujinx opens/closes.' : 'Watcher is stopped.'}
                      checked={!!status?.service_running}
                      onChange={(v) => run(async () => { const r = v ? await api.startBackground() : await api.stopBackground(); applyServiceStatus(r); return r }, v ? 'Background sync started.' : 'Background sync stopped.', async()=>loadStatus(true))}
                    />
                    <ToggleRow
                      label="Start with Windows"
                      hint={status?.startup_installed ? 'SwitchSync watcher starts when you sign in.' : 'SwitchSync will not start automatically at sign-in.'}
                      checked={!!status?.startup_installed}
                      onChange={(v) => run(async () => { const r = await api.toggleStartup(v); applyServiceStatus(r); return r }, v ? 'Startup enabled.' : 'Startup disabled.', async()=>loadStatus(true))}
                    />
                    <div className="kv" style={{marginTop:4}}>
                      <Row label="Ryujinx" value={status?.ryujinx_running ? 'Running' : 'Not running'} />
                    </div>
                  </div>
                </section>

                <section className="panel">
                  <div className="panelHead"><div><div className="panelTitle">Sync behavior</div><div className="panelSub">Safe defaults are recommended.</div></div></div>
                  <div className="form">
                    <Check label="Show only games present on both sides" checked={!!settingsDraft.show_only_both} onChange={(v:boolean)=>setSettingsDraft({...settingsDraft, show_only_both:v})} />
                    <Check label="Use TitleDB for game names" checked={!!settingsDraft.use_titledb} onChange={(v:boolean)=>setSettingsDraft({...settingsDraft, use_titledb:v})} />
                    <Num label="Backup history (per game)" value={settingsDraft.backup_history} min={1} max={30} onChange={(v:number)=>setSettingsDraft({...settingsDraft, backup_history:v})} />
                    <Num label="Idle check (seconds)" value={settingsDraft.idle_check_seconds} min={5} max={3600} onChange={(v:number)=>setSettingsDraft({...settingsDraft, idle_check_seconds:v})} />
                  </div>
                </section>
              </div>

              <section className="panel">
                <div className="panelHead"><div><div className="panelTitle">Artwork & maintenance</div><div className="panelSub">Optional metadata and cache tools.</div></div></div>
                <div className="form">
                  <Field label="SteamGridDB API key" hint="Optional. Used to fetch game covers/icons.">
                    <input className="input" value={settingsDraft.steamgriddb_api_key || ''} onChange={e => setSettingsDraft({...settingsDraft, steamgriddb_api_key: e.target.value})} />
                  </Field>
                  <div className="panelActions wrap">
                    <button className="btn ghost" onClick={() => run(() => api.rebuildNames(), 'Name cache rebuilt.', async()=>loadStatus(true))}>Rebuild name cache</button>
                    <button className="btn ghost" onClick={() => run(() => api.clearArtwork(), 'Artwork cache cleared.', async()=>{ artNamesKey.current=''; setArt({}); await loadStatus(true) })}>Clear artwork cache</button>
                    <button className="btn ghost" onClick={() => run(() => api.dedupeNow(), 'Duplicate cleanup finished.', async()=>loadStatus(true))}>Clean duplicates</button>
                  </div>
                </div>
              </section>

              <div className="saveBar">
                <div className="muted">Changes are saved to config.json.</div>
                <div className="rowGap">
                  <button className="btn ghost" onClick={() => loadStatus()}>Reset</button>
                  <button className="btn primary" onClick={() => run(() => api.saveSettings(settingsDraft), 'Settings saved.')}>Save settings</button>
                </div>
              </div>
            </div>
          )}

          {page === 'help' && (
            <div className="page pageEnter">
              <section className="panel">
                <div className="panelHead"><div><div className="panelTitle">How SwitchSync works</div><div className="panelSub">Safe sync between MelonX (iCloud) and Ryujinx (PC).</div></div></div>
                <div className="helpGrid">
                  <HelpCard title="1. Pick folders" text="Set your iCloud switchsave folder and Ryujinx data folder in Settings. SwitchSync scans both sides and matches the same game/save profile." />
                  <HelpCard title="2. Sync safely" text="Before overwriting, SwitchSync creates a backup. It copies real save content and avoids creating numbered duplicate files like (2)." />
                  <HelpCard title="3. Automatic mode" text="Start background sync. When Ryujinx opens/closes, SwitchSync checks which side is newer and syncs in the safe direction." />
                  <HelpCard title="4. If something looks wrong" text="Use Backups to recover, check Activity for details, and use manual sync buttons on a selected game only when you are sure which side is newer." />
                </div>
                <div className="callout">
                  <strong>Conflict copies:</strong> if iCloud created files like <code>name (2).sav</code>, SwitchSync now overwrites the canonical file during sync and cleanup can move identical numbered copies to backups. Non-identical conflict copies are not auto-deleted.
                </div>
              </section>
            </div>
          )}
        </div>
      </main>
    </div>
  )
}

function Stat({ label, value, tone }: { label: string; value: number; tone?: 'warn' }) {
  return <div className={`stat ${tone||''}`}><div className="statValue">{value}</div><div className="statLabel">{label}</div></div>
}
function Row({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return <div className="kvRow"><div className="kvLabel">{label}</div><div className={`kvValue ${mono?'mono':''}`} title={value}>{value}</div></div>
}
function Field({ label, hint, children }: any) {
  return <label className="field"><div className="fieldLabel">{label}</div>{children}{hint && <div className="fieldHint">{hint}</div>}</label>
}
function Check({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v:boolean)=>void }) {
  return <label className="check"><input type="checkbox" checked={checked} onChange={e=>onChange(e.target.checked)} /><span>{label}</span></label>
}

function ToggleRow({ label, hint, checked, onChange }: { label: string; hint?: string; checked: boolean; onChange: (v:boolean)=>void }) {
  return (
    <div className="toggleRow">
      <div className="toggleText">
        <div className="fieldLabel">{label}</div>
        {hint && <div className="fieldHint">{hint}</div>}
      </div>
      <button type="button" className={`switch ${checked ? 'on' : ''}`} aria-pressed={checked} onClick={() => onChange(!checked)}>
        <span className="switchThumb" />
      </button>
    </div>
  )
}
function Num({ label, value, min, max, onChange }: any) {
  return <Field label={label}><input className="input num" type="number" min={min} max={max} value={value ?? ''} onChange={e=>onChange(Number(e.target.value))} /></Field>
}
function HelpCard({ title, text }: { title: string; text: string }) {
  return <div className="helpCard"><div className="helpTitle">{title}</div><div className="helpText">{text}</div></div>
}
