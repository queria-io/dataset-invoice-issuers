import csv
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from pipelines.daily import PAGE, list_daily
from pipelines.invoice import monthly_date
from pipelines.reconcile import freshness, reconcile
from pipelines.test_daily import BASE, LIST, NOW, archive, record


class ReconcileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.old = Path(tmp.name) / "old"
        self.new = Path(tmp.name) / "new"
        for directory, day in ((self.old, "20261130"), (self.new, "20261201")):
            directory.mkdir()
            for i in range(1, 6):
                self.write(directory / f"h_all_{day}_{i:03}.csv", record(i))
            self.write(directory / f"j_all_{day}.csv", record(6, address=""))
        self.changes = [record(7, address=""), record(8, kind="1"), record(1, "03", expire="2026-12-01")]

    def write(self, path, *rows):
        with path.open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerows(rows)

    def compare(self):
        payloads = {PAGE: LIST.encode(), PAGE + "/dlfile?dlFilKanriNo=2&type=01": archive("20261201", self.changes)}
        with patch("pipelines.daily.fetch", side_effect=lambda url, **kw: payloads[url]):
            return reconcile(self.old, self.new)

    def test_same_day_and_resolved(self):
        self.write(self.new / "h_all_20261201_001.csv", self.changes[2], self.changes[0])
        self.write(self.new / "h_diff_20261202.csv", record(9))
        result = self.compare()
        self.assertEqual(result["archives"], 1)
        self.assertEqual(result["daily"], {"rows": 7, "unclassified": 1})
        self.assertEqual(result["monthly"], {"rows": 7, "unclassified": 0})
        counts = result["counts"]
        self.assertEqual(counts.pop("resolved"), 1)
        self.assertFalse(any(counts.values()))

    def test_differences(self):
        self.write(self.new / "h_all_20261201_002.csv", record(9))
        counts = self.compare()["counts"]
        self.assertEqual((counts["missing_daily"], counts["missing_monthly"]), (1, 2))
        for col in ("expire_date", "is_registered", "process"):
            self.assertEqual(counts[col], 1)

    def test_require_both_full_sources(self):
        with self.assertRaises(ValueError):
            reconcile(self.old, self.old)
        (self.new / "j_all_20261201.csv").unlink()
        with self.assertRaises(ValueError):
            monthly_date(self.new)

    def test_check_only_days_through_cutoff(self):
        self.assertEqual(len(list_daily(LIST, BASE, NOW, through=date(2026, 12, 1))), 1)
        with self.assertRaises(ValueError):
            list_daily(LIST, BASE, NOW, through=date(2026, 12, 3))
        with self.assertRaises(ValueError):
            list_daily(LIST.replace("'2','01'", "'2','02'"), BASE, NOW, through=date(2026, 12, 1))

    def test_year_end_uses_new_monthly_date(self):
        page = LIST.splitlines()[0].replace("12月2日", "12月28日")
        now = datetime(2027, 1, 5, 8, tzinfo=NOW.tzinfo)
        self.assertEqual(list_daily(page, date(2026, 12, 28), now, through=date(2026, 12, 31)), {})

    def test_freshness(self):
        end = NOW + timedelta(days=1)
        self.assertTrue(freshness(BASE, BASE, NOW, NOW, end)["within_24h"])
        self.assertFalse(freshness(BASE, BASE, NOW, NOW, end + timedelta(seconds=1))["within_24h"])
        self.assertFalse(freshness(BASE, date(2026, 11, 29), NOW, NOW, end)["within_24h"])
        for observed in (end, NOW.replace(tzinfo=None), NOW - timedelta(days=7)):
            with self.assertRaises(ValueError):
                freshness(BASE, BASE, observed, NOW, end)
