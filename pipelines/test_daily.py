import csv
import io
import tempfile
import unittest
import zipfile
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import duckdb
from jinja2 import Template

from pipelines.daily import JST, PAGE, download_daily, list_daily
from pipelines.invoice import list_files

BASE = date(2026, 11, 30)
NOW = datetime(2026, 12, 3, 8, tzinfo=JST)
LIST = """<tr><th>令和8年12月2日</th><td>doDownload('3','01')</td></tr>
<tr><th>令和8年12月1日</th><td>doDownload('2','01')</td></tr>
<tr><th>令和8年11月30日</th><td>doDownload('1','01')</td></tr>"""


def record(n, process="01", *, kind="2", begin="2026-11-01", expire="", cancel="", address="法人所在地"):
    return [
        "1",
        f"T{n:013}",
        process,
        "0",
        kind,
        "1",
        "1",
        begin,
        "2026-11-30",
        cancel,
        expire,
        address,
        "",
        "",
        "",
        "",
        "",
        "",
        "テスト法人",
        "",
        "",
        "",
        "",
        "",
    ]


def archive(day, rows):
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows(rows)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as out:
        out.writestr(f"diff_{day}.csv", stream.getvalue().encode())
    return data.getvalue()


class DailyTest(unittest.TestCase):
    def test_links(self):
        self.assertEqual(list_files("doDownload('1','1','01') doDownload('2','2','01')"), [("2", "2")])
        self.assertEqual(list(list_daily(LIST, BASE, NOW)), [date(2026, 12, 1), date(2026, 12, 2)])
        with self.assertRaisesRegex(ValueError, "2026-12-01"):
            list_daily(LIST.replace("'2','01'", "'2','02'"), BASE, NOW)
        with self.assertRaisesRegex(ValueError, "公開期間"):
            list_daily(LIST, date(2026, 10, 1), NOW)
        page = LIST.splitlines()[0].replace("12月2日", "12月28日")
        self.assertEqual(list_daily(page, date(2026, 12, 28), datetime(2027, 1, 5, 5, tzinfo=JST)), {})

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        with (self.root / "h_all_20261130_001.csv").open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(
                [
                    record(1),
                    record(2),
                    record(3),
                    record(4, begin="2026-12-02"),
                    record(5, expire="2026-12-02"),
                    record(6, begin="2026-12-03"),
                ]
            )
        with (self.root / "j_all_20261130.csv").open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(record(7, address=""))

    def apply(self, first, second):
        payloads = {
            PAGE: LIST.encode(),
            PAGE + "/dlfile?dlFilKanriNo=2&type=01": archive("20261201", first),
            PAGE + "/dlfile?dlFilKanriNo=3&type=01": archive("20261202", second),
        }
        with patch("pipelines.daily.fetch", side_effect=lambda url, **kw: payloads[url]):
            return download_daily(self.root, self.root, BASE, "test", now=NOW)

    def test_snapshot(self):
        sources = self.apply(
            [
                record(1, "99", kind=""),
                record(1, "03", expire="2026-12-02"),
                record(2, "02"),
                record(3, "99", kind=""),
                record(7, "02", address=""),
                record(8, address=""),
                record(9, kind="1"),
                record(10, "99", kind=""),
            ],
            [record(2, "04", cancel="2026-12-01"), record(11, kind="1")],
        )
        files = list(self.root.glob("*_diff_*.csv"))
        self.assertEqual({str(p) for p in files}, {p for s in sources for p in s["paths"]})
        for path in files:
            for n in (9, 10, 11):
                self.assertNotIn(f"T{n:013}", path.read_text())
        macros = Template(Path("shared/macros/local_government_code.sql").read_text()).module
        with duckdb.connect() as con:
            for name in ("raw/raw_reference_date", "raw/raw_issuers", "stg/stg_issuers"):
                path = Path("models/invoices") / (name + ".sql")
                sql = Template(path.read_text()).render(
                    ref=lambda s: s, local_government_code=macros.local_government_code
                )
                sql = sql.replace("data/invoice/", self.root.as_posix() + "/")
                con.execute(f"CREATE TEMP VIEW {path.stem} AS {sql}")
            rows = con.execute("""SELECT right(registration_number,1),is_registered,entity_type,legal_entity_number,file_date
                                FROM stg_issuers ORDER BY 1""").fetchall()
        self.assertEqual(
            [(r[0], r[1]) for r in rows],
            [("1", False), ("2", False), ("4", True), ("5", False), ("6", False), ("7", True), ("8", True)],
        )
        self.assertEqual({r[-1] for r in rows}, {date(2026, 12, 2)})
        self.assertEqual([r[2:4] for r in rows[-2:]], [("association", None), ("unclassified", None)])

    def test_no_organization_changes_still_advance_the_date(self):
        self.apply([record(9, kind="1")], [record(10, "99", kind="")])
        self.assertEqual(list(self.root.glob("*_diff_*.csv")), [])
        self.assertEqual((self.root / "as_of.txt").read_text(), "2026-12-02")

    def test_reject_incomplete_or_conflicting_data(self):
        for rows in ([], [record(1), record(1)], [record(1, "03")], [record(1, "04")], [record(1)[:-1]]):
            with self.subTest(rows=len(rows)), self.assertRaises(ValueError):
                self.apply(rows, [record(2)])
        self.assertFalse((self.root / "as_of.txt").exists())
