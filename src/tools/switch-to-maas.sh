#!/usr/bin/env bash
# 把出题/对话模型从阿里云百炼切到华为云 MaaS（OpenAI 兼容端点）
#
# 用法（在服务器上）：
#   bash switch-to-maas.sh <BASE_URL> <API_KEY> <MODEL_ID>
# 例：
#   bash switch-to-maas.sh https://xxxx.modelarts-maas.com/v1 sk-xxxx DeepSeek-V3
#
# 说明：
#   - 改两个 env：/opt/zhixue/mcp.env（出题、判分解释）与 /opt/zhixue-v3/v3.env（网关侧）
#   - 改前自动备份；改后重启 zhixue-mcp 与 zhixue-v3
#   - 只做配置替换，不动代码
set -euo pipefail

BASE_URL="${1:-}"
API_KEY="${2:-}"
MODEL_ID="${3:-}"

if [ -z "$BASE_URL" ] || [ -z "$API_KEY" ] || [ -z "$MODEL_ID" ]; then
  echo "用法: bash switch-to-maas.sh <BASE_URL> <API_KEY> <MODEL_ID>"
  echo "示例: bash switch-to-maas.sh https://xxx.modelarts-maas.com/v1 sk-xxx DeepSeek-V3"
  exit 1
fi

STAMP=$(date +%m%d-%H%M)
echo "== 0. 预检：直接用这三个值打一次 /chat/completions =="
CODE=$(curl -s -o /tmp/maas-probe.json -w "%{http_code}" --max-time 30 \
  -X POST "${BASE_URL%/}/chat/completions" \
  -H "Authorization: Bearer $API_KEY" \
  -H "Content-Type: application/json" \
  -d "{\"model\":\"$MODEL_ID\",\"messages\":[{\"role\":\"user\",\"content\":\"回复 ok\"}],\"max_tokens\":8}")
echo "HTTP $CODE"
head -c 300 /tmp/maas-probe.json 2>/dev/null; echo

if [ "$CODE" != "200" ]; then
  echo
  echo "✗ 预检失败，未改动任何配置。常见原因："
  echo "  401/403 → API Key 不对，或该 Key 没开通这个模型"
  echo "  404     → BASE_URL 少了 /v1，或模型 ID 写错"
  echo "  400     → 模型 ID 不在该区域可用列表里"
  exit 1
fi

echo
echo "== 1. 备份并写入配置 =="
for ENV in /opt/zhixue/mcp.env /opt/zhixue-v3/v3.env; do
  [ -f "$ENV" ] || { echo "跳过（不存在）：$ENV"; continue; }
  cp "$ENV" "$ENV.bak-maas-$STAMP"

  # 有则替换，无则追加
  set_kv() {
    local key="$1" value="$2" file="$3"
    if grep -q "^${key}=" "$file"; then
      # 用 | 作分隔符，避免 URL 里的 / 出事
      sed -i "s|^${key}=.*|${key}=${value}|" "$file"
    else
      printf '%s=%s\n' "$key" "$value" >> "$file"
    fi
  }

  set_kv LLM_BASE_URL "$BASE_URL" "$ENV"
  set_kv LLM_API_KEY  "$API_KEY"  "$ENV"
  set_kv LLM_MODEL    "$MODEL_ID" "$ENV"
  # 显式清掉旧的百炼 Key，避免代码回退到它
  if grep -q '^DASHSCOPE_API_KEY=' "$ENV"; then
    sed -i 's|^DASHSCOPE_API_KEY=.*|DASHSCOPE_API_KEY=|' "$ENV"
  fi

  echo "  已写入：$ENV"
  grep -E '^(LLM_BASE_URL|LLM_MODEL|LLM_API_KEY)=' "$ENV" | sed 's|\(LLM_API_KEY=\).*|\1<已隐藏>|'
done

echo
echo "== 2. 重启服务 =="
systemctl restart zhixue-mcp
sleep 3
systemctl is-active zhixue-mcp
[ -f /opt/zhixue-v3/v3.env ] && systemctl restart zhixue-v3 && sleep 2 && systemctl is-active zhixue-v3

echo
echo "== 3. 通过 MCP 连测三次出题 =="
MCPKEY=$(grep '^MCP_API_KEY=' /opt/zhixue/mcp.env | cut -d= -f2)
PORT=$(systemctl cat zhixue-mcp | grep -o -- '--port [0-9]*' | awk '{print $2}' | head -1)
PORT=${PORT:-443}

for i in 1 2 3; do
  printf "第 %d 次: " "$i"
  curl -sk --max-time 150 -X POST "https://127.0.0.1:${PORT}/mcp" \
    -H "Content-Type: application/json" -H "X-API-Key: $MCPKEY" \
    -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"create_grounded_exercise","arguments":{"sessionRef":"sref-demo-0000000000000001","topic":"二叉树遍历","count":2}}}' \
    | grep -o '"ok": [a-z]*' | head -1
  echo
done

echo "完成。若三次都是 ok: true，模型已切到华为云 MaaS。"
echo "回滚：cp <env>.bak-maas-$STAMP <env> && systemctl restart zhixue-mcp zhixue-v3"
