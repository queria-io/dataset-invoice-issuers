"""国税庁の差分ZIPはメモリだけで読み、法人と社団の最新行だけを取り出す。"""

import csv
import hashlib
import io
import re
import zipfile
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import jpholiday

from shared.fetch import fetch

PAGE = "https://www.invoice-kohyo.nta.go.jp/download/sabun"
JST = timezone(timedelta(hours=9))
LINK = re.compile(r"doDownload\('(\d+)','01'\)")
DATE = re.compile(r"令和(\d+)年(\d+)月(\d+)日")


def business_day(day: date) -> bool:
    return day.weekday() < 5 and not jpholiday.is_holiday(day) and "0103" < day.strftime("%m%d") < "1229"


def list_daily(page: str, base: date, now: datetime, *, through: date | None = None) -> dict[date, list[str]]:
    """全件データの基準日の翌日から、翌稼働日の公開時刻を迎えた日までを確認する。"""
    files = {}
    for row in re.findall(r"<tr\b.*?</tr>", page, re.DOTALL):
        links = LINK.findall(row)
        if not links:
            continue
        match = DATE.search(row)
        if not match:
            raise ValueError("差分データの作成日がありません")
        y, m, d = map(int, match.groups())
        day = date(y + 2018, m, d)
        if day in files or len(set(links)) != len(links):
            raise ValueError(f"差分一覧が重複しています: {day}")
        files[day] = links

    if not files or min(files) > base:
        raise ValueError("差分の公開期間に全件の基準日が含まれません")
    today = now.astimezone(JST)
    published = today.date() if today.hour >= 6 else today.date() - timedelta(days=1)
    while not business_day(published):
        published -= timedelta(days=1)
    end = max(published - timedelta(days=1), max(files))
    if max(files) > today.date() or base > today.date():
        raise ValueError("公表日の範囲が不正です")
    if through is not None:
        if not base < through <= end:
            raise ValueError("照合日が差分の公開範囲外です")
        end = through
    day = base + timedelta(days=1)
    while day <= end:
        if business_day(day) and day not in files:
            # 提供対象なしとリンクの欠落は区別できない。次の全件で再開する。
            raise ValueError(f"差分データがない稼働日: {day}")
        day += timedelta(days=1)
    return {day: files[day] for day in sorted(files) if base < day <= end}


def monthly_types(directory: Path) -> dict[str, str]:
    """法人と社団の区別は全件ファイルの区分を優先する。"""
    known = {}
    for path in directory.glob("[hj]_all_*.csv"):
        before = len(known)
        with path.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.reader(f, strict=True):
                if len(row) != 24:
                    raise ValueError("全件CSVの列数が不正です")
                if row[6] == "1":
                    if row[4] != "2" or row[1] in known:
                        raise ValueError("全件CSVの最新行の人格区分または一意性が不正です")
                    known[row[1]] = path.name[0]
                elif row[6] != "0":
                    raise ValueError("全件CSVの最新履歴が不正です")
        if len(known) == before:
            raise ValueError("全件CSVが空です")
    return known


def changes(payload: bytes, expected: str, known: dict[str, str]):
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        if [name for name in archive.namelist() if name.lower().endswith(".csv")] != [expected]:
            raise ValueError(f"差分CSVが一致しません: {expected}")
        with archive.open(expected) as src:
            reader = csv.reader(io.TextIOWrapper(src, encoding="utf-8-sig", newline=""), strict=True)
            for row in reader:
                if len(row) != 24:
                    raise ValueError("差分CSVの列数が不正です")
                if row[4] == "1":
                    continue
                number, process = row[1:3]
                if process == "99":
                    # 区分のない削除行も、既知の法人・社団だけを対象にする。
                    if number in known:
                        yield number, known[number], ["", number, "99"] + [""] * 21
                    continue
                if row[6] == "0":
                    continue
                if row[4] != "2" or row[6] != "1" or process not in ("01", "02", "03", "04"):
                    raise ValueError("差分CSVの区分が不正です")
                if not re.fullmatch(r"T[0-9]{13}", number) or not row[7] or not row[18]:
                    raise ValueError("差分CSVの最新行に必須項目がありません")
                if (process == "03" and not row[10]) or (process == "04" and not row[9]):
                    raise ValueError("差分CSVの失効日または取消日がありません")
                # 項番18は法人専用。項番21は個人を除くと社団専用。空欄だけなら確定を待つ。
                kind = known.get(number)
                if kind in (None, "u"):
                    kind = "h" if row[11] else "j" if row[14] else "u"
                known[number] = kind
                row[0] = ""  # 混在する元ファイルの通し番号は残さない
                yield number, kind, row
            if not reader.line_num:
                raise ValueError("差分CSVが空です")


def download_daily(
    directory: Path,
    output: Path,
    base: date,
    user_agent: str,
    *,
    now: datetime | None = None,
    through: date | None = None,
) -> list[dict]:
    page = fetch(PAGE, user_agent=user_agent).decode("utf-8")
    files = list_daily(page, base, now or datetime.now(JST), through=through)
    known = monthly_types(directory)
    current = {}
    sources = []
    for day, links in files.items():
        seen = set()
        for i, number in enumerate(links, 1):
            suffix = f"_{i:03}" if len(links) > 1 else ""
            name = f"diff_{day:%Y%m%d}{suffix}.csv"
            url = f"{PAGE}/dlfile?dlFilKanriNo={number}&type=01"
            payload = fetch(url, user_agent=user_agent, timeout=300)
            source = {
                "url": url,
                "page_url": PAGE,
                "bytes": len(payload),
                "media_type": "application/zip",
                "sha256": hashlib.sha256(payload).hexdigest(),
                "retrieved_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "paths": [],
            }
            for key, kind, row in changes(payload, name, known):
                # 同じ日に旧履歴の削除 (99) と訂正後の最新行が届いたら、後者を採用する。
                if key in seen:
                    if row[2] == "99":
                        continue
                    raise ValueError(f"同日の最新行が重複しています: {day}")
                if row[2] != "99":
                    seen.add(key)
                current[key] = (kind + "_" + name, row, source)
            del payload
            sources.append(source)

    grouped = defaultdict(list)
    for path, row, source in current.values():
        if path not in grouped:
            source["paths"].append(str(output / path))
        grouped[path].append(row)
    for path, rows in grouped.items():
        with (directory / path).open("w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows(rows)
    (directory / "as_of.txt").write_text((through or max(files, default=base)).isoformat(), encoding="ascii")
    return sources
