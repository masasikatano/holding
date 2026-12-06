#!/usr/bin/env python3
"""Form 13F-HR の取得・パース・スナップショット・前期差分 (Phase 2, Task D)。

標準ライブラリのみ。推測で値を埋めない。

- 各ファンドの最新 13F-HR (13F-HR/A があればそちらを正) を取得
- Information Table XML を xml.etree.ElementTree でパース
- value の単位: 13F-HR の XML の <value> はドル単位として扱う。
  (2023 年以降の EDGAR 13F 提出はドル単位。千ドル単位の旧様式と
  単位の異なる四半期同士は比較しない運用とする)
- Put/Call 行は現物ロング集計から除外し、別枠(options)で保持
- スナップショット: data/snapshots/<cik>_<period>.json (docs/ には置かない)
- 差分: CUSIP 単位で New / Exit / Add / Reduce (株数比較)
- ファンド別結果: docs/data/funds/<slug>.json
- CUSIP->ticker: scripts/cusip_map.json に蓄積、未解決分のみ OpenFIGI 照会(結果をキャッシュ)

使い方:
    python3 scripts/fetch_13f.py [--no-network] [--openfigi]
    --no-network: EDGAR に触らず、既存スナップショットから差分・JSON を再生成
    --openfigi: 未解決 CUSIP を OpenFIGI に照会する (既定では照会しない)
"""

import argparse
import json
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WATCHLIST = ROOT / "scripts" / "watchlist.yaml"
CUSIP_MAP = ROOT / "scripts" / "cusip_map.json"
SNAP_DIR = ROOT / "data" / "snapshots"
FUNDS_OUT = ROOT / "docs" / "data" / "funds"

USER_AGENT = "masasikatano-holding-tracker/0.1 (personal research)"
REQUEST_INTERVAL_SEC = 0.2
OPENFIGI_URL = "https://api.openfigi.com/v3/mapping"
# ドル単位前提。旧千ドル様式が疑われる場合の検出用しきい値は設けない
# (提出のカバー/XML 実態で確認する運用。自動換算はしない)。
VALUE_UNIT = "USD"


def parse_watchlist(path: Path) -> list[dict]:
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


def fetch_text(url: str) -> str:
    # www.sec.gov は UA のみだと 403 になるため fetch_edgar.py と同じヘッダを付ける
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "*/*", "Host": "www.sec.gov"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read()
    for enc in ("utf-8", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def latest_13f_filing(cik: str) -> dict | None:
    """最新の 13F-HR 系提出を返す。同一 reportDate で /A があれば /A を優先。"""
    padded = cik.zfill(10)
    data = fetch_json(f"https://data.sec.gov/submissions/CIK{padded}.json")
    recent = data.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    filings = recent.get("filingDate", [])
    accessions = recent.get("accessionNumber", [])
    reports = recent.get("reportDate", [])
    primaries = recent.get("primaryDocument", [])
    cands = []
    for i, form in enumerate(forms):
        if form in ("13F-HR", "13F-HR/A"):
            cands.append({
                "form": form,
                "filed_at": filings[i] if i < len(filings) else "",
                "accession": accessions[i] if i < len(accessions) else "",
                "period": reports[i] if i < len(reports) else "",
                "primary": primaries[i] if i < len(primaries) else "",
            })
    if not cands:
        return None
    # period の降順、同一 period では /A を優先
    cands.sort(key=lambda c: (c["period"], c["form"].endswith("/A")), reverse=True)
    return cands[0]


def filing_dir_url(cik: str, accession: str) -> str:
    return (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
            f"{accession.replace('-', '')}/")


def find_infotable_urls(index_html: str, base: str) -> list[str]:
    hrefs = re.findall(r'href="([^"]+\.xml)"', index_html, flags=re.IGNORECASE)
    seen: list[str] = []
    for h in hrefs:
        if h.startswith("http"):
            u = h
        elif h.startswith("/"):
            u = "https://www.sec.gov" + h
        else:
            u = base + h
        if u not in seen:
            seen.append(u)
    return seen


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_infotable(xml_text: str) -> list[dict]:
    root = ET.fromstring(xml_text)
    rows = []
    for entry in root.iter():
        if local(entry.tag) != "infoTable":
            continue
        g = {local(c.tag): (c.text or "").strip() for c in entry}
        # ElementTree は local-name() 述語に対応しないため手動走査
        shrs_amt, shrs_type = "", ""
        for c in entry:
            if local(c.tag) == "shrsOrPrnAmt":
                for s in c:
                    if local(s.tag) == "sshPrnamt":
                        shrs_amt = (s.text or "").strip()
                    elif local(s.tag) == "sshPrnamtType":
                        shrs_type = (s.text or "").strip()
        try:
            shares = int(shrs_amt.replace(",", "")) if shrs_amt else 0
        except ValueError:
            shares = 0
        try:
            value = int((g.get("value") or "0").replace(",", ""))
        except ValueError:
            value = 0
        rows.append({
            "name": g.get("nameOfIssuer"),
            "cusip": g.get("cusip"),
            "value": value,  # ドル単位前提 (VALUE_UNIT)
            "shares": shares,
            "share_type": shrs_type or None,
            "put_call": g.get("putCall") or None,
        })
    return rows


def load_cusip_map() -> dict:
    if CUSIP_MAP.exists():
        try:
            return json.loads(CUSIP_MAP.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_cusip_map(m: dict) -> None:
    CUSIP_MAP.write_text(json.dumps(m, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                         encoding="utf-8")


def openfigi_lookup(cusips: list[str]) -> dict:
    """ID_CUSIP で OpenFIGI 照会。失敗時は空を返し ticker=null のままにする。"""
    out: dict = {}
    batch = [{"idType": "ID_CUSIP", "idValue": c} for c in cusips[:100]]
    if not batch:
        return out
    try:
        req = urllib.request.Request(
            OPENFIGI_URL,
            data=json.dumps(batch).encode("utf-8"),
            headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            results = json.loads(resp.read().decode("utf-8"))
        for c, r in zip([b["idValue"] for b in batch], results):
            try:
                d = (r.get("data") or [{}])[0]
                out[c] = d.get("ticker") or None
            except Exception:
                out[c] = None
    except Exception as exc:
        print(f"openfigi lookup failed: {exc}", file=sys.stderr)
    time.sleep(1.0)  # レート制限配慮
    return out


def resolve_tickers(rows: list[dict], cmap: dict, use_openfigi: bool) -> None:
    missing = sorted({r["cusip"] for r in rows if r.get("cusip") and r["cusip"] not in cmap})
    if missing and use_openfigi:
        for i in range(0, len(missing), 100):
            found = openfigi_lookup(missing[i:i + 100])
            for c in missing[i:i + 100]:
                cmap[c] = {"ticker": found.get(c)}
            time.sleep(REQUEST_INTERVAL_SEC)


def snapshot_for(rows: list[dict], cmap: dict) -> dict:
    holdings: dict = {}
    options: list[dict] = []
    for r in rows:
        cusip = r.get("cusip") or ""
        item = {
            "name": r.get("name"),
            "cusip": cusip,
            "ticker": (cmap.get(cusip) or {}).get("ticker"),
            "value": r.get("value", 0),
            "shares": r.get("shares", 0),
            "share_type": r.get("share_type"),
            "put_call": r.get("put_call"),
        }
        if r.get("put_call"):
            options.append(item)
        else:
            # 同一 CUSIP 複数行は合算
            if cusip in holdings:
                holdings[cusip]["value"] += item["value"]
                holdings[cusip]["shares"] += item["shares"]
            else:
                holdings[cusip] = item
    return {"holdings": holdings, "options": options}


def diff_holdings(prev: dict, cur: dict) -> dict:
    new, exited, added, reduced, unchanged = [], [], [], [], []
    for cusip, c in cur.items():
        p = prev.get(cusip)
        if p is None:
            new.append(cusip)
        elif c["shares"] > p["shares"]:
            added.append(cusip)
        elif c["shares"] < p["shares"]:
            reduced.append(cusip)
        else:
            unchanged.append(cusip)
    for cusip in prev:
        if cusip not in cur:
            exited.append(cusip)
    return {"new": new, "exit": exited, "add": added, "reduce": reduced,
            "unchanged": unchanged}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-network", action="store_true")
    ap.add_argument("--openfigi", action="store_true")
    args = ap.parse_args()

    funds = parse_watchlist(WATCHLIST)
    cmap = load_cusip_map()
    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    FUNDS_OUT.mkdir(parents=True, exist_ok=True)

    for fund in funds:
        cik = fund.get("cik")
        slug = fund.get("slug")
        if not cik:
            print(f"skip (cik unverified): {fund.get('name')}", file=sys.stderr)
            continue
        cik = str(cik)
        filing = None
        rows: list[dict] = []
        if not args.no_network:
            try:
                filing = latest_13f_filing(cik)
            except Exception as exc:
                print(f"error submissions {fund.get('name')}: {exc}", file=sys.stderr)
                continue
            if not filing:
                print(f"no 13F-HR found: {fund.get('name')}", file=sys.stderr)
                continue
            try:
                base = filing_dir_url(cik, filing["accession"])
                index = fetch_text(base + filing["accession"] + "-index.htm")
                time.sleep(REQUEST_INTERVAL_SEC)
                urls = find_infotable_urls(index, base)
                for u in urls:
                    try:
                        txt = fetch_text(u)
                    except Exception:
                        continue
                    time.sleep(REQUEST_INTERVAL_SEC)
                    if "infoTable" not in txt:
                        continue  # primary 文書など明細でない XML を除外
                    rows = parse_infotable(txt)
                    if rows:
                        break
                if not rows:
                    print(f"no infoTable parsed: {fund.get('name')}", file=sys.stderr)
                    continue
            except Exception as exc:
                print(f"error fetching 13F {fund.get('name')}: {exc}", file=sys.stderr)
                continue
            resolve_tickers(rows, cmap, args.openfigi)
            snap = snapshot_for(rows, cmap)
            snap_doc = {
                "fund": fund.get("name"), "slug": slug, "cik": cik,
                "period": filing["period"], "filed_at": filing["filed_at"],
                "form": filing["form"], "accession_number": filing["accession"],
                "edgar_url": base + filing["accession"] + "-index.htm",
                "value_unit": VALUE_UNIT,
                "total_value": sum(h["value"] for h in snap["holdings"].values()),
                "holdings": snap["holdings"], "options": snap["options"],
                "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            if filing["period"]:
                (SNAP_DIR / f"{cik}_{filing['period'].replace('-', '')}.json").write_text(
                    json.dumps(snap_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        # 差分: 当期スナップショットと直前期を比較
        snaps = sorted(SNAP_DIR.glob(f"{cik}_*.json"))
        if not snaps:
            continue
        cur_doc = json.loads(snaps[-1].read_text(encoding="utf-8"))
        prev_doc = json.loads(snaps[-2].read_text(encoding="utf-8")) if len(snaps) >= 2 else None
        cur_h = cur_doc.get("holdings", {})
        prev_h = prev_doc.get("holdings", {}) if prev_doc else {}
        d = diff_holdings(prev_h, cur_h)

        def pick(keys):
            arr = []
            for k in keys:
                h = (cur_h if k in cur_h else prev_h).get(k, {})
                arr.append({"cusip": k, "ticker": h.get("ticker"),
                            "name": h.get("name"), "value": h.get("value", 0),
                            "shares": h.get("shares", 0),
                            "prev_shares": prev_h.get(k, {}).get("shares") if prev_doc else None})
            arr.sort(key=lambda x: x["value"] or 0, reverse=True)
            return arr

        top = sorted(cur_h.values(), key=lambda x: x["value"] or 0, reverse=True)[:20]
        fund_doc = {
            "fund": fund.get("name"), "slug": slug, "cik": cik,
            "period": cur_doc.get("period"), "filed_at": cur_doc.get("filed_at"),
            "form": cur_doc.get("form"), "accession_number": cur_doc.get("accession_number"),
            "edgar_url": cur_doc.get("edgar_url"), "value_unit": cur_doc.get("value_unit"),
            "total_value": cur_doc.get("total_value"),
            "prev_period": prev_doc.get("period") if prev_doc else None,
            "top_holdings": top,
            "changes": {k: pick(v) for k, v in d.items() if k in ("new", "exit", "add", "reduce")},
            "options_count": len(cur_doc.get("options", [])),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        (FUNDS_OUT / f"{slug}.json").write_text(
            json.dumps(fund_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"ok {slug}: period={cur_doc.get('period')} holdings={len(cur_h)} "
              f"new={len(d['new'])} add={len(d['add'])} reduce={len(d['reduce'])} exit={len(d['exit'])}")

    save_cusip_map(cmap)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
