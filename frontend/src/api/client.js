import axios from 'axios'
import { readSSE } from './sse.js'

export const BASE_URL = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/$/, '')
const api = axios.create({ baseURL: BASE_URL, timeout: 20000 })

export const getToken = () => sessionStorage.getItem('log-platform-token') || ''
export function setToken(token) {
  if (token.trim()) sessionStorage.setItem('log-platform-token', token.trim())
  else sessionStorage.removeItem('log-platform-token')
}
const authHeaders = () => getToken() ? { Authorization: `Bearer ${getToken()}` } : {}
api.interceptors.request.use(config => {
  Object.assign(config.headers, authHeaders())
  return config
})
export function errorMessage(error) {
  const detail = error.response?.data?.detail
  return typeof detail === 'string' ? detail : error.message || 'Request failed'
}

export async function getHealth(signal) {
  const response = await api.get('/health', { signal, validateStatus: code => code === 200 || code === 503 })
  return response.data
}

export async function uploadLog(file, onProgress = () => {}, signal) {
  const formData = new FormData()
  formData.append('file', file)
  const response = await api.post('/upload-log', formData, {
    signal, timeout: 60000,
    onUploadProgress: ({ loaded, total }) => {
      if (total) onProgress(Math.min(100, Math.round(loaded / total * 100)))
    },
  })
  return response.data
}

export async function getJob(jobId, signal) {
  return (await api.get(`/jobs/${encodeURIComponent(jobId)}`, { signal })).data
}

export async function getLogs(filters = {}, signal) {
  const params = Object.fromEntries(Object.entries(filters).filter(([, value]) => value !== '' && value != null))
  if (Number(params.min_anomaly_score) === 0) delete params.min_anomaly_score
  return (await api.get('/logs', { params, signal })).data
}

export async function getAnalytics(window = 'all', signal) {
  return (await api.get('/analytics', { params: { window }, signal })).data
}

export async function askAI(query, logIds, onToken, model, signal) {
  const response = await fetch(`${BASE_URL}/ask-ai`, {
    method: 'POST', headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ query, log_ids: logIds, model }), signal,
  })
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new Error(typeof body.detail === 'string' ? body.detail : `AI request failed (HTTP ${response.status})`)
  }
  if (!response.headers.get('content-type')?.includes('text/event-stream') || !response.body) {
    throw new Error('Invalid AI stream response')
  }
  return readSSE(response.body, onToken)
}
