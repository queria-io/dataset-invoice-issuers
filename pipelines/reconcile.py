"""前回の全件に差分を再適用し、今回の全件と同日で照合する。登録番号や行は出力しない。"""

import argparse
import csv
import json
import shutil
import tempfile
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
from jinja2 import Template

from pipelines.daily import JST, download_daily, monthly_types
from pipelines.invoice import USER_AGENT, monthly_date

FIELDS = (
    "registration_number",
    "entity_type",
    "legal_entity_number",
    "process",
    "is_registered",
    "registration_date",
    "update_date",
    "disposal_date",
    "expire_date",
)


def snapshot(db, table: str, directory: Path, cutoff: date, *, full: bool):
    """本番と同じSQLで、全件だけの表か日次差分込みの表を作る。"""
    macro = Template(Path("shared/macros/local_government_code.sql").read_text()).module
    db.execute("create or replace temp view raw_reference_date as select date '" + cutoff.isoformat() + "' file_date")
    for layer in ("raw/raw_issuers", "stg/stg_issuers"):
        path = Path("models/invoices") / (layer + ".sql")
        sql = Template(path.read_text()).render(ref=lambda s: s, local_government_code=macro.local_government_code)
        if full:
            sql = sql.replace("*.csv", "*_all_*.csv")
        sql = sql.replace("data/invoice/", str(directory.resolve()).replace("'", "''") + "/")
        db.execute(f"create or replace temp view {path.stem} as {sql}")
    db.execute(f"create temp table {table} as select {', '.join(FIELDS)} from stg_issuers")
    count, distinct, unknown = db.execute(f"""
        select count(*), count(distinct registration_number), countif(entity_type='unclassified')
        from {table}
    """).fetchone()
    if not count or distinct != count:
        raise ValueError("登録番号が空または重複しています")
    return {"rows": count, "unclassified": unknown}


def compare(db):
    columns = {
        "missing_daily": "d.registration_number is null",
        "missing_monthly": "m.registration_number is null",
        "resolved": "d.entity_type='unclassified' and m.entity_type in ('corporation','association')",
    }
    for field in FIELDS[1:]:
        condition = f"d.{field} is distinct from m.{field}"
        if field in ("entity_type", "legal_entity_number"):
            condition += " and d.entity_type <> 'unclassified'"
        columns[field] = f"d.registration_number is not null and m.registration_number is not null and {condition}"
    sql = ", ".join(f"countif({expr})" for expr in columns.values())
    counts = db.execute(f"select {sql} from daily d full join monthly m using (registration_number)").fetchone()
    return dict(zip(columns, counts, strict=True))


def reconcile(previous: Path, current: Path):
    base = monthly_date(previous)
    cutoff = monthly_date(current)
    if base >= cutoff:
        raise ValueError("前回と今回の全件の基準日が逆順か同じです")
    monthly_types(current)
    with tempfile.TemporaryDirectory() as work, duckdb.connect() as db:
        folder = Path(work)
        for path in previous.glob("[hj]_all_*.csv"):
            shutil.copyfile(path, folder / path.name)
        sources = download_daily(folder, folder, base, USER_AGENT, through=cutoff)
        return {
            "base": base.isoformat(),
            "cutoff": cutoff.isoformat(),
            "archives": len(sources),
            "daily": snapshot(db, "daily", folder, cutoff, full=False),
            "monthly": snapshot(db, "monthly", current, cutoff, full=True),
            "counts": compare(db),
        }


def freshness(as_of: date, api_date: date, observed: datetime, published: datetime, api: datetime):
    if any(t.utcoffset() is None for t in (observed, published, api)) or not observed <= published <= api:
        raise ValueError("時刻にはタイムゾーンと正しい順序が必要です")
    if observed.astimezone(JST).date() < as_of or api.astimezone(JST).date() < api_date:
        raise ValueError("観測時刻が基準日より前です")
    return {
        "source_date": as_of.isoformat(),
        "api_date": api_date.isoformat(),
        "publication_seconds": (published - observed).total_seconds(),
        "api_seconds": (api - observed).total_seconds(),
        "within_24h": api_date == as_of and api - observed <= timedelta(hours=24),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    cmd = commands.add_parser("compare")
    cmd.add_argument("previous", type=Path)
    cmd.add_argument("current", type=Path)
    cmd = commands.add_parser("freshness")
    for name in ("as-of", "api-date"):
        cmd.add_argument("--" + name, type=date.fromisoformat, required=True)
    for name in ("observed", "published", "api"):
        cmd.add_argument("--" + name, type=datetime.fromisoformat, required=True)
    args = parser.parse_args()
    try:
        if args.mode == "compare":
            report = reconcile(args.previous, args.current)
            failed = any(n for k, n in report["counts"].items() if k != "resolved")
        else:
            report = freshness(args.as_of, args.api_date, args.observed, args.published, args.api)
            failed = not report["within_24h"]
    except (duckdb.Error, ValueError, OSError, csv.Error, zipfile.BadZipFile):
        parser.error("比較できません。ファイル、基準日、差分の掲載範囲、時刻を確認してください")
    print(json.dumps(report, indent=2))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
