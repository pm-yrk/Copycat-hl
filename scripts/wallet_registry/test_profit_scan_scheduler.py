import datetime as dt
import sqlite3
import unittest
from unittest.mock import patch

import copycat_profit_history_worker_v1 as worker


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(':memory:')
        self.con.row_factory = sqlite3.Row
        self.con.executescript('''
            CREATE TABLE wallets(address TEXT PRIMARY KEY, discovery_count INTEGER);
            CREATE TABLE wallet_trade_daily(address TEXT, day_utc TEXT, trade_count INTEGER, notional_usd REAL);
            CREATE TABLE wallet_profit_metrics(address TEXT PRIMARY KEY, observed_at_utc TEXT,
                score_ready INTEGER, history_complete INTEGER, net_pnl REAL, account_value REAL,
                span_days REAL, fill_count INTEGER, active_days INTEGER, observed_weeks INTEGER,
                profitable_weeks INTEGER, profitable_week_ratio REAL);
        ''')
        self.old = '0x' + '1' * 40
        self.new = '0x' + '2' * 40
        self.con.executemany('INSERT INTO wallets VALUES (?, 25)', [(self.old,), (self.new,)])
        self.con.execute('INSERT INTO wallet_profit_metrics VALUES (?, ?, 1, 1, 1000, 10000, 90, 200, 30, 8, 6, 0.75)',
                         (self.old, '2026-01-01T00:00:00+00:00'))
        self.con.commit()

    def tearDown(self):
        self.con.close()

    def test_discovery_backlog_does_not_starve_profitable_challengers(self):
        with patch.object(worker, 'utc_now', return_value=dt.datetime(2026, 10, 5, tzinfo=dt.timezone.utc)):
            self.assertEqual(worker.choose_candidate(self.con, []), self.old)
            self.assertEqual(worker.choose_candidate(self.con, []), self.new)
            self.assertEqual(worker.choose_candidate(self.con, []), self.old)

    def test_active_members_still_have_refresh_priority(self):
        self.assertEqual(worker.choose_candidate(self.con, [self.old]), self.old)

    def test_prefers_wallet_that_previously_met_all_consistency_rules(self):
        self.con.execute('INSERT INTO wallet_profit_metrics VALUES (?, ?, 1, 1, 2000, 10000, 90, 200, 30, 8, 4, 0.5)',
                         (self.new, '2025-12-01T00:00:00+00:00'))
        self.con.commit()
        with patch.object(worker, 'utc_now', return_value=dt.datetime(2026, 10, 5, tzinfo=dt.timezone.utc)):
            self.assertEqual(worker.choose_candidate(self.con, []), self.old)
            self.con.execute('UPDATE wallet_profit_metrics SET profitable_week_ratio=0.5 WHERE address=?', (self.old,))
            self.con.execute('UPDATE profit_scan_scheduler SET turn=2')
            self.con.commit()
            self.assertEqual(worker.choose_candidate(self.con, []), self.new)

    def test_failed_live_wallet_does_not_block_other_scans(self):
        worker.choose_candidate(self.con, [])
        self.con.execute('INSERT INTO wallet_profit_attempts VALUES (?, ?, ?)',
                         (self.old, worker.utc_text(), 'API unavailable'))
        self.con.commit()
        self.assertEqual(worker.choose_candidate(self.con, [self.old]), self.new)

    def test_failed_scan_preserves_values_and_original_observation_time(self):
        self.con.executescript('''
            CREATE TABLE wallet_profit_attempts(address TEXT PRIMARY KEY, attempted_at_utc TEXT, error TEXT);
            CREATE TABLE wallet_profit_history(address TEXT, observed_at_utc TEXT, metrics_json TEXT);
            ALTER TABLE wallets ADD COLUMN last_scanned_utc TEXT;
            ALTER TABLE wallets ADD COLUMN scan_count INTEGER DEFAULT 0;
            ALTER TABLE wallets ADD COLUMN ok INTEGER;
            ALTER TABLE wallets ADD COLUMN last_error TEXT;
            ALTER TABLE wallets ADD COLUMN updated_utc TEXT;
        ''')
        before = dict(self.con.execute('SELECT * FROM wallet_profit_metrics WHERE address=?', (self.old,)).fetchone())
        worker.store_metrics(self.con, worker.error_metrics(self.old, 'temporary timeout'))
        after = dict(self.con.execute('SELECT * FROM wallet_profit_metrics WHERE address=?', (self.old,)).fetchone())
        self.assertEqual(before, after)
        self.assertEqual(self.con.execute('SELECT count(*) FROM wallet_profit_history').fetchone()[0], 1)


if __name__ == '__main__':
    unittest.main()
