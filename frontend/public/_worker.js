const PREFIX = '/copycat-snapshots/'
const SNAPSHOTS = new Set([
  'dashboard-feed.json',
  'dashboard-tick.json',
  'performance-index.json',
  'api/status.json',
  'api/leaderboard-preview.json',
  'api/token-screener-preview.json',
  'api/coverage-preview.json',
  'api/platform-health.json',
  'token-icons.json',
  'api/ranking-audit.json',
  'api/audit.json',
  'api/free-mode-status.json',
  'api/scanner-status.json',
])

function unavailable(message, status) {
  return Response.json({ error: message }, {
    status,
    headers: { 'Cache-Control': 'no-store' },
  })
}

export default {
  async fetch(request, env) {
    const { pathname } = new URL(request.url)
    if (!pathname.startsWith(PREFIX)) return env.ASSETS.fetch(request)

    const key = pathname.slice(PREFIX.length)
    if (!SNAPSHOTS.has(key)) return unavailable('Unknown snapshot', 404)
    if (request.method !== 'GET') return unavailable('Method not allowed', 405)
    if (!env.COPYCAT_SNAPSHOTS_KV && !env.COPYCAT_SNAPSHOTS) return unavailable('Snapshot storage is unavailable', 503)

    try {
      const body = env.COPYCAT_SNAPSHOTS_KV
        ? await env.COPYCAT_SNAPSHOTS_KV.get(key, { type: 'stream', cacheTtl: 60 })
        : (await env.COPYCAT_SNAPSHOTS.get(key))?.body
      if (body == null) return unavailable('Snapshot not found', 404)
      return new Response(body, {
        headers: {
          'Content-Type': 'application/json; charset=utf-8',
          'Cache-Control': 'no-store',
          'X-Content-Type-Options': 'nosniff',
        },
      })
    } catch (error) {
      console.error('Snapshot storage read failed', key, error instanceof Error ? error.name : 'unknown')
      return unavailable('Snapshot storage is unavailable', 503)
    }
  },
}
