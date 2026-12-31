// Parse complete SSE frames across arbitrary network/UTF-8 chunk boundaries.
export async function readSSE(body, onToken = () => {}) {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    while (true) {
      const { done, value } = await reader.read()
      buffer += done ? decoder.decode() : decoder.decode(value, { stream: true })
      let match
      while ((match = /\r?\n\r?\n/.exec(buffer))) {
        const frame = buffer.slice(0, match.index)
        buffer = buffer.slice(match.index + match[0].length)
        const data = frame.split(/\r?\n/).filter(line => line.startsWith('data:'))
          .map(line => line.slice(5).replace(/^ /, '')).join('\n')
        if (!data) continue
        const payload = JSON.parse(data)
        if (payload.done) {
          if (!payload.result || payload.result.error) throw new Error(payload.result?.error || 'Missing analysis result')
          return payload.result
        }
        if (payload.token) onToken(payload.token)
      }
      if (done) throw new Error('AI stream ended before the final result')
    }
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}
