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

// A single KV write can carry the four public files. Read just the small
// directory and return the requested bytes without parsing index history.
const CORE = new Set(['dashboard-feed.json', 'dashboard-tick.json', 'performance-index.json', 'api/status.json'])

async function readPublicFile(kv, key) {
  if (CORE.has(key)) {
    const pack = await kv.get('core-v1.pack', { type: 'arrayBuffer', cacheTtl: 60 })
    if (pack) {
      const prefix = new Uint8Array(pack, 0, Math.min(1024, pack.byteLength))
      const end = prefix.indexOf(10)
      if (end < 1) throw new Error('Invalid snapshot directory')
      const directory = JSON.parse(new TextDecoder().decode(prefix.subarray(0, end)))
      const entry = directory[key]
      if (entry) {
        const [offset, size] = entry
        if (!Number.isSafeInteger(offset) || !Number.isSafeInteger(size) ||
            offset < 0 || size < 1 || end + 1 + offset + size > pack.byteLength) {
          throw new Error('Invalid snapshot range')
        }
        return new Uint8Array(pack, end + 1 + offset, size)
      }
    }
  }
  // Keep existing publishers working during migration and rollback.
  return kv.get(key, { type: 'stream', cacheTtl: 60 })
}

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
        ? await readPublicFile(env.COPYCAT_SNAPSHOTS_KV, key)
        : (await env.COPYCAT_SNAPSHOTS.get(key))?.body
      if (body == null) return unavailable('Snapshot not found', 404)
      return new Response(body, {
        headers: {
          'Content-Type': 'application/json; charset=utf-8',
          'Cache-Control': 'no-store',
          'X-Content-Type-Options': 'nosniff',
          'X-Copycat-Source': body instanceof Uint8Array ? 'core-v1' : 'individual',
        },
      })
    } catch (error) {
      console.error('Snapshot storage read failed', key, error instanceof Error ? error.name : 'unknown')
      return unavailable('Snapshot storage is unavailable', 503)
    }
  },
}
