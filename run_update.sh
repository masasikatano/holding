#!/bin/bash
# holding 日次更新スクリプト（Oracle Cloud VM の cron から実行する）。
# dsbd リポジトリの run_update.sh と同じ形式。
set -e
cd "$(dirname "$0")"

git fetch origin && git reset --hard origin/main
python3 scripts/fetch_edgar.py --days 120
python3 scripts/fetch_13f.py
python3 scripts/build_consensus.py
git add docs/data/latest_13d.json docs/data/funds.json docs/data/consensus.json docs/data/sector_flow.json docs/data/funds data/snapshots

if git diff --cached --quiet; then
  echo "no changes"
  exit 0
fi

git -c user.name="oracle-cron" -c user.email="oracle-cron@localhost" commit -m "data: update 13D/13G feed [skip ci]"
git push origin main
