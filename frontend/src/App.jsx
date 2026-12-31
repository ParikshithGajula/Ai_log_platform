import { useCallback, useEffect, useState, lazy, Suspense } from 'react'
import { errorMessage, getAnalytics, getHealth, getLogs, setToken } from './api/client'
import StatCards from './components/StatCards'
import LogUploader from './components/LogUploader'
import LogTable from './components/LogTable'
import AskAI from './components/AskAI'

const AnomalyChart = lazy(() => import('./components/AnomalyChart'))
const initialFilters = { service: '', level: '', min_anomaly_score: 0, search: '', job_id: '' }

export default function App() {
  const [activeTab, setActiveTab] = useState('dashboard')
  const [analytics, setAnalytics] = useState(null)
  const [logs, setLogs] = useState({ logs: [], total: 0, pages: 0 })
  const [page, setPage] = useState(1)
  const [filters, setFilters] = useState(initialFilters)
  const [window, setWindow] = useState('all')
  const [health, setHealth] = useState(null)
  const [analyticsError, setAnalyticsError] = useState('')
  const [logsError, setLogsError] = useState('')
  const [loading, setLoading] = useState(true)
  const [refresh, setRefresh] = useState(0)
  const [accessToken, setAccessToken] = useState('')
  const [selectedLogs, setSelectedLogs] = useState([])
  const refreshData = useCallback(() => setRefresh(n => n + 1), [])

  useEffect(() => {
    const controller = new AbortController()
    async function update() {
      try {
        const result = await getHealth(controller.signal)
        if (!controller.signal.aborted) setHealth(result)
      } catch {
        if (!controller.signal.aborted) setHealth({ status: 'offline' })
      }
    }
    update()
    const id = setInterval(update, 30000)
    return () => { clearInterval(id); controller.abort() }
  }, [refresh])

  useEffect(() => {
    const controller = new AbortController()
    async function update() {
      try {
        const result = await getAnalytics(window, controller.signal)
        if (!controller.signal.aborted) {
          setAnalytics(result)
          setAnalyticsError('')
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          setAnalytics(null)
          setAnalyticsError(errorMessage(error))
        }
      }
    }
    update()
    const id = setInterval(update, 30000)
    return () => { clearInterval(id); controller.abort() }
  }, [window, refresh])

  useEffect(() => {
    const controller = new AbortController()
    const timer = setTimeout(async () => {
      setLoading(true)
      try {
        const data = await getLogs({ ...filters, page }, controller.signal)
        if (!controller.signal.aborted) {
          setLogs(data)
          setLogsError('')
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          setLogs({ logs: [], total: 0, pages: 0 })
          setLogsError(errorMessage(error))
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false)
      }
    }, 250)
    return () => { clearTimeout(timer); controller.abort() }
  }, [filters, page, refresh])

  const handleUploadComplete = useCallback(job => {
    setPage(1)
    setFilters({ ...initialFilters, job_id: job.job_id })
    refreshData()
  }, [refreshData])

  const analyzeLog = log => { setSelectedLogs([log._id]); setActiveTab('askai') }
  const saveToken = event => {
    event.preventDefault()
    setToken(accessToken)
    setAccessToken('')
    refreshData()
  }

  const status = health?.status || 'checking'
  const tabs = [{ id: 'dashboard', label: 'Overview' }, { id: 'logs', label: 'Monitor' }, { id: 'askai', label: 'AI Analysis' }]
  return (
    <div className="min-h-screen bg-bg text-text">
      <nav className="navbar">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 py-4 flex flex-wrap gap-4 items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 bg-accent text-bg rounded-xl flex items-center justify-center text-xl">⚡</div>
            <div><h1 className="text-xl font-bold">AI Log Platform</h1><p className="text-xs text-muted">Intelligent observability</p></div>
          </div>
          <div className="flex items-center flex-wrap gap-2">
            {tabs.map(tab => <button key={tab.id} onClick={() => setActiveTab(tab.id)}
              aria-current={activeTab === tab.id ? 'page' : undefined}
              className={`tab-button ${activeTab === tab.id ? 'active' : ''}`}>{tab.label}</button>)}
          </div>
          <div role="status" className="flex items-center gap-2 text-xs text-muted">
            <span className={`w-2 h-2 rounded-full ${status === 'ok' ? 'bg-success' : status === 'checking' ? 'bg-warn' : 'bg-error'}`} />
            {status === 'ok' ? 'Live' : status === 'degraded' ? 'Degraded' : status === 'checking' ? 'Connecting…' : 'Offline'}
          </div>
        </div>
      </nav>
      <main className="max-w-7xl mx-auto px-4 sm:px-6 py-8 space-y-6">
        {health?.auth_required && <form onSubmit={saveToken} className="glass-card flex flex-wrap gap-3 items-center">
          <label htmlFor="access-token" className="text-sm">Access token</label>
          <input id="access-token" type="password" autoComplete="off" value={accessToken}
            onChange={event => setAccessToken(event.target.value)} placeholder="Enter dashboard token"
            className="flex-1 min-w-32 rounded-lg bg-white/5 border border-white/10 px-3 py-2"/>
          <button className="btn-primary" type="submit">Connect</button>
          <button type="button" onClick={() => { setToken(''); refreshData() }} className="text-muted text-sm">Clear token</button>
        </form>}
        {health && status !== 'ok' && <div role="alert" className="p-4 border border-warn/30 bg-warn/5 rounded-lg text-sm">
          {status === 'degraded' ? `MongoDB: ${health.mongodb ? 'online' : 'unavailable'} · Redis: ${health.redis ? 'online' : 'unavailable'}` : 'Cannot connect to the API.'}
          <button className="ml-3 underline" onClick={refreshData}>Retry</button>
        </div>}
        {activeTab === 'dashboard' && <section className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-xl font-bold">Overview</h2>
            <label className="text-sm text-muted">Time range <select className="ml-2 bg-bg border border-border rounded-lg p-2" value={window} onChange={e => setWindow(e.target.value)}>
              <option value="all">All logs</option><option value="24h">Last 24 hours</option><option value="7d">Last 7 days</option>
            </select></label>
          </div>
          {analyticsError ? <p role="alert" className="glass-card text-error">{analyticsError} <button className="underline" onClick={refreshData}>Retry</button></p>
            : analytics ? <>
              <StatCards analytics={analytics}/>
              <div className="glass-card"><h2 className="text-lg font-bold mb-4">Latest 24 active hours (UTC)</h2>
                <Suspense fallback={<p>Loading chart…</p>}><AnomalyChart data={analytics.hourly_breakdown}/></Suspense>
              </div>
              <div className="glass-card"><h2 className="text-lg font-bold mb-4">Top services</h2>
                {analytics.top_services?.length ? analytics.top_services.map(item => <div className="flex justify-between py-2 border-b border-border" key={item.service}><span>{item.service}</span><span className="font-mono">{item.count}</span></div>) : <p className="text-muted">No logs in this time range.</p>}
              </div>
            </> : <p role="status">Loading analytics…</p>}
        </section>}
        {/* Keep an active upload mounted when navigating between tabs. */}
        <section hidden={activeTab !== 'logs'} className="space-y-6">
          <LogUploader onComplete={handleUploadComplete} maxBytes={health?.max_upload_bytes}/>
          {filters.job_id && <p className="text-sm text-muted">Showing uploaded job <button className="ml-2 underline" onClick={() => { setFilters(initialFilters); setPage(1) }}>Show all logs</button></p>}
          {logsError && <p role="alert" className="text-error">{logsError} <button className="underline" onClick={refreshData}>Retry</button></p>}
          <LogTable logs={logs.logs} total={logs.total} page={page} pages={logs.pages} filters={filters}
            loading={loading} onAnalyze={analyzeLog} onFilterChange={next => { setPage(1); setFilters(next) }} onPageChange={setPage}/>
        </section>
        {activeTab === 'askai' && <AskAI logIds={selectedLogs} onClearSelection={() => setSelectedLogs([])} health={health}/>}
      </main>
    </div>
  )
}
