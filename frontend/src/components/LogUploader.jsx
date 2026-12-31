import { useEffect, useRef, useState } from 'react'
import { uploadLog, getJob, errorMessage } from '../api/client'

export default function LogUploader({ onComplete, maxBytes = 10 * 1024 * 1024 }) {
  const [file, setFile] = useState(null)
  const [status, setStatus] = useState('Idle')
  const [progress, setProgress] = useState(0)
  const [jobId, setJobId] = useState(null)
  const [message, setMessage] = useState('')
  const [dragging, setDragging] = useState(false)
  const uploadController = useRef(null)
  const input = useRef(null)
  const busy = status === 'Uploading' || status === 'Processing'

  useEffect(() => () => uploadController.current?.abort(), [])
  useEffect(() => {
    if (status !== 'Processing' || !jobId) return
    const controller = new AbortController()
    let timeout
    const deadline = Date.now() + 12 * 60 * 1000
    async function poll() {
      if (controller.signal.aborted) return
      if (Date.now() >= deadline) {
        setStatus('Paused')
        setMessage('Processing is taking longer than expected. Resume checking the job; do not re-upload yet.')
        return
      }
      try {
        const job = await getJob(jobId, controller.signal)
        if (controller.signal.aborted) return
        if (job.status === 'completed') {
          setStatus('Completed')
          setMessage(`Processed ${job.processed_count || 0} logs.`)
          onComplete?.(job)
          return
        }
        if (job.status === 'failed') {
          setStatus('Failed')
          setMessage(job.error || 'Processing failed.')
          return
        }
        setMessage(`${job.status} · ${job.processed_count || 0} logs stored`)
      } catch (error) {
        if (controller.signal.aborted) return
        setMessage(`Checking job again… ${errorMessage(error)}`)
      }
      timeout = setTimeout(poll, 2000)
    }
    poll()
    return () => { clearTimeout(timeout); controller.abort() }
  }, [jobId, status, onComplete])

  const selectFile = selected => {
    if (busy || !selected) return
    setJobId(null)
    setProgress(0)
    if (!/\.(log|txt)$/i.test(selected.name) || !selected.size || selected.size > maxBytes) {
      setFile(null)
      setStatus('Failed')
      setMessage(`Choose a nonempty .log or .txt file up to ${(maxBytes / 1048576).toFixed(1)} MB.`)
      return
    }
    setFile(selected)
    setStatus('Ready')
    setMessage('')
  }

  async function handleUpload() {
    if (!file || busy) return
    const controller = new AbortController()
    uploadController.current = controller
    setStatus('Uploading')
    setProgress(0)
    setMessage('Uploading file…')
    try {
      const result = await uploadLog(file, setProgress, controller.signal)
      setJobId(result.job_id)
      setStatus('Processing')
      setMessage('Queued for processing…')
    } catch (error) {
      if (controller.signal.aborted) return
      setStatus('Failed')
      setMessage(errorMessage(error))
    }
  }

  return <div className="glass-card">
    <div className={`upload-zone p-6 text-center ${dragging ? 'active' : ''}`}
      onDragOver={e => { e.preventDefault(); if (!busy) setDragging(true) }}
      onDragLeave={() => setDragging(false)}
      onDrop={e => { e.preventDefault(); setDragging(false); selectFile(e.dataTransfer.files[0]) }}>
      <h3 className="text-lg font-bold">Upload logs</h3>
      <p className="text-muted text-sm mb-4">UTF-8 .log or .txt · up to {(maxBytes / 1048576).toFixed(1)} MB</p>
      <input ref={input} type="file" accept=".log,.txt" disabled={busy} className="sr-only"
        aria-label="Choose log file" onChange={e => { selectFile(e.target.files[0]); e.target.value = '' }}/>
      <button onClick={() => input.current?.click()} disabled={busy} className="px-4 py-2 bg-white/5 border border-border rounded-lg disabled:opacity-50">Select file</button>
      {file && <p className="mt-3 break-all font-mono text-sm">{file.name} · {(file.size / 1024).toFixed(1)} KB</p>}
      {file && ['Ready', 'Failed'].includes(status) && <button onClick={handleUpload} className="btn-primary mt-4">Upload</button>}
      {status === 'Uploading' && <progress className="block mx-auto mt-4 w-full max-w-sm" value={progress} max="100"/>}
      {message && <p role={status === 'Failed' ? 'alert' : 'status'} className={`mt-3 text-sm ${status === 'Failed' ? 'text-error' : 'text-muted'}`}>{message}</p>}
      {jobId && <p className="text-xs text-muted break-all mt-2">Job: {jobId}</p>}
      {status === 'Paused' && <button className="btn-primary mt-4" onClick={() => setStatus('Processing')}>Resume checking</button>}
    </div>
  </div>
}
