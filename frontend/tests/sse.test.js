import test from 'node:test'
import assert from 'node:assert/strict'
import { readSSE } from '../src/api/sse.js'

function streamOf(text, width = 1) {
  const bytes = new TextEncoder().encode(text)
  return new ReadableStream({
    start(controller) {
      for (let i = 0; i < bytes.length; i += width) controller.enqueue(bytes.slice(i, i + width))
      controller.close()
    },
  })
}

test('reads split UTF-8 and CRLF event frames', async () => {
  const tokens = []
  const body = streamOf('data: {"token":"Analyzing 🧠"}\r\n\r\ndata: {"done":true,"result":{"mode":"local"}}\n\n')
  assert.deepEqual(await readSSE(body, token => tokens.push(token)), { mode: 'local' })
  assert.deepEqual(tokens, ['Analyzing 🧠'])
})

test('truncated SSE cannot report success', async () => {
  await assert.rejects(readSSE(streamOf('data: {"token":"begin"}\n\n')), /before the final result/)
})

test('backend error is surfaced', async () => {
  await assert.rejects(readSSE(streamOf('data: {"done":true,"result":{"error":"Unavailable"}}\n\n')), /Unavailable/)
})

test('malformed payload fails explicitly', async () => {
  await assert.rejects(readSSE(streamOf('data: garbage\n\n')), SyntaxError)
})
