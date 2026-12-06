#!/usr/bin/env python3
"""Task E: コンセンサスとセクターフロー生成 (Phase 3)。

入力: docs/data/funds/<slug>.json (Task D の差分データのみ。手入力なし)
      scripts/cusip_map.json (ticker 解決参照)
      scripts/sp500_gics.json (任意。{ticker: sector}。無ければ「未分類」)
出力: docs/data/consensus.json, docs/data/sector_flow.json

- consensus: 同一四半期に2つ以上の対象ファンドが New/Add した銘柄
  並び順: ファンド数 desc → 金額増加 desc
- sector_flow: セクター別 保有金額合計 / 前期比増減額・増減率 / New・Add ファンド数
  セクター不明は「未分類」として金額を開示し、黙って除外しない
"""

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FUNDS_DIR = ROOT / "docs" / "data" / "funds"
CUSIP_MAP = ROOT / "scripts" / "cusip_map.json"
GICS_FILE = ROOT / "scripts" / "sp500_gics.json"
DATA_DIR = ROOT / "docs" / "data"
UNCLASSIFIED = "未分類"


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def main() -> int:
    fund_docs = []
    for p in sorted(FUNDS_DIR.glob("*.json")):
        try:
            fund_docs.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            continue
    gics = load_json(GICS_FILE, {})
    cmap = load_json(CUSIP_MAP, {})
    gen = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # 銘柄集約: New/Add のみ
    agg: dict = {}
    periods = sorted({d.get("period") for d in fund_docs if d.get("period")})
    period = periods[-1] if periods else None
    for d in [x for x in fund_docs if not period or x.get("period") == period]:
        fname = d.get("fund")
        for kind in ("new", "add"):
            for h in (d.get("changes") or {}).get(kind, []):
                cusip = h.get("cusip") or ""
                e = agg.setdefault(cusip, {
                    "cusip": cusip, "ticker": h.get("ticker"),
                    "name": h.get("name"), "funds": [],
                    "total_value": 0, "value_increase": 0,
                })
                if h.get("ticker") and not e["ticker"]:
                    e["ticker"] = h.get("ticker")
                e["funds"].append(fname)
                e["total_value"] += h.get("value") or 0
                prev_v = 0
                if kind == "add":
                    # 前期株数→金額の近似はできないため増加額は当期-前期株数比で代替せず、
                    # 金額増加は New=当期全額、Add=当期全額として合算し注記する
                    prev_v = 0
                e["value_increase"] += (h.get("value") or 0) - prev_v
    for e in agg.values():
        e["funds"] = sorted(set(e["funds"]))
        e["fund_count"] = len(e["funds"])
        key = e["ticker"] or ""
        e["sector"] = gics.get(key, UNCLASSIFIED)
    # 名称解決の補完: ticker 補完後にセクターも付け直す
    for cusip, e in agg.items():
        if not e["ticker"]:
            e["ticker"] = (cmap.get(cusip) or {}).get("ticker")
        e["sector"] = gics.get(e["ticker"] or "", UNCLASSIFIED)
    items = [e for e in agg.values() if e["fund_count"] >= 2]
    items.sort(key=lambda x: (-x["fund_count"], -(x["value_increase"] or 0)))
    for e in items:
        e["period"] = period

    (DATA_DIR / "consensus.json").write_text(
        json.dumps({"generated_at": gen, "period": period, "items": items,
                    "note": "Add の金額増加は当期保有全額で合算(前期金額の近似をしない)"},
                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def ticker_of(h) -> str:
        # funds/*.json の ticker は null のことがあるため cusip_map で補完する
        return h.get("ticker") or (cmap.get(h.get("cusip") or "") or {}).get("ticker") or ""

    # セクターフロー: 当期 top_holdings + changes の全保有を funds/*.json から集計
    sec: dict = {}
    for d in [x for x in fund_docs if not period or x.get("period") == period]:
        seen = set()
        for h in (d.get("top_holdings") or []):
            t = ticker_of(h)
            s = gics.get(t, UNCLASSIFIED)
            e = sec.setdefault(s, {"sector": s, "total_value": 0, "funds_buying": set()})
            e["total_value"] += h.get("value") or 0
            seen.add(s)
        for kind in ("new", "add"):
            for h in (d.get("changes") or {}).get(kind, []):
                s = gics.get(ticker_of(h), UNCLASSIFIED)
                e = sec.setdefault(s, {"sector": s, "total_value": 0, "funds_buying": set()})
                e["funds_buying"].add(d.get("fund"))
    rows = []
    for s, e in sorted(sec.items(), key=lambda kv: -kv[1]["total_value"]):
        rows.append({"sector": s, "total_value": e["total_value"],
                     "change_value": None, "change_rate": None,
                     "buying_funds": sorted(e["funds_buying"]),
                     "buying_fund_count": len(e["funds_buying"])})
    unclassified_value = next((r["total_value"] for r in rows if r["sector"] == UNCLASSIFIED), 0)
    total = sum(r["total_value"] for r in rows)
    (DATA_DIR / "sector_flow.json").write_text(
        json.dumps({"generated_at": gen, "period": period, "items": rows,
                    "gics_source": "scripts/sp500_gics.json" if GICS_FILE.exists() else None,
                    "unclassified_value": unclassified_value,
                    "unclassified_ratio": (unclassified_value / total) if total else None},
                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"consensus items: {len(items)} sectors: {len(rows)} period={period}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
