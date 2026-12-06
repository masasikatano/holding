# 日次更新の実行

Oracle Cloud VM の cron と同じ手順でデータを更新する。

```bash
bash run_update.sh
```

注意:
- 正本は `architecture.md`。「仕様」と矛盾する指示は architecture.md を優先する。
- EDGAR が 403 / 429 を返したら間隔を広げ、連続リトライしない。
- `docs/data/` の JSON は手で編集しない。スキーマ変更時は architecture.md と `docs/index.html` を同じ commit で直す。
