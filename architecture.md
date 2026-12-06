# architecture.md — 仕様

## 目的

S&P 500 構成銘柄のスイングトレード（数日〜数ヶ月）において、米国の有力ファンドの保有開示（Form 13F、Schedule 13D / 13G）を「どのセクター・銘柄に機関投資家の資金が集まっているか」の確認材料として整理し、静的 Web ページで表示する。

13F はエントリーの合図には使わない。13D（特にアクティビスト）はカタリストとして扱う。

## 対象ファンド（watchlist）

類型は3つに分ける。CIK は `scripts/watchlist.yaml` で管理し、SEC EDGAR で確認できた値だけを記入する（未確認は `cik: null` のままにし、推測で埋めない）。

1. アクティビスト: Elliott Investment Management、Pershing Square Capital Management、Starboard Value、Third Point
2. タイガー・カブス系（グロース・モメンタム）: Coatue Management、Tiger Global Management、Viking Global Investors、Lone Pine Capital
3. イベント / マクロ系: Duquesne Family Office（Druckenmiller）、Appaloosa Management、Point72 Asset Management

## データソース

- SEC EDGAR のみを一次情報とする（無料、API キー不要）。
- 取得時は User-Agent を宣言し、10 req/sec 以下に抑える。
- 使うエンドポイント:
  - `https://data.sec.gov/submissions/CIK##########.json`（提出一覧）
  - 13F Information Table XML（Phase 2）
- 二次情報サイト（WhaleWisdom、Fintel 等）は正本にしない。

## 更新

| 系統 | 頻度 | 内容 |
|---|---|---|
| 13D / 13G | 平日1日1回（Oracle Cloud VM の cron） | watchlist ファンドの `SC 13D`, `SC 13D/A`, `SC 13G`, `SC 13G/A` 新規提出 |
| 13F | 四半期（2・5・8・11月中旬）+ 週1回確認 | 保有明細の取得、前期スナップショットとの差分（New / Add / Reduce / Exit） |

更新はリポジトリ直下の `run_update.sh` を Oracle Cloud VM の cron で実行する。
想定 cron 行: `0 12 * * 2-6 ~/holding/run_update.sh >> ~/holding/update.log 2>&1`
（火〜土 12:00 UTC = 21:00 JST。米国東部朝7時時点で前営業日分の提出が出揃う。dsbd の 6:30 と重ねない）。
`.github/workflows/` は使わない。変更があったときだけ commit する。変更なしの日は無言で終わる。

### VM 側の初回設定

1. `git clone` で `~/holding` を作成し、`chmod +x run_update.sh`。
2. push 認証を用意する（SSH 鍵かトークン付き URL。dsbd 等と同じ方式）。
3. cron に追加し、手動で `~/holding/run_update.sh` を1回実行して `update.log` と Pages 反映を確認する。

### 辞書の運用（手元育成・VM では更新しない）

- `scripts/cusip_map.json` と `scripts/sp500_gics.json` は手元で育てて push する。
- `run_update.sh` は `git add` 対象に含めない。VM 側で `fetch_13f.py` が辞書を更新しても、次の `reset --hard` で破棄される。
- 新規 CUSIP（未分類の増加）が出たら手元で OpenFIGI・SEC 照合して辞書に追記し、コンセンサスを再生成して push する。

## JSON スキーマ（docs/data/）

### latest_13d.json

```json
{
  "generated_at": "ISO 8601",
  "items": [
    {
      "filed_at": "YYYY-MM-DD",
      "fund": "ファンド表示名",
      "fund_slug": "watchlist の slug",
      "form": "SC 13D | SC 13D/A | SC 13G | SC 13G/A",
      "subject_company": "対象会社名（完全提出物 .txt の SEC ヘッダ SUBJECT COMPANY より）",
      "subject_cik": "対象会社の CIK（同ヘッダより。取れなければ null）",
      "percent_of_class": "保有比率の数値（表紙 Row (11)「Percent of Class」行のみ。取れなければ null）",
      "accession_number": "提出番号",
      "edgar_url": "提出へのリンク"
    }
  ]
}
```

注: 対象会社名・CIK は完全提出物 .txt の SEC ヘッダ SUBJECT COMPANY セクションから取得する（本文 HTML の表パースより優先）。保有比率は Schedule 13D/13G 表紙の「Percent of Class Represented by Amount in Row (11)」相当の行からのみ取り、書式ゆれで確実に取れない提出は null のままにする。13F に空売りは含まれない前提を集計・表示に反映し、Put / Call は現物と分離する。

### funds.json

watchlist の写し + ファンド別最終更新日時。表示側のファンドカード生成に使う。

### consensus.json（Phase 3: scripts/build_consensus.py が生成）

```json
{
  "generated_at": "ISO 8601",
  "period": "YYYY-MM-DD（対象四半期、なければ null）",
  "items": [
    {
      "cusip": "CUSIP",
      "ticker": "ティッカー（未解決は null）",
      "name": "nameOfIssuer",
      "sector": "GICS セクター名（不明は「未分類」）",
      "fund_count": 2,
      "funds": ["ファンド表示名"],
      "total_value": 0,
      "value_increase": 0,
      "period": "YYYY-MM-DD"
    }
  ]
}
```

同一四半期に2つ以上の対象ファンドが New / Add した銘柄の一覧。CUSIP → ティッカー解決が前提。
並び順: ファンド数 desc → 金額増加 desc。
注: Add の金額増加は当期保有全額で合算する（前期金額の近似をしない）。

### sector_flow.json（Phase 3: scripts/build_consensus.py が生成）

```json
{
  "generated_at": "ISO 8601",
  "period": "YYYY-MM-DD（対象四半期、なければ null）",
  "items": [
    {
      "sector": "セクター名（不明は「未分類」として金額を開示）",
      "total_value": 0,
      "change_value": "前期比増減額（未算出は null）",
      "change_rate": "前期比増減率（未算出は null）",
      "buying_funds": ["New/Add したファンド表示名"],
      "buying_fund_count": 0
    }
  ],
  "gics_source": "scripts/sp500_gics.json（無ければ null）",
  "unclassified_value": 0,
  "unclassified_ratio": "未分類の金額割合（合計 0 のとき null）"
}
```

セクター分類は `scripts/sp500_gics.json`（`{ticker: sector}`、取得元と取得日を完了報告に明記）の GICS 分類を使う。
同ファイルが無い場合は全て「未分類」として金額を開示し、黙って除外しない。

ticker 解決の順序: 13F の CUSIP → `scripts/cusip_map.json`（OpenFIGI 照会、米国上場を優先選択）→ 未解決分は SEC company_tickers.json の社名照合。
セクター解決の順序: S&P 500 構成銘柄は Wikipedia 一覧の GICS、その他は SEC submissions の SIC からの読み替え。
それでも「未分類」が残るのは以下のいずれかであり、欠落ではなく対象外である。金額は開示したまま除外しない。
- 外国株（CINS: 先頭 N・G・L など、OpenFIGI・SEC いずれにも米国 ticker が無いもの）
- ETF（EWY・EWZ など。株式 GICS の対象外）
- 転換社債・新株予約権付社債（ticker 欄に `GOOGL 6.25 05/15/29` のような債券表記が入る）
- 端株・ワラント等の特殊コード（`ROKU*`、`TIC` など）

### docs/data/funds/\<slug\>.json（Phase 2: scripts/fetch_13f.py が生成）

```json
{
  "fund": "ファンド表示名",
  "slug": "watchlist の slug",
  "cik": "CIK",
  "period": "YYYY-MM-DD（保有時点 period of report）",
  "filed_at": "YYYY-MM-DD（公開日 filed date）",
  "form": "13F-HR | 13F-HR/A",
  "accession_number": "提出番号",
  "edgar_url": "提出へのリンク",
  "value_unit": "USD（13F-HR の <value> はドル単位前提）",
  "total_value": 0,
  "prev_period": "YYYY-MM-DD（前期スナップショット、なければ null）",
  "top_holdings": [{"cusip": "...", "ticker": "…|null", "name": "…", "value": 0, "shares": 0}],
  "changes": {"new": [...], "exit": [...], "add": [...], "reduce": [...]},
  "options_count": 0,
  "generated_at": "ISO 8601"
}
```

保有時点（period）と公開日（filed_at）を必ず併記する。Put / Call 行は現物集計から除外し件数のみ保持する。

### data/snapshots/（Phase 2: Pages 配信対象外）

`data/snapshots/<cik>_<YYYYMMDD>.json` に四半期ごとの 13F 明細スナップショット（holdings + options）を蓄積する。
差分は CUSIP 単位で判定する（前期なし→New、前期あり・当期なし→Exit、株数増減→Add / Reduce）。
CUSIP → ティッカー解決表は `scripts/cusip_map.json` に蓄積し、未解決分のみ OpenFIGI 無料 API（キーなし）で補い必ずキャッシュする。解決できない CUSIP は `ticker: null` のまま名称で表示する。

## CUSIP 問題

13F 明細はティッカーではなく CUSIP で記載される。対策:

- 対象を S&P 500 構成銘柄に絞る
- `scripts/cusip_map.json` に解決済み対応を蓄積する
- 未解決分のみ OpenFIGI 無料 API で補う

全上場銘柄の完全対応は目指さない。

## 集計ルール

- Put / Call は現物と分離して集計する
- 金額は 13F 記載の value（千ドル単位の提出があるため単位を提出ごとに確認する）
- 差分判定: 前期に無く当期にある = New、前期にあり当期に無い = Exit、株数の増減で Add / Reduce
- ページには保有時点（period of report）と公開日（filed date）を必ず併記する

## 表示（docs/index.html）

1枚ページ、上から: 13D フィード / コンセンサス / セクターフロー / ファンド別カード。
データが空のセクションは「データなし（理由）」を明示し、サンプルデータを実データのように見せない。サンプルで見た目を確認する段階では、その旨をページ上部に表示する。

## 非目標

- リアルタイム株価、チャート、エントリーシグナルの生成
- 空売り残高の推定
- 投資助言
