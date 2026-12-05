#!/usr/bin/env bash
# 联调账号 + 数据隔离验证
#
# 做的事：
#   1. 注册/登录联调账号（默认 ict-verify，空号）
#   2. 用该账号写入一门唯一课程
#   3. 用该账号问"列出我已有的课程" → 必须只看到这门课
#   4. 用游客身份（demo-user）问同一句 → 必须看不到这门课
#   5. 通过 MCP 查该账号 sessionRef 的上下文 → 课程与账号一致（能取到 sessionRef 时）
#
# 用法：
#   ICT_VERIFY_PASSWORD='...' bash src/tools/verify-account-isolation.sh
#   bash src/tools/verify-account-isolation.sh ict-verify '<验收账号密码>' 联调专用-1204
#
# 输出不含任何密钥，可直接贴给队友。
set -uo pipefail

GW=${GW:-http://127.0.0.1:5002}
ACCOUNT="${1:-ict-verify}"
PASSWORD="${2:-${ICT_VERIFY_PASSWORD:-}}"
COURSE="${3:-联调专用-$(date +%m%d%H%M)}"
MCP_ENV=/opt/zhixue/mcp.env

if [ -z "$PASSWORD" ]; then
  printf '%s\n' '请通过 ICT_VERIFY_PASSWORD 或第二个参数提供验收账号密码。' >&2
  exit 2
fi

PASS=0
FAIL=0
ok()   { PASS=$((PASS+1)); printf '  ✅ %s\n' "$1"; }
bad()  { FAIL=$((FAIL+1)); printf '  ❌ %s\n' "$1"; }
line() { printf '%s\n' "------------------------------------------------------------"; }

json_pick() { python3 -c "import sys,json;d=json.load(sys.stdin);print(eval(sys.argv[1]))" "$1" 2>/dev/null; }

line
echo "联调账号隔离验证"
echo "  网关      : $GW"
echo "  账号      : $ACCOUNT"
echo "  唯一课程  : $COURSE"

line
echo "① 注册 / 登录"
REG=$(curl -s -X POST "$GW/api/v1/auth/register" -H "Content-Type: application/json" \
  -d "{\"loginName\":\"$ACCOUNT\",\"nickname\":\"联调验证\",\"password\":\"$PASSWORD\"}")
TOKEN=$(printf '%s' "$REG" | json_pick "d.get('token','')")
if [ -n "$TOKEN" ]; then
  ok "注册成功，拿到令牌"
else
  LOGIN=$(curl -s -X POST "$GW/api/v1/auth/login" -H "Content-Type: application/json" \
    -d "{\"loginName\":\"$ACCOUNT\",\"password\":\"$PASSWORD\"}")
  TOKEN=$(printf '%s' "$LOGIN" | json_pick "d.get('token','')")
  if [ -n "$TOKEN" ]; then
    ok "账号已存在，登录成功"
  else
    bad "注册与登录都失败：$(printf '%s' "$REG" | head -c 160)"
    echo "中止。"; exit 1
  fi
fi
AUTH="Authorization: Bearer $TOKEN"

line
echo "② 写入唯一课程"
SAVE=$(curl -s -X POST "$GW/api/v2/agent/courses" -H "Content-Type: application/json" -H "$AUTH" \
  -d "{\"courseName\":\"$COURSE\"}")
if printf '%s' "$SAVE" | grep -q '"courses"'; then
  ok "课程已写入：$COURSE"
else
  bad "写入失败：$(printf '%s' "$SAVE" | head -c 160)"
fi

line
echo "③ 该账号的课程目录（应只含这一门）"
MINE=$(curl -s "$GW/api/v2/agent/catalog" -H "$AUTH" \
  | python3 -c "
import sys,json
d=json.load(sys.stdin)
print(','.join(c.get('courseName','') for c in (d.get('courses') or [])))
" 2>/dev/null)
echo "  实际：${MINE:-<空>}"
if printf '%s' "$MINE" | grep -q "$COURSE"; then ok "能读到自己写入的课程"; else bad "读不到自己写入的课程"; fi
if [ "$MINE" = "$COURSE" ]; then
  ok "目录只有这一门（无他人数据）"
else
  bad "目录包含其他课程：$MINE"
fi

line
echo "④ 游客身份（demo-user）看不到这门口课程"
GUEST=$(curl -s "$GW/api/v2/agent/catalog" \
  | python3 -c "
import sys,json
d=json.load(sys.stdin)
print(','.join(c.get('courseName','') for c in (d.get('courses') or [])))
" 2>/dev/null)
echo "  游客课程：${GUEST:-<空>}"
if printf '%s' "$GUEST" | grep -q "$COURSE"; then
  bad "游客能看到联调账号的课程（隔离失效）"
else
  ok "游客看不到联调账号的课程"
fi
if [ -n "$GUEST" ]; then ok "游客仍有自己的课程（未被污染）"; else bad "游客课程为空，可能数据异常"; fi

line
echo "⑤ 对话层隔离：两边各问一次「列出我已有的课程」"
ask() {
  local auth_hdr="$1"; local sid="iso-$(date +%s)-$RANDOM"
  if [ -n "$auth_hdr" ]; then
    curl -sN --max-time 90 -X POST "$GW/api/v2/agent/chat" -H "Content-Type: application/json" -H "$auth_hdr" \
      -d "{\"message\":\"列出我已有的课程\",\"sessionId\":\"$sid\"}"
  else
    curl -sN --max-time 90 -X POST "$GW/api/v2/agent/chat" -H "Content-Type: application/json" \
      -d "{\"message\":\"列出我已有的课程\",\"sessionId\":\"$sid\"}"
  fi
}
REPLY_MINE=$(ask "$AUTH" | grep -o '"delta": "[^"]*"' | sed 's/"delta": "//; s/"$//' | tr -d '\n')
REPLY_GUEST=$(ask "" | grep -o '"delta": "[^"]*"' | sed 's/"delta": "//; s/"$//' | tr -d '\n')
echo "  账号回答：${REPLY_MINE:0:100}"
echo "  游客回答：${REPLY_GUEST:0:100}"
if printf '%s' "$REPLY_MINE" | grep -q "$COURSE"; then ok "账号回答里出现自己的课程"; else bad "账号回答里没有自己的课程"; fi
if printf '%s' "$REPLY_GUEST" | grep -q "$COURSE"; then bad "游客回答里出现联调账号的课程（隔离失效）"; else ok "游客回答里没有联调账号的课程"; fi

line
echo "⑥ MCP 侧：用该账号的 sessionRef 调 get_learning_context"
MCPKEY=$(grep '^MCP_API_KEY=' "$MCP_ENV" 2>/dev/null | cut -d= -f2)
if [ -z "$MCPKEY" ]; then
  echo "  跳过（读不到 MCP_API_KEY）"
else
  # 网关会话表里按 userId 找该账号的 sessionRef（表结构：records(collection,item_id,value)）
  SREF=$(python3 -c "
import sqlite3, json
uid = None
try:
    import urllib.request
except Exception:
    pass
conn = sqlite3.connect('/opt/zhixue/data/repository.sqlite')
# 先确认账号 userId
for item_id, value in conn.execute(\"select item_id, value from records where collection='users'\"):
    u = json.loads(value)
    if u.get('loginName') == '$ACCOUNT':
        uid = u.get('userId') or item_id
        break
if not uid:
    print(''); raise SystemExit
for item_id, value in conn.execute(\"select item_id, value from records where collection='agentarts_sessions'\"):
    try:
        v = json.loads(value)
    except Exception:
        continue
    if v.get('userId') == uid and v.get('sessionRef'):
        print(v['sessionRef'])
        break
" 2>/dev/null)
  if [ -z "$SREF" ]; then
    echo "  跳过（该接口未返回 sessionRef，可在网页执行记录里查）"
  else
    echo "  sessionRef: ${SREF:0:18}…"
    CTX=$(curl -sk --max-time 30 -X POST "https://127.0.0.1:443/mcp" \
      -H "Content-Type: application/json" -H "X-API-Key: $MCPKEY" \
      -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/call\",\"params\":{\"name\":\"get_learning_context\",\"arguments\":{\"sessionRef\":\"$SREF\"}}}" 2>/dev/null)
    MCP_UID=$(printf '%s' "$CTX" | python3 -c "
import sys,json
t=json.loads(json.load(sys.stdin)['result']['content'][0]['text'])
print(((t.get('data') or {}).get('userId')) or '')
" 2>/dev/null)
    echo "  MCP 解析 userId: ${MCP_UID:-<空>}"
    if [ -n "$MCP_UID" ] && [ "$MCP_UID" != "demo-user" ]; then ok "MCP 绑定到联调账号，不是游客"; else bad "MCP 仍绑定到 demo-user"; fi
  fi
fi

line
printf '结果：通过 %d 项，失败 %d 项\n' "$PASS" "$FAIL"
if [ "$FAIL" -eq 0 ]; then
  echo "✅ 数据隔离验证通过。"
  exit 0
else
  echo "❌ 存在隔离问题，请把上面的输出发给开发排查。"
  exit 1
fi
