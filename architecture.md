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
想定 cron 行: `0 7 * * 2-6 ~/holding/run_update.sh >> ~/holding/update.log 2>&1`
（火〜土 07:00 JST。米国平日分の提出を翌朝 JST に回収する）。
`.github/workflows/` は使わない。変更があったときだけ commit する。変更なしの日は無言で終わる。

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

注: 13D の提出者名・対象会社・保有比率は提出書類本文側の情報であり、submissions API だけでは保有比率は取れない。Phase 1 では提出一覧までを出し、比率のパースは後続フェーズで本文 XML/HTML から行う。

### funds.json

watchlist の写し + ファンド別最終更新日時。表示側のファンドカード生成に使う。

### consensus.json（Phase 3）

同一四半期に2つ以上の対象ファンドが New / Add した銘柄の一覧。CUSIP → ティッカー解決が前提。

### sector_flow.json（Phase 3）

セクター別の保有金額と前期比。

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
