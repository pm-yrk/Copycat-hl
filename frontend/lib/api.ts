'use client'

import { getApiBaseUrl, getSupabase } from './supabase'

type ApiOptions = { signal?: AbortSignal; timeoutMs?: number }
const SNAPSHOT_MAX_AGE_MS = Number(process.env.NEXT_PUBLIC_SNAPSHOT_MAX_AGE_MS || 10 * 60 * 1000)



function copycatIsCloudflarePagesRuntime() {
  if (typeof window === 'undefined') return false
  const host = window.location.hostname || ''
  return host.endsWith('.pages.dev') || host.includes('copycat')
}

function copycatSnapshotFileForPath(path: string) {
  const clean = path.split('?')[0].replace(/\/+$/, '')
  const map: Record<string, string> = {
    '/api/dashboard-feed': 'dashboard-feed.json',
    '/api/dashboard-tick': 'dashboard-tick.json',
    '/api/performance-index': 'performance-index.json',
    '/api/data/v1/status': 'api/status.json',
    '/api/data/v1/public/leaderboard-preview': 'api/leaderboard-preview.json',
    '/api/data/v1/public/token-screener-preview': 'api/token-screener-preview.json',
    '/api/data/v1/public/coverage-preview': 'api/coverage-preview.json',
    '/api/data/v1/public/platform-health': 'api/platform-health.json',
    '/api/token-icons': 'token-icons.json',
    '/api/ranking-audit': 'api/ranking-audit.json',
    '/api/audit': 'api/audit.json',
    '/api/free-mode-status': 'api/free-mode-status.json',
    '/api/scanner-status': 'api/scanner-status.json',
  }
  return map[clean] || ''
}

function copycatSnapshotUrlsForPath(path: string) {
  const file = copycatSnapshotFileForPath(path)
  if (!file) return [] as string[]
  const configured = (process.env.NEXT_PUBLIC_SNAPSHOT_BASE_URL || 'https://pub-b9e0279f5eb0496b99c7fa37329e6b53.r2.dev').replace(/\/+$/, '')
  const urls: string[] = []
  if (configured) urls.push(`${configured}/${file}`)
  if (copycatIsCloudflarePagesRuntime()) urls.push(`/copycat-snapshots/${file}`)
  // Always keep the same-origin Cloudflare Pages bundled snapshot as a fallback.
  // This avoids blank/zero dashboards when R2 CORS, R2 upload paths, or env vars are wrong.
  urls.push(`/copycat-data/${file}`)
  return Array.from(new Set(urls))
}


function copycatFreshSnapshotUrlsForPath(path: string) {
  const file = copycatSnapshotFileForPath(path)
  if (!file) return [] as string[]
  const configured = (process.env.NEXT_PUBLIC_SNAPSHOT_BASE_URL || 'https://pub-b9e0279f5eb0496b99c7fa37329e6b53.r2.dev').replace(/\/+$/, '')
  const urls = configured ? [`${configured}/${file}`] : []
  if (copycatIsCloudflarePagesRuntime()) urls.push(`/copycat-snapshots/${file}`)
  return Array.from(new Set(urls))
}

function copycatPrefersSnapshot(path: string) {
  if (!copycatSnapshotFileForPath(path)) return false
  if (/[?&](live|full)=true(?:&|$)/.test(path)) return false
  return process.env.NEXT_PUBLIC_SNAPSHOT_FIRST === 'true'
    || process.env.NEXT_PUBLIC_STATIC_EXPORT === 'true'
    || copycatIsCloudflarePagesRuntime()
}

function copycatSnapshotTimestamp(payload: any) {
  const candidates = [
    payload?.snapshot_generated_at_ms,
    payload?.server_time_ms,
    payload?.updated_at_ms,
    payload?.as_of_ms,
    payload?.generated_at_ms,
    payload?.latest_ts_ms,
    payload?.latest_signal_ts_ms,
    payload?.latest_live_state_ts_ms,
    payload?.summary?.latest_signal_ts_ms,
    payload?.summary?.latest_live_state_ts_ms,
  ].map(Number).filter((value) => Number.isFinite(value) && value > 0)
  return candidates.length ? Math.max(...candidates) : 0
}

function assertUsableSnapshot(path: string, payload: any) {
  const file = copycatSnapshotFileForPath(path)
  if (!file || file === 'token-icons.json') return payload
  const timestamp = copycatSnapshotTimestamp(payload)
  if (!timestamp || Math.abs(Date.now() - timestamp) > SNAPSHOT_MAX_AGE_MS) {
    throw new Error('Snapshot is outside the live freshness window')
  }
  return payload
}

async function copycatFetchJson(url: string, options: ApiOptions = {}, cache: RequestCache = 'default') {
  const controller = options.signal ? null : new AbortController()
  const signal = options.signal || controller?.signal
  const timeout = controller ? window.setTimeout(() => controller.abort(), options.timeoutMs || 12000) : null
  try {
    const res = await fetch(url, { cache, signal })
    if (!res.ok) throw new Error(`Snapshot request failed: ${res.status}`)
    return await res.json()
  } finally {
    if (timeout) window.clearTimeout(timeout)
  }
}


async function authToken() {
  try {
    const supabase = await getSupabase()
    const { data } = await supabase.auth.getSession()
    return data.session?.access_token || 'demo'
  } catch {
    return 'demo'
  }
}

export async function apiGet(path: string, options: ApiOptions = {}) {
  const snapshotUrls = copycatSnapshotUrlsForPath(path)
  let lastKnownSnapshot: any = null
  if (snapshotUrls.length && copycatPrefersSnapshot(path)) {
    for (const url of snapshotUrls) {
      try {
        const payload = await copycatFetchJson(url, options, 'no-store')
        try {
          return assertUsableSnapshot(path, payload)
        } catch {
          // Preserve a valid but old snapshot as a last-known fallback. Dashboard
          // freshness checks still label this data delayed; it must never be
          // silently presented as live.
          lastKnownSnapshot ||= payload
        }
      } catch {
        // Try next snapshot source, then fall back to the live API.
      }
    }
  }

  const token = await authToken()
  const apiBase = await getApiBaseUrl()
  const controller = options.signal ? null : new AbortController()
  const signal = options.signal || controller?.signal
  const timeout = controller ? window.setTimeout(() => controller.abort(), options.timeoutMs || 12000) : null
  try {
    const res = await fetch(`${apiBase}${path}`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store',
      signal,
    })
    if (!res.ok) {
      const text = await res.text().catch(() => '')
      throw new Error(text || `Request failed: ${res.status}`)
    }
    return res.json()
  } catch (err: any) {
    if (lastKnownSnapshot) return lastKnownSnapshot
    if (err?.name === 'AbortError') throw new Error('Live data request timed out')
    if (err instanceof TypeError) throw new Error('Live data temporarily unavailable')
    throw err
  } finally {
    if (timeout) window.clearTimeout(timeout)
  }
}

export async function apiPost(path: string, body: any, options: ApiOptions = {}) {
  const token = await authToken()
  const apiBase = await getApiBaseUrl()
  const controller = options.signal ? null : new AbortController()
  const signal = options.signal || controller?.signal
  const timeout = controller ? window.setTimeout(() => controller.abort(), options.timeoutMs || 12000) : null
  try {
    const res = await fetch(`${apiBase}${path}`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    })
    if (!res.ok) {
      const text = await res.text().catch(() => '')
      throw new Error(text || `Request failed: ${res.status}`)
    }
    return res.json()
  } catch (err: any) {
    if (err?.name === 'AbortError') throw new Error('Live data request timed out')
    if (err instanceof TypeError) throw new Error('Live data temporarily unavailable')
    throw err
  } finally {
    if (timeout) window.clearTimeout(timeout)
  }
}

/**
 * Fresh public-data fetch used by the redesigned public pages.
 * Unlike apiGet(), this deliberately does not fall back to the bundled
 * /public/copycat-data files because those can be old at deploy time.
 * If R2 and the live API are both unavailable, callers should render an
 * unavailable/stale state rather than presenting an old number as live.
 */
export async function apiGetFresh(path: string, options: ApiOptions = {}) {
  const snapshotUrls = copycatFreshSnapshotUrlsForPath(path)
  for (const url of snapshotUrls) {
    try {
      return assertUsableSnapshot(path, await copycatFetchJson(url, options, 'no-store'))
    } catch {
      // Fall through to the authenticated/live API below.
    }
  }

  const token = await authToken()
  const apiBase = await getApiBaseUrl()
  const controller = options.signal ? null : new AbortController()
  const signal = options.signal || controller?.signal
  const timeout = controller ? window.setTimeout(() => controller.abort(), options.timeoutMs || 12000) : null
  try {
    const res = await fetch(`${apiBase}${path}`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store',
      signal,
    })
    if (!res.ok) {
      const text = await res.text().catch(() => '')
      throw new Error(text || `Request failed: ${res.status}`)
    }
    return res.json()
  } catch (err: any) {
    if (err?.name === 'AbortError') throw new Error('Live data request timed out')
    if (err instanceof TypeError) throw new Error('Live data temporarily unavailable')
    throw err
  } finally {
    if (timeout) window.clearTimeout(timeout)
  }
}
