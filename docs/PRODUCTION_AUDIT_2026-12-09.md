# Copycat production audit — 9 December 2026

## Executive status

The public snapshot pipeline was healthy when checked at approximately 20:33 UTC. The live R2 dashboard feed reported 50 selected wallets, 50 live states, zero stale or missing states, and a snapshot generated at 20:33:34 UTC. The dashboard and performance feed were responding. This confirms feed freshness and coverage at that time; it does not establish that the selector chooses the 50 most profitable traders or that every internal service is healthy.

The public index remains on the legacy V2 method and is materially negative. No production changes were made during this audit. V3 and the V4 ranking preparation remain unactivated behind the existing safety gate.

## Severity-ranked findings

### Critical — selected cohort is not verified as the 50 most profitable wallets

The public `api/ranking-audit.json` reports 474,166 registry wallets and 50 selected wallets, with method note: “Local scanner v1 ranking from visible Hyperliquid live state, not a full historical profit audit.” The separate platform-health snapshot reports historical cumulative registry/discovery counts, but those counts are not proof that the current cohort passed fresh trade-history qualification. Therefore the live 50/50 state count is a coverage check only, not a profitability qualification result.

The repository's V4 rollout documentation requires a fresh Windows preparation report with 50 fully qualified candidates using actual fills, funding, account state and portfolio histories. No such fresh report or simultaneous evidence was available in this session. Keep V4 in safe hold until that evidence is produced and reviewed.

### Critical — improved index is not active in production

The public `performance-index.json` identifies `local_snapshot_index_v2` and `copycat_consensus_equity_normalized_v2`. At the latest observed point (9 December 2026 20:31 UTC), it reported:

| Series | Return since 23 August 2026 | Evidence |
|---|---:|---|
| Copycat V2 | -53.9974% | 1,152 points; max drawdown -57.0020% |
| BTC | -35.1372% | same public performance payload |
| ETH | -38.5168% | same public performance payload |
| S&P proxy | -6.2711% | Hyperliquid Trade[XYZ] perpetual benchmark |

These are observed published V2 results, not a V3 strategy backtest. The V3 implementation in the repository has regression coverage, but its activation manifest and production process/state were not accessible for verification. The negative V2 result must remain visible as observed history; changing formulas cannot retroactively make it positive.

### High — production publisher and authoritative state owner remain unverified

R2 objects were updating in lockstep with live wallet and signal timestamps during the observation window. The public platform-health payload describes the local snapshot publisher and says the dashboard does not require Render or Supabase. GitHub Actions also show recurring successful runs of the separate “Record wallet positioning history” workflow. That workflow archives position history; it is not evidence that it selects wallets or publishes the live dashboard.

The repository's Cloudflare Pages workflow is manual recovery only; its comments identify the connected Git deployment as the production deployment path. I could not inspect Cloudflare deployment configuration, Oracle services, Windows scheduled tasks, the publisher's private environment, or its live SQLite state in this session. No competing writer was identified, but sole-writer status is not proven.

### Medium — historical backfill and V3 backtest are not supportable from current evidence

The public V2 series contains 1,152 observed points beginning 23 August 2026. The available repository contains V3 engine code and tests, but no current production wallet history/state archive sufficient to reconstruct V3 returns, funding, deposits/withdrawals, or execution assumptions. No V3 backtest or historical backfill was claimed or performed. Preserve V2 history and do not splice simulated results into it.

## Work performed and checks

- Read the guarded rollout, prior ranking review, portfolio case study, publisher logic and snapshot-fetch code.
- Queried current public R2 performance, dashboard, ranking-audit, status, audit and platform-health snapshots. At 20:33 UTC, dashboard and signal timestamps were current and 50/50 wallet states were live.
- Confirmed the repository's Pages workflow is a manual recovery workflow and the history archive workflow is separate from live publishing.
- Ran 34 offline regression tests covering V3 accounting, activation preparation, ranking evidence, history pagination, position history, scan scheduling and Telegram deduplication: all passed.
- Made no publisher, database, index, ranking, credential, task-scheduler or production deployment changes. The Windows handoff made local copies of the index state/history; no live data was altered.

## Windows handoff findings (21:10–21:11 UTC)

The user supplied a read-only handoff ZIP from the Windows machine. Its inventory found seven Copycat scheduled tasks, all disabled, including the snapshot publisher, wallet registry scoring, consistency ranking, expanded discovery, integrity check, watchdog and Telegram alerts. The snapshot-publisher task last ran on 27 October 2026. Its configured settings report `LOCAL_ONLY=false`; this is configuration evidence, not proof that the task is currently running.

The hot SQLite backup passed `PRAGMA integrity_check`. It contains 16,621 V2 performance points, from 23 August through 27 October 2026. Its paired state JSON also ends on 27 October with NAV 72.4053. A second publisher-directory V2 state copy ends in July and differs from that history. Neither backup contains the current December public index state.

At 21:11 UTC, a fresh public R2 request returned a dashboard snapshot generated at 21:11:07 with 50/50 live states and zero stale/missing states. This confirms that a writer outside the disabled Windows tasks (or an unobserved mechanism) was publishing at that moment. The handoff intentionally omitted raw task arguments, and the task launchers use Windows Script Host, so the exact writer remains unidentified. Do not re-enable or stop any task until its entrypoint, responsibilities and relation to the live R2 writer are established.

A separate public performance request at 21:13 UTC still reported V2, with NAV 46.4688 (−53.5312%) from 23 August 2026 and 1,151 published points. This live series does not match the saved Windows V2 state/history, which end on 27 October; the later public observations are not present in the supplied local index archive.

The handoff confirms the ranking-preparation repository and publisher folders exist on the Windows machine, but it does not include a fresh V4 ranking report or a backup of the wallet-registry database. The V4 preparation scan updates local metric/evidence rows; preserve that database before running it. No ranking scan or production change was made from this handoff.

## Rollout gates and required access

1. Obtain fresh Windows ranking-preparation evidence with at least 50 fully qualified wallets; fewer than 50 means safe hold.
2. Verify the currently running publisher path, scheduled tasks, upload safeguards and exact legacy state/history paths on the Windows/Oracle host.
3. Pause the verified writer, create and integrity-check backups of its current state and history, then prepare the V3 activation manifest outside live paths.
4. Deploy the publisher and V3 module together; install the manifest only after reviewing the prepared report and backups.
5. Verify the first and subsequent V3 publications, allocation reconciliation, benchmark continuity, timestamp freshness, restart persistence and rollback path before declaring activation.

The active publisher's production state, Oracle access and Windows ranking scan were unavailable to this session. The Render connector also required reauthentication; that reconnection was requested. Supabase reports the `Copycat-hl` project as `INACTIVE`, while current public snapshots say Supabase is not required for dashboard delivery.

## Source references

- Live public snapshots: `https://pub-b9e0279f5eb0496b99c7fa37329e6b53.r2.dev/dashboard-feed.json`, `performance-index.json`, `api/ranking-audit.json`, `api/status.json`, `api/platform-health.json`.
- Repository rollout gates: `docs/RANKING_V4_ROLLOUT.md`.
- Prior evidence review: `docs/RANKING_REVIEW_2026_10_05.md`.
- Offline V3 engine: `scripts/local_snapshot_publisher/performance_index_v3.py`.
- Current publisher selector/activation gate: `scripts/local_snapshot_publisher/publish_snapshots.py`.
