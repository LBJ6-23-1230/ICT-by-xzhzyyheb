#!/usr/bin/env bash
# 更新 AgentArts 运行时 Key（每次重新部署运行时，Key 都会变）
#
# 用法：
#   bash src/tools/update-runtime-key.sh <新Key>
#
# 做的事：
#   1. 备份三个 env
#   2. 写入 AGENTARTS_API_KEY
#   3. 重启网关（5001/5002 若存在）
#   4. 用新 Key 调一次运行时，确认 200
set -euo pipefail

NEW_KEY="${1:-}"
if [ -z "$NEW_KEY" ]; then
  echo "用法: bash update-runtime-key.sh <新Key>"
  exit 1
fi

STAMP=$(date +%m%d-%H%M)
for ENV in /opt/zhixue/gateway.env /opt/zhixue-v2/v2.env /opt/zhixue-v3/v3.env; do
  [ -f "$ENV" ] || { echo "跳过（不存在）：$ENV"; continue; }
  cp "$ENV" "$ENV.bak-key-$STAMP"
  if grep -q '^AGENTARTS_API_KEY=' "$ENV"; then
    sed -i "s|^AGENTARTS_API_KEY=.*|AGENTARTS_API_KEY=$NEW_KEY|" "$ENV"
  else
    printf 'AGENTARTS_API_KEY=%s\n' "$NEW_KEY" >> "$ENV"
  fi
  echo "✓ 已更新 $ENV"
done

echo "== 重启服务 =="
for SVC in zhixue-v2 zhixue-v3; do
  systemctl list-unit-files 2>/dev/null | grep -q "^${SVC}.service" && {
    systemctl restart "$SVC"; sleep 2
    printf '  %s: %s\n' "$SVC" "$(systemctl is-active "$SVC")"
  }
done

echo "== 用新 Key 验证运行时 =="
K=$(grep '^AGENTARTS_API_KEY=' /opt/zhixue-v3/v3.env 2>/dev/null | cut -d= -f2)
RT=$(grep '^AGENTARTS_RUNTIME_NAME=' /opt/zhixue-v3/v3.env 2>/dev/null | cut -d= -f2)
H=$(grep '^AGENTARTS_ENDPOINT=' /opt/zhixue-v3/v3.env 2>/dev/null | cut -d= -f2)

CODE=$(curl -sk -o /tmp/rt-probe.json -w "%{http_code}" --max-time 40 \
  -X POST "https://$H/runtimes/$RT/invocations" \
  -H "Authorization: Bearer $K" \
  -H "Content-Type: application/json" \
  -H "x-hw-agentarts-session-id: 0123456789abcdef0123456789abcdef" \
  -d '{"inputs":{"query":"hi"}}')
echo "  HTTP $CODE"
[ "$CODE" = "200" ] || { head -c 300 /tmp/rt-probe.json; echo; }

echo "== 网关侧状态 =="
for PORT in 5002 5001; do
  curl -s --max-time 10 "http://127.0.0.1:$PORT/api/v2/agent/runtime" 2>/dev/null \
    | python3 -c "
import sys,json
try:
    d=json.load(sys.stdin)
    print('  :$PORT ready=',d.get('ready'),' mode=',d.get('mode'),' missing=',d.get('missing'))
except Exception:
    print('  :$PORT <无响应>')
" || echo "  :$PORT <无响应>"
done

echo "完成。回滚：cp <env>.bak-key-$STAMP <env> && systemctl restart zhixue-v3"
