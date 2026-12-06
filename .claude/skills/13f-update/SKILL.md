# 13f-update スキル（リポジトリ内正本）

このリポジトリの保守作業を行うときの手順。正本は `architecture.md` の「仕様」であり、矛盾する場合は architecture.md が優先する。

## watchlist へのファンド追加 / CIK 確定

1. SEC EDGAR の会社検索（https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany）で正式な filer 名を検索する。
2. 13F-HR または SC 13D の提出者としての CIK であることを、実際の提出ページで確認する（同名の別法人・ファンド単体・個人の CIK と取り違えない）。
3. 確認できたら `scripts/watchlist.yaml` の `cik` に記入する。確認できない場合は `null` のままにし、推測で埋めない。
4. `python3 scripts/fetch_edgar.py` を実行し、そのファンドの提出が `docs/data/latest_13d.json` に出ることを確認する。

## 日次更新の確認

- Oracle Cloud VM の cron が `0 21 * * 2-6 ~/holding/run_update.sh >> ~/holding/update.log 2>&1` で走る。失敗時は VM の `~/holding/update.log` で、EDGAR 側のエラーか watchlist の問題かを切り分ける。
- 変更なしの日は commit されないのが正常。

## 異常時の扱い

- EDGAR が 403 / 429 を返す場合は User-Agent とリクエスト間隔を確認し、間隔を広げる。連続リトライで押し切らない。
- 1ファンドの取得失敗で全体を止めない（スクリプト側で継続する設計）。失敗したファンド名はログに残る。
- JSON スキーマを変える場合は architecture.md を先に更新し、表示側（docs/index.html）を同じ commit で直す。

## 13F（Phase 2 以降）

- Information Table XML の CUSIP は `scripts/cusip_map.json` で解決する。未解決分を推測で埋めない。
- Put / Call は現物と分離して集計する。
- 前期スナップショットとの差分で New / Add / Reduce / Exit を判定する。
