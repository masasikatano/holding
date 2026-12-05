#!/usr/bin/env python3
"""SEC EDGAR から watchlist ファンドの 13D / 13G 提出を収集する (Phase 1)。

- 標準ライブラリのみで動作する。
- watchlist.yaml の cik が null のファンドはスキップし、その旨を標準出力に残す
  (CIK は EDGAR で確認できた値だけを記入する運用。推測で埋めない)。
- 結果は docs/data/latest_13d.json と docs/data/funds.json に書き出す。
- EDGAR の利用条件に従い User-Agent を宣言し、リクエスト間隔を空ける。

使い方:
    python3 scripts/fetch_edgar.py [--days 120]
"""

import argparse
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WATCHLIST = ROOT / "scripts" / "watchlist.yaml"
DATA_DIR = ROOT / "docs" / "data"

USER_AGENT = "masasikatano-holding-tracker/0.1 (personal research)"
TARGET_FORMS = {"SC 13D", "SC 13D/A", "SC 13G", "SC 13G/A", "SCHEDULE 13D", "SCHEDULE 13D/A", "SCHEDULE 13G", "SCHEDULE 13G/A"}
REQUEST_INTERVAL_SEC = 0.2


def parse_watchlist(path: Path) -> list[dict]:
    """依存を増やさないため、watchlist.yaml の単純な構造だけをパースする。"""
    funds: list[dict] = []
    current: dict | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("- slug:"):
            if current is not None:
                funds.append(current)
            current = {"slug": stripped.split(":", 1)[1].strip()}
        elif current is not None and ":" in stripped and not stripped.startswith("#"):
            key, _, value = stripped.partition(":")
            key = key.strip()
            value = value.strip()
            if key in {"name", "category", "cik", "note"}:
                current[key] = None if value in ("", "null") else value
    if current is not None:
        funds.append(current)
    return funds


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_text(url: str, retries: int = 4) -> str:
    """完全提出物 .txt を取得する（SEC ヘッダの SUBJECT COMPANY 取得用）。"""
    last: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "*/*", "Host": "www.sec.gov"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as exc:  # 403/429 は待って再試行する
            last = exc
            time.sleep(2 * (attempt + 1))
    raise last  # type: ignore[misc]


def parse_subject_and_percent(submission_text: str) -> tuple[str | None, str | None, float | None]:
    """SEC ヘッダの SUBJECT COMPANY と、表紙の保有比率を抜き出す。

    - 対象会社名・CIK はヘッダの SUBJECT COMPANY セクションからのみ取る。
    - 保有比率は「Percent of Class」相当の行からのみ取り、書式ゆれで
      確実に取れない場合は None を返す（推測で埋めない）。
    """
    subject_name: str | None = None
    subject_cik: str | None = None
    m = re.search(
        r"SUBJECT COMPANY:(.*?)COMPANY CONFORMED NAME:\s*([^\n]+)\n"
        r"\s*CENTRAL INDEX KEY:\s*0*(\d+)",
        submission_text,
        re.DOTALL,
    )
    if m:
        subject_name = m.group(2).strip()
        subject_cik = m.group(3).strip()
    percent: float | None = None
    # 表紙 Row (11) 相当: "Percent of Class Represented by Amount in Row (11)"
    # の直後にある数値+%。書式ゆれに備え、同一行〜数行以内の最初の % 値を取る。
    pm = re.search(
        r"classPercent>\s*(\d+(?:\.\d+)?)\s*%?",
        submission_text,
        re.IGNORECASE,
    ) or re.search(
        r"Percent of Class[^%]{0,300}?(\d+(?:\.\d+)?)\s*%",
        submission_text,
        re.IGNORECASE | re.DOTALL,
    )
    if pm:
        try:
            percent = float(pm.group(1))
        except ValueError:
            percent = None
    return subject_name, subject_cik, percent


def enrich_filing(cik: str, accession: str) -> tuple[str | None, str | None, float | None]:
    """完全提出物 .txt から対象会社名・CIK・保有比率を得る。失敗時は (None, None, None)。"""
    acc_nodash = accession.replace("-", "")
    url = (
        f"https://www.sec.gov/Archives/edgar/data/"
        f"{int(cik)}/{acc_nodash}/{accession}.txt"
    )
    try:
        text = fetch_text(url)
    except Exception as exc:
        print(f"warn: subject header fetch failed {accession}: {exc}", file=sys.stderr)
        return None, None, None
    time.sleep(REQUEST_INTERVAL_SEC)
    return parse_subject_and_percent(text)


def recent_filings(cik: str, days: int) -> list[dict]:
    """data.sec.gov submissions から対象フォームの直近提出を返す。"""
    padded = cik.zfill(10)
    data = fetch_json(f"https://data.sec.gov/submissions/CIK{padded}.json")
    recent = data.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    dates = recent.get("filingDate", [])
    accessions = recent.get("accessionNumber", [])
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=days)).isoformat()
    items = []
    for form, filed, accession in zip(forms, dates, accessions):
        if form in TARGET_FORMS and filed >= cutoff:
            acc_nodash = accession.replace("-", "")
            items.append(
                {
                    "filed_at": filed,
                    "form": form,
                    "accession_number": accession,
                    "edgar_url": (
                        f"https://www.sec.gov/Archives/edgar/data/"
                        f"{int(cik)}/{acc_nodash}/{accession}-index.htm"
                    ),
                }
            )
    return items


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=120, help="遡る日数 (既定 120)")
    args = parser.parse_args()

    funds = parse_watchlist(WATCHLIST)
    items: list[dict] = []
    fund_rows: list[dict] = []
    for fund in funds:
        cik = fund.get("cik")
        row = {
            "slug": fund.get("slug"),
            "name": fund.get("name"),
            "category": fund.get("category"),
            "cik": cik,
            "note": fund.get("note"),
            "last_checked": None,
        }
        if not cik:
            print(f"skip (cik unverified): {fund.get('name')}", file=sys.stderr)
            fund_rows.append(row)
            continue
        try:
            filings = recent_filings(str(cik), args.days)
        except Exception as exc:  # 1ファンドの失敗で全体を止めない
            print(f"error fetching {fund.get('name')}: {exc}", file=sys.stderr)
            fund_rows.append(row)
            continue
        row["last_checked"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for filing in filings:
            name, scik, pct = enrich_filing(str(cik), filing["accession_number"])
            items.append(
                {
                    **filing,
                    "fund": fund.get("name"),
                    "fund_slug": fund.get("slug"),
                    "subject_company": name,
                    "subject_cik": scik,
                    # 保有比率は表紙「Percent of Class」行からのみ取得。取れなければ null。
                    "percent_of_class": pct,
                }
            )
        fund_rows.append(row)
        time.sleep(REQUEST_INTERVAL_SEC)

    items.sort(key=lambda x: x["filed_at"], reverse=True)
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "latest_13d.json").write_text(
        json.dumps({"generated_at": generated_at, "items": items}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (DATA_DIR / "funds.json").write_text(
        json.dumps({"generated_at": generated_at, "funds": fund_rows}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"13D/13G items: {len(items)} (funds with cik: {sum(1 for f in fund_rows if f['cik'])}/{len(fund_rows)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
