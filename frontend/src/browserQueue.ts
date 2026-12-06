type Status = 'pending' | 'processing' | 'completed' | 'failed'
type Spec = {
  kind: 'simulate' | 'image' | 'report'
  payload: { duration_ms?: number; fail_until?: number; size?: number; rows?: number }
  run_at?: string
}
type BrowserJob = {
  id: string
  kind: Spec['kind']
  status: Status
  created_at: string
  due_at: string
  finished_at: string | null
  worker: string | null
  attempts: number
  max_attempts: number
  recoveries: number
  error: string | null
  result: Record<string, unknown> | null
  payload: Spec['payload']
}

const jobs: BrowserJob[] = []
const slots = Array.from({ length: 4 }, (_, index) => ({ id: `browser-slot-${index + 1}`, job_id: '' }))
const iso = (time = Date.now()) => new Date(time).toISOString()

async function workload(job: BrowserJob) {
  const payload = job.payload
  if (job.kind === 'simulate') {
    const duration = payload.duration_ms ?? 350
    await new Promise(resolve => setTimeout(resolve, duration))
    if (job.attempts <= (payload.fail_until ?? 0)) throw new Error('Simulated handler failure')
    return { duration_ms: duration }
  }
  if (job.kind === 'report') {
    const rows = payload.rows ?? 50
    const data = Array.from({ length: rows }, (_, index) => `${index + 1},${(index + 1) * 3}`)
    return { rows, csv: ['row,units', ...data].join('\r\n') + '\r\n' }
  }
  const size = payload.size ?? 128
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = size
  const context = canvas.getContext('2d')
  if (!context) throw new Error('Canvas is unavailable')
  const gradient = context.createLinearGradient(0, 0, 0, size)
  gradient.addColorStop(0, '#000')
  gradient.addColorStop(1, '#fff')
  context.fillStyle = gradient
  context.fillRect(0, 0, size, size)
  return { width: size, height: size, png_base64: canvas.toDataURL('image/png').split(',')[1] }
}

function schedule() {
  for (const slot of slots) {
    if (slot.job_id) continue
    const job = jobs.find(item => item.status === 'pending' && Date.parse(item.due_at) <= Date.now())
    if (!job) return
    slot.job_id = job.id
    job.status = 'processing'
    job.worker = slot.id
    job.attempts++
    void workload(job).then(result => {
      job.result = result
      job.error = null
      job.status = 'completed'
      job.finished_at = iso()
    }).catch((error: Error) => {
      job.error = error.message
      if (job.attempts < job.max_attempts) {
        job.status = 'pending'
        job.worker = null
        job.due_at = iso(Date.now() + 1000 * 2 ** (job.attempts - 1))
      } else {
        job.status = 'failed'
        job.finished_at = iso()
      }
    }).finally(() => { slot.job_id = '' })
  }
}

window.setInterval(schedule, 100)

export function browserRequest(path: string, options?: RequestInit): unknown {
  const url = new URL(path, window.location.origin)
  if (url.pathname === '/health') return { demo_enabled: false, status: 'ok' }
  if (url.pathname === '/workers') return slots.map(slot => ({ ...slot, seen: String(Date.now() / 1000) }))
  if (url.pathname === '/metrics') {
    const counts: Partial<Record<Status, number>> = {}
    const bucket = Math.floor(Date.now() / 5000) * 5
    const series = Array.from({ length: 12 }, (_, index) => ({ at: bucket - (11 - index) * 5, completed: 0 }))
    let completedLastMinute = 0
    for (const job of jobs) {
      counts[job.status] = (counts[job.status] ?? 0) + 1
      if (job.status !== 'completed' || !job.finished_at) continue
      const finished = Date.parse(job.finished_at) / 1000
      const point = series.find(point => finished >= point.at && finished < point.at + 5)
      if (point) point.completed++
      if (finished > Date.now() / 1000 - 60) completedLastMinute++
    }
    return { counts, series, recoveries: 0, completed_last_minute: completedLastMinute }
  }
  if (options?.method === 'POST' && (url.pathname === '/jobs' || url.pathname === '/jobs/batch')) {
    const body = JSON.parse(String(options.body))
    const specs: Spec[] = url.pathname === '/jobs/batch' ? body.jobs : [body]
    if (jobs.length + specs.length > 200) throw new Error('This browser session can hold up to 200 jobs. Reload to clear it.')
    if (specs.some(spec => spec.run_at && Date.parse(spec.run_at) > Date.now() + 86_400_000)) {
      throw new Error('Jobs may be scheduled up to 24 hours in advance')
    }
    const next = specs.map((spec): BrowserJob => ({
      id: crypto.randomUUID(), kind: spec.kind, status: 'pending', worker: null, result: null,
      payload: spec.payload, created_at: iso(), due_at: spec.run_at ?? iso(), finished_at: null,
      attempts: 0, max_attempts: 3, recoveries: 0, error: null,
    }))
    jobs.push(...next)
    schedule()
    return { ids: next.map(job => job.id) }
  }
  if (url.pathname === '/jobs') {
    const offset = Number(url.searchParams.get('offset') ?? 0)
    const limit = Number(url.searchParams.get('limit') ?? 8)
    const status = url.searchParams.get('status')
    return jobs.filter(job => !status || job.status === status).reverse().slice(offset, offset + limit)
  }
  if (url.pathname.startsWith('/jobs/')) {
    const job = jobs.find(item => item.id === url.pathname.split('/').pop())
    if (job) return { ...job }
    throw new Error('Job not found')
  }
  throw new Error('This operation requires a TaskFlow backend')
}
