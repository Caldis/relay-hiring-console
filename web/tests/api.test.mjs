import { test } from 'node:test'
import assert from 'node:assert/strict'
import { api, login, download } from '../src/api.ts'

test('switching actors replaces authorization on reports and config writes', async t => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    const headers = new Headers(init.headers)
    calls.push([url, init.method || 'GET', headers.get('Authorization')])
    if (url.endsWith('/mock/login')) {
      const { user } = JSON.parse(init.body)
      return Response.json({ user, token: 'demo-' + user })
    }
    return Response.json({ version: 1 })
  })
  await login('editor')
  await api('/analytics/report?station=ST03')
  await login('reviewer')
  await api('/config/versions/2/review', { method: 'POST' })
  assert.deepEqual(calls, [
    ['/api/v1/mock/login', 'POST', null],
    ['/api/v1/analytics/report?station=ST03', 'GET', 'Bearer demo-editor'],
    ['/api/v1/mock/login', 'POST', null],
    ['/api/v1/config/versions/2/review', 'POST', 'Bearer demo-reviewer'],
  ])
})

test('server error messages survive downloads and writes', async t => {
  t.mock.method(globalThis, 'fetch', async () => Response.json({code:'forbidden',message:'请另一位员工复核'}, {status:403}))
  await assert.rejects(api('/config/versions/2/review',{method:'POST'}), /请另一位员工复核/)
  await assert.rejects(download('/exports/csv', 'output.csv'), /请另一位员工复核/)
})

test('a mismatched session is never installed', async t => {
  t.mock.method(globalThis, 'fetch', async () => Response.json({user:'editor', token:'demo-editor'}))
  await assert.rejects(login('reviewer'))
})
