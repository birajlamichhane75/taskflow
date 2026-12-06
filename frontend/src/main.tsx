import React, { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Activity, ArrowDownToLine, ArrowDownRight, ArrowUpRight, Box, Check, ChevronRight, CircleAlert,
  Clock3, FlaskConical, Layers3, LayoutDashboard, List, Plus, Radio, Server, X, Zap,
} from 'lucide-react'
import './style.css'

const statuses = ['pending', 'processing', 'completed', 'failed'] as const
type Status = typeof statuses[number]
type Kind = 'simulate' | 'image' | 'report'
type Job = { id: string; kind: Kind; status: Status; created_at: string; due_at: string; worker: string | null; attempts: number; max_attempts: number; recoveries: number; error: string | null; result?: Record<string, unknown> }
type Worker = { id: string; job_id: string; seen: string }
type Metrics = { counts: Partial<Record<Status, number>>; series: { at: number; completed: number }[]; recoveries: number; completed_last_minute: number }
type Measurement = { workers: number; jobs: number; elapsed_seconds: number; jobs_per_second: number; recovered: number; seconds_after_kill?: number }
type Trial = { id: string; status: 'pending' | 'running' | 'completed' | 'failed'; mode: 'compare' | 'recovery'; result?: { one?: Measurement; four?: Measurement; recovery?: Measurement; error?: string } }
const labels: Record<Kind, string> = { simulate: 'Simulated workload', image: 'Image processing', report: 'Report generation' }
const statusIcons = { pending: Clock3, processing: Zap, completed: Check, failed: CircleAlert }
const initialMetrics: Metrics = { counts: {}, series: [], recoveries: 0, completed_last_minute: 0 }

const browserMode = import.meta.env.MODE === 'browser'

async function api<T>(path: string, options?: RequestInit): Promise<T> {
  if (browserMode) {
    const { browserRequest } = await import('./browserQueue')
    return browserRequest(path, options) as T
  }
  const response = await fetch('/api' + path, options)
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(typeof body?.detail === 'string' ? body.detail : `Request failed (${response.status})`)
  }
  return response.json()
}

function Badge({ status }: { status: Status }) {
  return <span className={`badge ${status}`}><i />{status}</span>
}
const short = (id: string) => id.slice(0, 8)
const clock = (value: string | number) => new Date(value).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })

function App() {
  const [metrics, setMetrics] = useState<Metrics>(initialMetrics)
  const [jobs, setJobs] = useState<Job[]>([])
  const [workers, setWorkers] = useState<Worker[]>([])
  const [filter, setFilter] = useState<Status | 'all'>('all')
  const [page, setPage] = useState(0)
  const [connection, setConnection] = useState<'connecting' | 'online' | 'offline'>('connecting')
  const [demoEnabled, setDemoEnabled] = useState(false)
  const [form, setForm] = useState(false)
  const [trial, setTrial] = useState<Trial | null>(null)
  const [detail, setDetail] = useState<Job | null>(null)
  const [notice, setNotice] = useState('')
  const [starting, setStarting] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const [view, setView] = useState('overview')

  useEffect(() => {
    let active = true
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      try {
        const [m, j, w, health] = await Promise.all([
          api<Metrics>('/metrics'), api<Job[]>(`/jobs?limit=8&offset=${page * 8}${filter === 'all' ? '' : '&status=' + filter}`),
          api<Worker[]>('/workers'), api<{ demo_enabled: boolean }>('/health'),
        ])
        if (active) {
          setMetrics(m); setJobs(j); setWorkers(w); setDemoEnabled(health.demo_enabled); setConnection('online')
        }
      } catch {
        if (active) setConnection('offline')
      } finally {
        if (active) timer = setTimeout(poll, 2000)
      }
    }
    void poll()
    return () => { active = false; clearTimeout(timer) }
  }, [filter, page, refresh])

  const trialId = trial?.id
  const running = trial?.status === 'pending' || trial?.status === 'running'
  useEffect(() => {
    if (!trialId || !running) return
    let active = true
    const update = async () => {
      try {
        const next = await api<Trial>('/demo/runs/' + trialId)
        if (active) setTrial(next)
      } catch (error) {
        if (active) setNotice((error as Error).message)
      }
    }
    const timer = setInterval(update, 750)
    return () => { active = false; clearInterval(timer) }
  }, [trialId, running])

  async function startDemo(mode: Trial['mode']) {
    setStarting(true); setNotice('')
    try {
      setTrial(await api<Trial>('/demo/' + mode, { method: 'POST' }))
    } catch (error) {
      setNotice((error as Error).message)
    } finally { setStarting(false) }
  }

  async function showJob(id: string) {
    try { setDetail(await api<Job>('/jobs/' + id)) }
    catch (error) { setNotice((error as Error).message) }
  }

  const max = Math.max(1, ...metrics.series.map(point => point.completed))
  const total = statuses.reduce((sum, status) => sum + (metrics.counts[status] ?? 0), 0)
  const filteredTotal = filter === 'all' ? total : metrics.counts[filter] ?? 0
  const links = [
    { id: 'overview', label: 'Overview', icon: LayoutDashboard },
    { id: 'jobs', label: 'Job queue', icon: Layers3 },
    { id: 'workers', label: 'Workers', icon: Server },
    { id: 'lab', label: 'Demo lab', icon: FlaskConical },
  ]

  return <div className="shell">
    <aside className="sidebar">
      <a className="brand" href="#overview" onClick={() => setView('overview')}><span className="brand-icon"><Layers3 size={23} /></span>TaskFlow</a>
      <nav aria-label="Dashboard sections">
        <div className="nav-title">WORKSPACE</div>
        {links.filter(link => !browserMode || link.id !== 'lab').map(({ id, label, icon: Icon }) => <a key={id} href={'#' + id} className={view === id ? 'selected' : ''} onClick={() => setView(id)}><Icon size={17} />{label}</a>)}
      </nav>
      <div className="side-bottom">
        <a href={browserMode ? 'https://github.com/birajlamichhane75/taskflow#rest-api' : '/api/docs'} target="_blank" rel="noreferrer"><Box size={17} />API reference <ArrowUpRight size={14} className="ml-auto" /></a>
        <div className="side-rule" />
        <span className="build">TASKFLOW <span>v1.0</span></span>
      </div>
    </aside>
    <main id="overview">
      <header className="topbar">
        <div className="crumb"><span>Workspace</span><ChevronRight size={14} /><strong>{links.find(link => link.id === view)?.label}</strong></div>
        <div className={`connection ${connection}`}><i />{connection === 'online' ? (browserMode ? 'Browser session' : 'Live connection') : connection === 'connecting' ? 'Connecting' : 'Disconnected'}</div>
      </header>
      <div className="content">
        <section className="intro">
          <div><div className="eyebrow"><Activity size={15} /> OPERATIONS DASHBOARD</div><h1>Processing overview</h1><p>Monitor jobs, inspect workers, and test how the engine recovers.</p></div>
          <button className="primary" onClick={() => setForm(true)}><Plus size={18} /> Submit jobs</button>
        </section>

        {browserMode && <div className="notice">Browser demo. Jobs run in this tab and reset on reload. <a className="text-link" href="https://github.com/birajlamichhane75/taskflow#verified-local-results" target="_blank" rel="noreferrer">Distributed engine benchmarks <ArrowUpRight size={14} className="inline" /></a></div>}
        {notice && <div className="notice" role="status">{notice}<button aria-label="Dismiss notification" onClick={() => setNotice('')}><X size={17} /></button></div>}

        <section className="stat-grid" aria-label="Job status counts">
          {statuses.map(status => {
            const Icon = statusIcons[status]
            return <a href="#jobs" className="stat card" key={status} onClick={() => { setView('jobs'); setFilter(status); setPage(0) }}>
              <span className={`stat-icon ${status}`}><Icon size={19} /></span><ArrowDownRight className="stat-arrow" size={16} />
              <span className="stat-number">{connection === 'connecting' ? '—' : (metrics.counts[status] ?? 0).toLocaleString()}</span><span className="stat-label">{status}</span>
            </a>
          })}
        </section>

        <div className="monitor-grid">
          <section className="card throughput">
            <div className="card-head"><div><h2>Job throughput</h2><p>Completed jobs per 5 seconds</p></div><span className="chip">Last minute</span></div>
            <div className="chart-summary"><strong>{metrics.completed_last_minute}</strong><span>completions in the last 60s</span></div>
            <div className="chart" aria-label="Completed jobs in five-second intervals">
              {metrics.series.map(point => <div className="bar-slot" key={point.at} title={`${clock(point.at * 1000)} · ${point.completed} completed`}><div className="bar" style={{ height: `${Math.max(3, point.completed / max * 96)}%` }} /></div>)}
            </div>
            <div className="chart-times"><span>~60s ago</span><span>30s ago</span><span>Now</span></div>
          </section>

          <section className="card workers" id="workers">
            <div className="card-head"><div><h2>{browserMode ? 'Browser slots' : 'Worker pool'}</h2><p>{browserMode ? 'Concurrent slots and assignments' : 'Active workers and assignments'}</p></div><span className="chip worker-count"><i />{workers.length} online</span></div>
            <div className="worker-list">
              {workers.length === 0 && <div className="empty"><Server size={25} /><span>No active workers</span></div>}
              {workers.map(worker => <div className="worker-row" key={worker.id}>
                <span className="node"><Server size={17} /></span><div><strong title={worker.id}>{worker.id}</strong>{worker.job_id ? <button className="text-link" onClick={() => showJob(worker.job_id)}>Job {short(worker.job_id)}</button> : <small>Waiting for jobs</small>}</div>
                <span className={worker.job_id ? 'busy' : 'idle'}>{worker.job_id ? 'Busy' : 'Idle'}</span>
              </div>)}
            </div>
            {!browserMode && <div className="worker-footer"><Radio size={15} />{metrics.recoveries} recovered attempts in the last 24h</div>}
          </section>
        </div>

        <section className="card queue" id="jobs">
          <div className="card-head"><div><h2>Job queue</h2><p>Recent submissions and execution history</p></div><List size={20} className="muted" /></div>
          <div className="tabs" aria-label="Filter jobs">
            {(['all', ...statuses] as const).map(status => <button key={status} className={status === filter ? 'active' : ''} aria-pressed={status === filter} onClick={() => { setFilter(status); setPage(0) }}>{status === 'all' ? 'All jobs' : status}</button>)}
          </div>
          <div className="table-wrap"><table>
            <thead><tr><th>Job ID</th><th>Workload</th><th>Status</th><th>Attempts</th><th>Submitted</th><th><span className="sr-only">Details</span></th></tr></thead>
            <tbody>{jobs.map(job => <tr key={job.id}>
              <td><button className="text-link mono" onClick={() => showJob(job.id)}>{short(job.id)}</button></td><td>{labels[job.kind]}</td>
              <td><Badge status={job.status} /></td><td>{job.attempts} / {job.max_attempts}</td><td>{clock(job.created_at)}</td>
              <td><button className="icon-button" aria-label={`View job ${short(job.id)}`} onClick={() => showJob(job.id)}><ChevronRight size={17} /></button></td>
            </tr>)}
            {jobs.length === 0 && <tr><td colSpan={6}><div className="empty"><Layers3 size={23} /><span>{filter === 'all' ? 'No jobs submitted yet' : `No ${filter} jobs`}</span></div></td></tr>}
            </tbody>
          </table></div>
          {filteredTotal > 8 && <div className="pagination"><button disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button><span>Page {page + 1}</span><button disabled={(page + 1) * 8 >= filteredTotal} onClick={() => setPage(page + 1)}>Next</button></div>}
        </section>

        {!browserMode && <section className="card lab" id="lab">
          <div className="card-head"><div><div className="eyebrow"><FlaskConical size={15} /> ISOLATED EXPERIMENTS</div><h2>Demo lab</h2><p>Measure throughput or watch a job recover after its worker exits.</p></div></div>
          <div className="lab-actions">
            <div><Zap size={20} /><h3>Compare capacity</h3><p>Run the same 24 jobs on one worker and four workers.</p><button disabled={!demoEnabled || running || starting} onClick={() => startDemo('compare')}>Run comparison <ArrowUpRight size={15} /></button></div>
            <div><CircleAlert size={20} /><h3>Simulate worker failure</h3><p>Kill a demo worker mid-job and measure the time to recovery.</p><button disabled={!demoEnabled || running || starting} onClick={() => startDemo('recovery')}>Run recovery <ArrowUpRight size={15} /></button></div>
          </div>
          {!demoEnabled && connection === 'online' && <p className="muted">Demo runs are disabled on this instance.</p>}
          {trial && <div className="lab-results" role="status">
            {running && <><span className="pulse" />{trial.mode === 'compare' ? 'Measuring one- and four-worker throughput…' : 'Waiting for the abandoned job to recover…'}</>}
            {trial.result?.error && <span>{trial.result.error}</span>}
            {trial.result?.one && trial.result.four && <div className="result-grid">
              {[trial.result.one, trial.result.four].map(result => <div key={result.workers}><span>{result.workers} {result.workers === 1 ? 'worker' : 'workers'}</span><strong>{result.jobs_per_second} jobs/s</strong><small>{result.jobs} jobs in {result.elapsed_seconds}s</small></div>)}
              <div><span>Measured speedup</span><strong>{(trial.result.four.jobs_per_second / trial.result.one.jobs_per_second).toFixed(2)}×</strong></div>
            </div>}
            {trial.result?.recovery && <div className="result-grid"><div><span>Recovered</span><strong>{trial.result.recovery.recovered} / {trial.result.recovery.jobs}</strong></div><div><span>Time after worker exit</span><strong>{trial.result.recovery.seconds_after_kill}s</strong></div></div>}
          </div>}
        </section>}
        <footer>TaskFlow <span>Distributed task processing engine</span></footer>
      </div>
    </main>
    {form && <SubmitDialog onClose={() => setForm(false)} onSuccess={message => { setNotice(message); setFilter('all'); setPage(0); setRefresh(value => value + 1); setForm(false) }} />}
    {detail && <Modal title="Job details" onClose={() => setDetail(null)}>
      <div className="detail"><Badge status={detail.status} /><code>{detail.id}</code>
        <dl><dt>Workload</dt><dd>{labels[detail.kind]}</dd><dt>Scheduled / due</dt><dd>{new Date(detail.due_at).toLocaleString()}</dd><dt>Attempts</dt><dd>{detail.attempts} / {detail.max_attempts}</dd><dt>Recoveries</dt><dd>{detail.recoveries}</dd>{detail.worker && <><dt>Worker</dt><dd>{detail.worker}</dd></>}</dl>
        {detail.error && <p role="status">{detail.error}</p>}
        {typeof detail.result?.png_base64 === 'string' && <img alt="Generated grayscale thumbnail" src={`data:image/png;base64,${detail.result.png_base64}`} />}
        {typeof detail.result?.csv === 'string' && <a className="secondary" download={`report-${short(detail.id)}.csv`} href={`data:text/csv;charset=utf-8,${encodeURIComponent(detail.result.csv)}`}><ArrowDownToLine size={17} /> Download CSV</a>}
        {typeof detail.result?.duration_ms === 'number' && <p>Simulated work completed in {detail.result.duration_ms} ms.</p>}
        {!['completed', 'failed'].includes(detail.status) && <button className="secondary" onClick={() => showJob(detail.id)}>Refresh details</button>}
      </div>
    </Modal>}
  </div>
}

function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  const ref = React.useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  return <dialog ref={ref} aria-label={title} onCancel={onClose} onClick={event => { if (event.target === event.currentTarget) onClose() }}>
    <div className="modal-content"><div className="modal-head"><h2>{title}</h2><button className="icon-button" onClick={onClose} aria-label="Close dialog"><X size={20} /></button></div>{children}</div>
  </dialog>
}

function SubmitDialog({ onClose, onSuccess }: { onClose: () => void; onSuccess: (message: string) => void }) {
  const [kind, setKind] = useState<Kind>('simulate')
  const [quantity, setQuantity] = useState(1)
  const [value, setValue] = useState(350)
  const [schedule, setSchedule] = useState('')
  const [failure, setFailure] = useState(0)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const lastRequest = React.useRef<{ body: string; key: string } | null>(null)
  const settings = { simulate: { label: 'Duration (ms)', key: 'duration_ms', min: 50, max: 4000 }, image: { label: 'Thumbnail width (px)', key: 'size', min: 32, max: 256 }, report: { label: 'Report rows', key: 'rows', min: 1, max: 500 } }[kind]

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    setSending(true); setError('')
    try {
      const job = { kind, payload: { [settings.key]: value, ...(kind === 'simulate' ? { fail_until: failure } : {}) }, ...(schedule ? { run_at: new Date(schedule).toISOString() } : {}) }
      const body = JSON.stringify(quantity === 1 ? job : { jobs: Array.from({ length: quantity }, () => job) })
      if (lastRequest.current?.body !== body) {
        const key = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
        lastRequest.current = { body, key }
      }
      const result = await api<{ ids: string[] }>(quantity === 1 ? '/jobs' : '/jobs/batch', {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': lastRequest.current.key }, body,
      })
      onSuccess(`${result.ids.length} ${result.ids.length === 1 ? 'job' : 'jobs'} accepted.`)
    } catch (error) { setError((error as Error).message) }
    finally { setSending(false) }
  }

  return <Modal title="Submit jobs" onClose={onClose}><form onSubmit={submit}>
    <label>Workload<select value={kind} onChange={event => {
      const next = event.target.value as Kind
      setKind(next); setValue({ simulate: 350, image: 128, report: 50 }[next])
    }}>{Object.entries(labels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
    <div className="form-grid"><label>Number of jobs<input type="number" min="1" max="25" required value={quantity} onChange={event => setQuantity(Number(event.target.value))} /></label>
      <label>{settings.label}<input type="number" min={settings.min} max={settings.max} required value={value} onChange={event => setValue(Number(event.target.value))} /></label></div>
    {kind === 'simulate' && <label>Fail first N attempts<input type="number" min="0" max="3" required value={failure} onChange={event => setFailure(Number(event.target.value))} /></label>}
    <label>Schedule for later <span className="muted">(optional)</span><input type="datetime-local" value={schedule} onChange={event => setSchedule(event.target.value)} /></label>
    {error && <p className="form-error" role="alert">{error}</p>}
    <div className="modal-actions"><button type="button" className="secondary" onClick={onClose}>Cancel</button><button className="primary" disabled={sending}><Plus size={17} />{sending ? 'Submitting…' : 'Submit'}</button></div>
  </form></Modal>
}

createRoot(document.getElementById('root')!).render(<App />)
