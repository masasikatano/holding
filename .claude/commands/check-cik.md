# CIK 確認

`scripts/watchlist.yaml` にファンドを追加・修正するときの手順。

1. SEC EDGAR の会社検索で正式な filer 名を検索する。
2. 13F-HR または SC 13D の提出者としての CIK であることを実際の提出ページで確認する。
3. 確認できたら `cik` に記入する。未確認は `null` のままにし、推測で埋めない。
4. `python3 scripts/fetch_edgar.py` を実行し、`docs/data/latest_13d.json` に反映されることを確認する。
