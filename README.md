# holding — 米国ファンド保有開示トラッカー

S&P 500 のスイングトレードの材料として、米国の有力ファンドによる保有開示を SEC EDGAR から収集し、分析・表示する静的サイトです。

- **Schedule 13D / 13G**（5%超保有の開示、提出期限5営業日）: 鮮度が高いため日次で追跡
- **Form 13F**（四半期開示、期末から最大45日遅れ）: エントリーの合図ではなく、セクター・テーマと複数ファンドのコンセンサスの確認に使用

公開ページ: GitHub Pages（`docs/` を配信、設定後に https://masasikatano.github.io/holding/ ）

## 構成

| パス | 役割 |
|---|---|
| `docs/index.html` | 表示側。ビルドなしの静的 HTML/JS、`docs/data/*.json` を読むだけ |
| `docs/data/` | 収集スクリプトが生成する JSON（手で編集しない） |
| `scripts/watchlist.yaml` | 対象ファンドの一覧（CIK は EDGAR で確認できたものだけ記入する） |
| `scripts/fetch_edgar.py` | SEC EDGAR 収集・差分計算（標準ライブラリのみ） |
| `run_update.sh` | 日次更新（Oracle Cloud VM の cron から実行。dsbd と同じ形式） |
| `architecture.md` | 仕様の正本 |

## ローカルで確認する

ビルド不要の静的サイトです。docs直下で以下を実行し、ブラウザで http://localhost:8000/ を開きます。

```bash
cd docs/
python3 -m http.server 8000
```

## 注意

- 13F には空売りポジションは記載されません。現物ロングのみです。
- 13F の Put / Call は現物と分離して集計します（両建てを強気買いと誤読しないため）。
- 13F は保有時点（四半期末）と公開日に最大45日の差があります。ページ上でも両日付を併記します。
- 本サイトは情報整理のためのもので、投資助言ではありません。

## 開発フェーズ

- Phase 1: watchlist 11ファンドの CIK 確定 + 13D フィード
- Phase 2: 13F 取得・前期差分・ファンド別ページ
- Phase 3: コンセンサス集計とセクターフロー
