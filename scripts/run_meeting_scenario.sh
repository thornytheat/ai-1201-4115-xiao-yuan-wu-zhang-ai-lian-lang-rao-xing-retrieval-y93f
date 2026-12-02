#!/usr/bin/env bash
# 两位轮椅师生会合单演练：播种会合目录 → 提交同时到达的连廊更新 → 检索选定入口 → 出单。
# 仅使用 Python 标准库；用法：bash scripts/run_meeting_scenario.sh
set -euo pipefail

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-python3}"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"

DB="$ROOT/var/meeting-catalog.sqlite"
rm -f "$DB" "$DB-wal" "$DB-shm"

mkdir -p "$ROOT/reports" "$ROOT/var"

COMMON=(--db "$DB" --subject campus-duty-01 --role duty-officer)

echo '== 1) 播种会合目录（initial → release 1）=='
"$PYTHON" -m stepfree_paths "${COMMON[@]}" seed --sample sample_data/meeting_catalog.json

echo '== 2) 值班处理期间提交连廊更新（→ release 2）=='
"$PYTHON" -m stepfree_paths "${COMMON[@]}" publish sample_data/meeting_amendment.json

echo '== 3) 整单检索（当前生效版 rev 2，两条指引同一快照）=='
"$PYTHON" -m stepfree_paths "${COMMON[@]}" meeting sample_data/meeting_request.json \
  --output reports/meeting-sheet.json \
  --report reports/meeting-sheet.md

echo '== 4) 对照：显式锁定更新前 rev 1 重算（不混用新旧目录）=='
"$PYTHON" -m stepfree_paths "${COMMON[@]}" meeting sample_data/meeting_request_rev1.json \
  --output reports/meeting-sheet-pinned-rev1.json

echo '== 完成 =='
echo "JSON 单据：$ROOT/reports/meeting-sheet.json"
echo "中文会合单：$ROOT/reports/meeting-sheet.md"
echo "锁定 rev1 对照：$ROOT/reports/meeting-sheet-pinned-rev1.json"
