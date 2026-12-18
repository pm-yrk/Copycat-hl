from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import r2_budget


class UploadBudgetTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "usage.json"
        self.now = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)

    def test_restart_reuses_slot_and_monthly_operation_count(self):
        budget = r2_budget.UploadBudget(self.path, self.now)
        self.assertTrue(budget.start())
        budget.reserve()
        restarted = r2_budget.UploadBudget(self.path, self.now)
        self.assertFalse(restarted.start())
        with patch.object(r2_budget, "MONTHLY_CLASS_A_LIMIT", 1):
            with self.assertRaises(r2_budget.R2BudgetExceeded):
                restarted.reserve()

    def test_counts_new_bytes_without_double_counting_replacements(self):
        client = Mock()
        client.list_objects_v2.return_value = {"Contents": [{"Key": "live.json", "Size": 10}]}
        budget = r2_budget.UploadBudget(self.path, self.now)
        with patch.object(r2_budget, "BUCKET_LIMIT_BYTES", 525):
            budget.verify_storage(client, "snapshots", {"live.json": 12})
            with self.assertRaises(r2_budget.R2BudgetExceeded):
                budget.verify_storage(client, "snapshots", {"history.json": 1})
        self.assertEqual(budget.attempts, 2)

    def test_monthly_cap_stops_inventory_requests(self):
        client = Mock()
        budget = r2_budget.UploadBudget(self.path, self.now)
        with patch.object(r2_budget, "MONTHLY_CLASS_A_LIMIT", 0):
            with self.assertRaises(r2_budget.R2BudgetExceeded):
                budget.verify_storage(client, "snapshots", {"live.json": 1})
        client.list_objects_v2.assert_not_called()
