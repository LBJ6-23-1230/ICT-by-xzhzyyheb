#!/usr/bin/env bash
# 用服务器上的独立验收账号检查网关、AgentArts 和 MCP。
# ICT_VERIFY_ACCOUNT 默认为 ict-verify，通过 ICT_VERIFY_PASSWORD 提供密码。
# MCP_API_KEY 可从同机 zhixue-mcp 服务的有效环境读取，其他部署可用 MCP_URL 指定入口。
# ICT_VERIFY_BUTLER=1 会在独立验收账号中新增一门唯一测试课程。
set -eu

exec python3 - <<'PY'
import json
import os
from datetime import date, timedelta
from pathlib import Path
import ssl
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

gateway = os.getenv("GW", "http://127.0.0.1:5002").rstrip("/")
mcp_url = os.getenv("MCP_URL", "http://127.0.0.1:9443/mcp")
account = os.getenv("ICT_VERIFY_ACCOUNT", "ict-verify")
password = os.getenv("ICT_VERIFY_PASSWORD")
if not password:
    sys.exit("请通过 ICT_VERIFY_PASSWORD 提供独立验收账号密码。")


def service_setting(unit, name):
    try:
        pid = subprocess.check_output(
            ["systemctl", "show", "-p", "MainPID", "--value", unit],
            text=True, stderr=subprocess.DEVNULL,
        ).strip()
        prefix = name.encode() + b"="
        return next((item[len(prefix):].decode() for item in
                     Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
                     if item.startswith(prefix)), "")
    except (OSError, subprocess.CalledProcessError):
        return ""


def request(url, body=None, headers=None, *, timeout=30, context=None):
    data = None if body is None else json.dumps(body).encode()
    return urlopen(Request(url, data=data, headers={
        "Content-Type": "application/json", **(headers or {}),
    }), timeout=timeout, context=context)


def require(condition, message):
    if not condition:
        sys.exit(message)


def butler_chat(auth, message):
    with request(gateway + "/api/v2/agent/chat", {
        "message": message, "sessionId": "accept-" + uuid4().hex,
    }, auth, timeout=120) as response:
        events = [json.loads(line[6:]) for line in response if line.startswith(b"data: ")]
    run_id = next((event["runId"] for event in events if event.get("runId")), "")
    workflows = {event.get("workflowName") for event in events if event.get("workflowName")}
    reply = "".join(event.get("delta") or "" for event in events if event.get("type") == "agent_message")
    finished = any(event.get("type") == "run_finished" and not event.get("incomplete") for event in events)
    require(run_id and "wf-butler" in workflows and reply.strip() and finished, "未收到完整学习管家云端回复。")
    return run_id, reply


def verify_butler_write(auth):
    def call(path, data=None):
        with request(gateway + path, data, auth, timeout=90) as response:
            return json.load(response)

    def exam_in_catalog():
        return next((row.get("examDate") for row in call("/api/v2/agent/catalog")["courses"]
                     if row.get("courseName") == course), None)

    def cloud_run(result):
        require(result.get("source") == "agentarts" and result.get("runId") and
                result.get("workflowName") == "wf-course-entry",
                "舟管家未命中 wf-course-entry，请核对控制器路由和运行版本。")
        replay = call("/api/v2/agent/runs/" + result["runId"])
        require(replay.get("status") == "completed" and any(
            event.get("workflowName") == "wf-course-entry" for event in replay.get("events", [])),
            "执行记录缺少已完成的 wf-course-entry。")
        return result["runId"]

    endpoint = "/api/v2/workbench/butler"
    course = "舟管家验收-" + uuid4().hex[:8]
    exam = date.today() + timedelta(days=30)
    first_date = exam.isoformat()
    next_date = (exam + timedelta(days=2)).isoformat()
    message = "帮我加一门%s，%s考试" % (course, first_date)
    first = call(endpoint, {"message": message})
    first_run = cloud_run(first)
    require(first.get("status") == "saved" and exam_in_catalog() == first_date,
            "舟管家云端提议未保存到当前账号。")
    repeated = call(endpoint, {"message": message})
    require(repeated.get("status") == "unchanged" and not repeated.get("rewards"),
            "重复提交改变了课程或方舟币。")

    changed = call(endpoint, {"message": "把%s考试改到%s" % (course, next_date)})
    draft = changed.get("draft") or {}
    changed_run = cloud_run(changed)
    require(changed.get("status") == "confirm" and draft.get("previousDate") == first_date and
            draft.get("examDate") == next_date and draft.get("id") and exam_in_catalog() == first_date,
            "改期未返回有效的云端提议，或在确认前修改了原日期。")
    result = call(endpoint, {"draftId": draft["id"], "decision": "confirm"})
    require(result.get("status") == "saved" and exam_in_catalog() == next_date,
            "确认后课程目录没有更新。")
    print("舟管家云端写入与改期通过:", course, first_run, changed_run, flush=True)
    read_run, reply = butler_chat(auth, "列出我已录入的课程中「%s」的考试日期，使用 YYYY-MM-DD 格式。" % course)
    require(next_date in reply, "学习管家未读回更新后的考试日期。")
    print("学习管家云端读回通过:", read_run, flush=True)


def main():
    mcp_key = os.getenv("MCP_API_KEY") or service_setting("zhixue-mcp", "MCP_API_KEY")
    require(mcp_key, "找不到 MCP_API_KEY。请在服务器上运行或从受保护的环境提供。")
    database = service_setting("zhixue-v3", "ZHIXUE_DB") if gateway == "http://127.0.0.1:5002" else ""
    if database:
        print("数据库类型:", database.split(":", 1)[0], flush=True)
    with request(gateway + "/ready") as response:
        require(json.load(response).get("status") == "ready", "网关未就绪。")
    with request(gateway + "/api/v1/auth/login", {"loginName": account, "password": password}) as response:
        token = json.load(response).get("token")
    require(token, "无法获取验收账号会话。")
    auth = {"Authorization": "Bearer " + token}

    runtime_url = gateway + "/api/v2/agent/runtime"
    with request(runtime_url, headers=auth) as response:
        runtime = json.load(response)
    require(runtime.get("mode") == "cloud" and runtime.get("ready"), "AgentArts 云端运行时未就绪。")
    print("AgentArts 运行时就绪", flush=True)

    run_id, _ = butler_chat(auth, "列出我已有的课程")
    print("AgentArts 工作流通过: wf-butler", run_id, flush=True)

    # 现有演示实例只在本机直连时接受其自签名证书。传入公网 URL 时校验证书。
    context = ssl._create_unverified_context() if mcp_url == "https://127.0.0.1:443/mcp" else None

    def rpc(method, **params):
        with request(mcp_url, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                     {"X-API-Key": mcp_key}, context=context) as response:
            return json.load(response)["result"]

    tools = rpc("tools/list")["tools"]
    require(len(tools) == 12, "MCP 工具数量与预期不符。")
    print("MCP 工具数量:", len(tools), flush=True)
    context_result = rpc(
        "tools/call", name="get_learning_context",
        arguments={"sessionRef": os.getenv("MCP_VERIFY_SESSION_REF", "sref-demo-0000000000000001")},
    )
    result = json.loads(context_result["content"][0]["text"])
    require(result.get("ok"), "MCP 上下文读取失败。")
    print("MCP 上下文读取通过", flush=True)

    if os.getenv("ICT_VERIFY_BUTLER") == "1":
        verify_butler_write(auth)

    try:
        with request(runtime_url):
            pass
    except HTTPError as error:
        require(error.code == 401, f"匿名访问返回 HTTP {error.code}，期望 401。")
    else:
        sys.exit("匿名请求能够访问 AgentArts 运行时。")
    print("匿名请求返回 HTTP 401")


try:
    main()
except HTTPError as error:
    sys.exit(f"验收请求返回 HTTP {error.code}。")
except (URLError, OSError, KeyError, ValueError) as error:
    sys.exit(f"验收失败: {type(error).__name__}。")
PY
