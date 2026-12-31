import { useEffect, useRef, useState } from 'react'
import { askAI } from '../api/client'

export default function AskAI({ logIds, onClearSelection, health }) {
  const [query, setQuery] = useState('')
  const [model, setModel] = useState(health?.default_model || 'gpt-4o')
  const [response, setResponse] = useState(null)
  const [progress, setProgress] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const controllerRef = useRef(null)
  const models = health?.models || ['gpt-4o']
  const selectedModel = models.includes(model) ? model : models[0]
  useEffect(() => () => controllerRef.current?.abort(), [])

  async function handleAsk(event) {
    event.preventDefault()
    if (!query.trim() || busy) return
    const controller = new AbortController()
    controllerRef.current = controller
    const timeout = setTimeout(() => controller.abort('timeout'), 60000)
    setBusy(true); setResponse(null); setError(''); setProgress('Retrieving log evidence…')
    try {
      const result = await askAI(query, logIds, token => setProgress(token), selectedModel, controller.signal)
      if (!controller.signal.aborted) setResponse(result)
    } catch (err) {
      setError(controller.signal.aborted ? (controller.signal.reason === 'timeout' ? 'Request timed out.' : 'Analysis cancelled.') : err.message)
    } finally {
      clearTimeout(timeout)
      setBusy(false); setProgress('')
    }
  }

  return <section className="max-w-4xl mx-auto space-y-6">
    <form onSubmit={handleAsk} className="glass-card space-y-4">
      <div className="flex flex-wrap gap-3 justify-between items-center">
        <h2 className="text-xl font-bold">Root-cause analysis</h2>
        <label className="text-sm text-muted">Model <select value={selectedModel} onChange={e => setModel(e.target.value)} disabled={busy} className="bg-bg border border-border p-2 rounded-lg">
          {models.map(item => <option key={item}>{item}</option>)}
        </select></label>
      </div>
      {health?.ai_configured === false && <p className="text-sm text-warn">No AI key configured. Analysis returns a local log summary instead.</p>}
      {logIds.length > 0 && <p className="text-sm text-muted">Scope: {logIds.length} selected log(s). <button type="button" className="underline" disabled={busy} onClick={onClearSelection}>Clear selection</button></p>}
      <label className="block text-sm" htmlFor="query">Question</label>
      <textarea id="query" value={query} onChange={e => setQuery(e.target.value)} maxLength={2000} disabled={busy} placeholder="Why is payment-svc failing?" rows={4}
        className="w-full p-4 bg-black/40 border border-border rounded-xl resize-y"/>
      <div className="flex gap-3 flex-wrap">
        <button type="submit" disabled={!query.trim() || busy} className="btn-primary disabled:opacity-50">Analyze logs</button>
        {busy && <button type="button" onClick={() => controllerRef.current?.abort()} className="underline">Cancel</button>}
      </div>
    </form>
    {progress && <p role="status" className="glass-card">{progress}</p>}
    {error && <p role="alert" className="glass-card text-error">{error}</p>}
    {response && <div className="glass-card space-y-5">
      <div className="flex justify-between flex-wrap gap-2"><h3 className="text-lg font-bold">{response.mode === 'ai' ? 'AI analysis' : 'Local log summary'}</h3><span className="text-sm text-muted">{response.context_count} logs · {response.context_scope}</span></div>
      <p className="text-sm text-warn">{response.note}</p>
      {[['Root cause hypothesis', response.cause], ['Impact',response.impact], ['Recommendation',response.recommendation], ['Suggested resolution',response.solution], ['Confidence / severity',`${response.confidence} / ${response.severity}`], ['Affected services', response.affected_services?.join(', ') || 'Unconfirmed']].map(([label,value]) =>
        <div key={label}><p className="text-xs text-muted uppercase mb-1">{label}</p><p className="whitespace-pre-wrap break-words">{value}</p></div>)}
      <div><h4 className="text-sm text-muted">Evidence log IDs</h4><ul className="font-mono text-xs break-all">{response.evidence_ids?.map(id => <li key={id}>{id}</li>)}</ul>{!response.evidence_ids?.length && <p className="text-sm">No supporting IDs.</p>}</div>
    </div>}
  </section>
}
