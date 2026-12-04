#!/usr/bin/env bash
# 云端联调验收：在服务器上跑，按《八、云端联调验收与交接》三条逐项自测。
# 输出**不含密钥**，可直接贴给队友。
#
# 用法：
#   bash src/tools/cloud-acceptance.sh            # 默认用演示账号
#   bash src/tools/cloud-acceptance.sh ict-verify # 指定联调账号名（仅用于日志展示）
set -uo pipefail

GW=http://127.0.0.1:5002
ENV_MCP=/opt/zhixue/mcp.env
ENV_GW=/opt/zhixue-v3/v3.env
ACCOUNT="${1:-demo-user}"

MCPKEY=$(grep '^MCP_API_KEY=' "$ENV_MCP" | cut -d= -f2)
MCP_PORT=$(systemctl cat zhixue-mcp 2>/dev/null | grep -o -- '--port [0-9]*' | awk '{print $2}' | head -1)
MCP_PORT=${MCP_PORT:-443}
MCP_URL="https://127.0.0.1:${MCP_PORT}/mcp"

line() { printf '%s\n' "------------------------------------------------------------"; }

line
echo "环境信息（不含密钥）"
echo "  工作台      : $GW/demo"
echo "  MCP 地址    : $MCP_URL"
echo "  MCP 端口    : $MCP_PORT"
echo "  数据库      : $(grep '^ZHIXUE_DB=' "$ENV_GW" | cut -d= -f2-)"
echo "  联调账号    : $ACCOUNT"
echo "  git 版本    : $(cd /opt/zhixue 2>/dev/null && git rev-parse --short HEAD 2>/dev/null || echo 'N/A')"

line
echo "① 后端 → AgentArts：发一轮对话，应收到完整回复"
RESP=$(curl -sN --max-time 120 -X POST "$GW/api/v2/agent/chat" \
  -H "Content-Type: application/json" \
  -d "{\"message\":\"列出我已有的课程\",\"sessionId\":\"accept-$(date +%s)\"}" 2>/dev/null)
RUN_ID=$(printf '%s' "$RESP" | grep -o '"runId": "[^"]*"' | head -1 | cut -d'"' -f4)
WF=$(printf '%s' "$RESP" | grep -o '"workflowName": "[^"]*"' | head -1 | cut -d'"' -f4)
DELTA=$(printf '%s' "$RESP" | grep -o '"delta": "[^"]*"' | head -1 | cut -d'"' -f4)
echo "  runId        : ${RUN_ID:-<空>}"
echo "  命中工作流   : ${WF:-<未分派>}"
echo "  首段回复     : ${DELTA:-<空>}"

line
echo "② MCP 工具：用演示 sessionRef 调 get_learning_context"
CTX=$(curl -sk --max-time 30 -X POST "$MCP_URL" \
  -H "Content-Type: application/json" -H "X-API-Key: $MCPKEY" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_learning_context","arguments":{"sessionRef":"sref-demo-0000000000000001"}}}' 2>/dev/null)
printf '%s' "$CTX" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    t = json.loads(d['result']['content'][0]['text'])
    data = t.get('data') or {}
    print('  ok           :', t.get('ok'))
    print('  userId       :', data.get('userId'))
    print('  课程         :', [c.get('courseName') for c in (data.get('courses') or [])][:5])
    print('  截止         :', [d.get('title') for d in (data.get('deadlines') or [])][:3])
except Exception as e:
    print('  解析失败     :', type(e).__name__, str(e)[:100])
"

line
echo "③ MCP 工具清单：应为 12 个"
cd /opt/zhixue && python3 -m zhixue_mcp.server --check 2>/dev/null | head -3

line
echo "④ 运行时配置（网关侧）"
curl -s "$GW/api/v2/agent/runtime" | python3 -c "
import sys, json
d = json.load(sys.stdin)
print('  mode         :', d.get('mode'))
print('  ready        :', d.get('ready'))
print('  missing      :', d.get('missing'))
print('  runtimeName  :', d.get('runtimeName'))
" 2>/dev/null || echo "  <读取失败>"

line
echo "完成。把以上输出（不含密钥）与平台「调试」截图一起发给队友。"
