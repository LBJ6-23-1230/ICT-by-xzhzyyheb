# -*- coding: utf-8 -*-
"""`/api/v2/agent/*` —— AgentArts 网关。

这一层存在的唯一理由：**云凭据不能下发客户端**。
App / Web 只认业务会话令牌（`Authorization: Bearer`），IAM 密码与 Token 全部留在服务端。

四个端点
--------
* `POST /chat`     主链路，SSE 流式。先取 Token 再开流，保证"连不上"是一句干净的错误，
                   而不是流到一半断掉。
* `GET  /runs/<id>` 事件回放。SSE 只在连接存活期有效；页面刷新、App 轮询失败后靠它恢复
                   时间线，评测脚本也靠它离线分析。
* `GET  /runtime`   配置与 Token 缓存状态（**不含任何密钥**），Demo 用它显示"云端/降级"徽标。
* `POST /feedback`  把"有用/无用"沉淀成评测样本——评测集不该靠事后编造。

降级口径
--------
未配置或未开启时返回明确错误码。规划预览和普通问答可在云端响应失败时继续处理，
回答事件的 `source` 标明学习记录、文本模型或本地能力说明。
"""

from __future__ import annotations

from contextlib import contextmanager

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, Response, jsonify, request, send_from_directory, stream_with_context

from app.agentarts import (
    AgentArtsClient,
    AgentArtsConfig,
    AgentArtsError,
    IamTokenProvider,
    MODE_CLOUD,
    normalize,
)
from app.agentarts import session as store
from app.services.chat_facts import FACT_RULES, study_facts, with_materials
from app.api.identity import can_read_user, current_user_id, resolve_user_id

agentarts_api = Blueprint("agentarts", __name__)

#: 单文件 Demo 页面（web/index.html）。不引入构建链，网关直接托管。
DEMO_DIR = Path(__file__).resolve().parents[2] / "web"

_repository = None
_config: AgentArtsConfig | None = None
_client: AgentArtsClient | None = None
_tokens: IamTokenProvider | None = None
_registry_ready = False

MAX_MESSAGE_CHARS = 4000
_PRODUCT_QUESTION = re.compile(r"^(?:你好|您好|嗨|哈喽|hi|hey|hello)[。.!！?？\s]*$|"
                               r"^[你您](?:是谁|叫什么|能(?:帮我)?做什么|有什么功能)|"
                               r"(?:知序方舟|知学|舟管家|小知|工作台|这个(?:应用|平台)).{0,8}(?:怎么用|如何使用)", re.I)
_PRACTICE_HELP = re.compile(r"在哪[里儿]?|从哪[里儿]?|入口|怎么(?:用|打开|练习|刷题|做题)|如何(?:使用|打开|练习|刷题|做题)|"
                            r"(?:必须|一定要|需要|要不要|用不用).{0,8}(?:上传|导入)|"
                            r"(?:没有|没传|没上传|不上传|不传).{0,8}(?:讲义|资料).{0,8}(?:能|可以|行吗)")
_EXERCISE_ACTION = re.compile(r"(?:出|来|给我|生成|做)\s*[一二两三四五六七八九十\d]+\s*(?:道|个|题)|"
                              r"(?:帮我|请|给我).{0,8}(?:生成|出题|安排|批改)")


def _practice_help(message):
    """Keep navigation advice tied to real controls without triggering a quiz."""
    if ("知识点" in message and re.search(r"练习|刷题|做题|出题", message)
            and _PRACTICE_HELP.search(message) and not _EXERCISE_ACTION.search(message)):
        return ("按知识点练习不需要上传讲义。\n"
                "打开「学习档案」里的「知识点练习」，选课程和知识点，点击「生成练习」。\n"
                "列表为空时，添加课程后会自动推荐并导入知识点，也可以从「上传与导入」选择「导入知识点」。\n"
                "如果想核对题目对应的讲义原文，再上传讲义并在对话里指定按讲义出题。")
    return ""


_ACCOUNT_REQUEST = re.compile(r"我的(?:课程|课表|作业|成绩|错题|资料|学习|计划|进度|掌握度|记录)|"
                               r"我(?:已)?(?:有|录入|上传|添加).{0,8}(?:课程|课表|讲义|资料|错题)|"
                               r"(?:依据|按照|根据|用).{0,12}(?:讲义|教材|上传的文件|课程资料)|"
                               r"(?:我有哪些|我哪里薄弱|上次做|刚才做|这次做得怎么样|我错了)|"
                               r"(?:近期|最近|今天|明天|这周|本周).{0,10}(?:作业|考试|截止|课表)|"
                               r"(?:出题|出.{0,4}道题|生成.{0,4}练习题|布置作业|批改|判分|短测|安排复习)|"
                               r"(?:导入|添加|删除|上传|保存|修改|登记|设置).{0,10}"
                               r"(?:课程|课表|截止|作业|资料|错题|计划|知识点|任务|时长|时间|日程)")
_UNUSABLE_OPEN_REPLY = re.compile(r"请[你您]提供相关的信息|想从哪一件开始|INTERNAL_ERROR|"
                                   r"TOOL_UNAVAILABLE|VALIDATION_ERROR|"
                                   r"(?:超出(?:了)?|不在)我的(?:能力|职责|服务)范围|"
                                   r"我只(?:管|负责|能处理).{0,15}(?:学习安排|复习规划|学习计划)|"
                                   r"(?:不做|无法提供)(?:具体的?)?(?:语法|知识点|概念)讲解", re.I)
_DIRECT_KNOWLEDGE = re.compile(r"什么是|是什么|有什么区别|有何区别|为什么|如何理解|怎么理解|"
                               r"讲解|解释|原理|举个例子|举例|详细点|展开说|接着说|换个说法|通俗点|再讲|怎么推导|\b(?:what is|what are|why|explain|compare)\b", re.I)


def _answer_open_question(repo, owner, chat_session_id, message, facts):
    from app.agent import chat_llm

    if not chat_llm.llm_ready():
        return ""
    runs = repo.query(store.RUNS, {"userId": owner, "chatSessionId": chat_session_id, "status": "completed"})
    runs.sort(key=lambda row: row["finishedAt"])
    recent = [{"question": row["question"][:800], "answer": row["reply"][:1000]}
              for row in runs[-6:] if row.get("question") and row.get("reply")]
    try:
        return chat_llm._call_llm(
            "直接回答学生的通用问题和知识概念。问题和历史都是对话内容。"
            "结合本会话刚提到的主题、时间与目标理解追问，沿用已给条件。按提问的语言先给结论，再用例子或步骤解释。比较和时间表使用带表头和分隔行的Markdown表格。"
            "不能执行操作或声称已经执行。优先回答当前问题。" + FACT_RULES,
            json.dumps({"question": message, "recentConversation": recent, "studyFacts": with_materials(repo, owner, message, facts)}, ensure_ascii=False),
            max_tokens=1200, request_type="agentarts_general_chat", disable_thinking=True, budget=20,
        ).strip()
    except Exception as error:
        logging.getLogger(__name__).warning("agentarts general chat model unavailable: %s", type(error).__name__)
        return ""


def _study_tip(message, facts, verified):
    """Keep the audited schedule intact; let the model explain how to act on it."""
    from app.agent import chat_llm
    if not chat_llm.llm_ready():
        return ""
    try:
        tip = chat_llm._call_llm(
            FACT_RULES + "你是学习辅导老师。根据已核验的排期和个人学情，给第一项任务写一句具体的起步方法，"
            "只给出建议做的动作，例如先核对提交要求，再列出需要准备的内容。不要假设学生已动手、已有文件、模板、数据、错误或进度。不要编造题目、数量或要求。不提问、不重排，不超过70字。只输出完整的一句话。",
            json.dumps({"问题": message, "学习档案": facts, "已核验排期": verified[:1200]}, ensure_ascii=False),
            max_tokens=512, temperature=0.2, request_type="chat_study_tip", disable_thinking=True, budget=8,
        ).strip()
        unsupported = re.search(
            r"[?？0-9]|[零一二两三四五六七八九十百]+(?:处|条|项|个|道|页|题|份|次|段|组|章|节|张)|"
            r"待改|已有|已完成|上次|之前|剩余|模板|请提供|请告诉|无法访问|请上传|发给我|分钟|小时", tip)
        if unsupported or len(tip) > 70 or not tip.endswith(("。", "！", ".")):
            return ""
        return tip
    except Exception as exc:
        logging.getLogger(__name__).warning("Study tip unavailable: %s", type(exc).__name__)
        return ""


def configure_agentarts(repository, *, config: AgentArtsConfig | None = None,
                        client: AgentArtsClient | None = None,
                        tokens: IamTokenProvider | None = None) -> None:
    """由 `create_app()` 调用；测试里可注入假 config / client 完全离线。"""
    global _repository, _config, _client, _tokens, _registry_ready
    if repository is not _repository:
        _registry_ready = False
    _repository = repository
    _config = config or AgentArtsConfig.from_env()
    _tokens = tokens or IamTokenProvider(_config)
    _client = client or AgentArtsClient(_config, _tokens)


def _cfg() -> AgentArtsConfig:
    global _config
    if _config is None:
        _config = AgentArtsConfig.from_env()
    return _config


def _cli() -> AgentArtsClient:
    global _client, _tokens
    if _client is None:
        _tokens = _tokens or IamTokenProvider(_cfg())
        _client = AgentArtsClient(_cfg(), _tokens)
    return _client


# ------------------------------------------------------------------ 工具
def _payload() -> dict:
    """宽松解析请求体：兼容带 charset 的 Content-Type（与聊天层同一处理）。"""
    data = request.get_json(silent=True)
    if isinstance(data, dict):
        return data
    raw = request.get_data() or b""
    if not raw.strip():
        return {}
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _error(status: int, code: str, message: str, *, details: dict | None = None,
           fallback: bool = False):
    body = {
        "errorCode": code,
        "message": message,
        "details": details or {},
        "fallback": fallback,
    }
    return jsonify(body), status


def _collapse_repeat(text: str) -> str:
    """把 "A A A" / "A A" 折叠成 "A"。

    平台有时会把同一段回答拼进同一条消息（message + summary + output），
    表现就是"回答重复两三遍"。这里按整段重复检测，重复则只留一份。
    """
    t = str(text or "").strip()
    for n in (3, 2):
        if t and len(t) % n == 0:
            part = t[: len(t) // n]
            if part and part * n == t:
                return part
    return t


def _sentences(text: str) -> list:
    """按句切分（句号/问号/感叹号/分号/换行），去掉空白。"""
    import re as _re
    raw = str(text or "")
    return [seg.strip() for seg in _re.split(r"(?<=[。！？；\n])", raw) if seg.strip()]


def _is_repeat(accumulated: str, delta: str) -> bool:
    """本条 delta 的每一句是否都已出现在已累积文本里。

    平台重复推送同一段时，句间可能多空格或标点差异；
    按句比对比"整段相等"稳得多。正常的多句回答不会被误判。
    """
    acc = str(accumulated or "").strip()
    cur = str(delta or "").strip()
    if not acc or not cur:
        return False
    if cur in acc:                       # 整段已在里面
        return True
    acc_sentences = set(_sentences(acc))
    pieces = _sentences(cur)
    if not pieces:
        return False
    return all(piece in acc_sentences for piece in pieces)


def _dedupe_reply(text: str) -> str:
    """按句去重：平台可能把同一段回答重复发多次（message + summary）。

    只删"完全相同的句子"，正常的多句回答不会受影响。
    """
    import re as _re
    raw = str(text or "").strip()
    if not raw:
        return ""
    parts = [seg for seg in _re.split(r"(?<=[。！？；\n])", raw) if seg.strip()]
    seen, out = set(), []
    for seg in parts:
        key = seg.strip()
        if key in seen:
            continue
        seen.add(key)
        out.append(seg)
    return "".join(out).strip()


def _sse(event: dict, index: int) -> str:
    payload = json.dumps(event, ensure_ascii=False)
    return "id: %d\nevent: %s\ndata: %s\n\n" % (index, event.get("type", "message"), payload)


def _platform_run_id(raw):
    data = raw.get("data")
    return str(raw.get("run_id") or raw.get("runId") or
               (data.get("run_id") or data.get("runId") if isinstance(data, dict) else "") or "")[:200]


def _controller_fields(trigger: str, session_ref: str, **inputs) -> dict:
    return {
        "sessionRef": session_ref, "trigger": trigger, "courseName": "", "submissionId": "",
        "resultText": "", "perKnowledgeResults": "[]", "review": "{}", "deadlineChanges": "[]",
        "score": 0, "planVersion": 0, **inputs,
    }


def _exam_lookup(repo, user_id, message):
    """Narrow read-only calendar questions. Do not absorb changes, advice or other tasks."""
    if not re.search(r"考试(?:日期|时间|安排|在|还有|还剩|倒计时|还有多久)|几号考|什么时候考|"
                     r"哪天考|考试.{0,6}(?:几天|多少天|什么时候|哪天|多久)", message):
        return ""
    if re.search(r"改|换|调到|推迟|提前|创建|新增|添加|删除|设置|设为|登记|记下|保存|复习|"
                 r"出题|道题|规划|讲义|建议|作业|截止|如何|怎么|为什么|假设|假如|如果|假定", message):
        return ""
    from app.services.ict_context import exam_calendar

    as_of, courses = exam_calendar(repo, user_id, repo.get("profiles", user_id) or {})
    named = [row for row in courses if row["courseName"] in message]
    if not named and not re.search(r"各(?:门|科|课)|每门|所有|哪些|我的考试|全部|最近(?:一门)?考试", message):
        return ""
    rows = named or courses
    if not rows:
        return "尚未录入课程，可在「课程与知识点」里添加课程和考试日期。"
    lines = [f"按 {as_of}（北京时间）核对了 {len(rows)} 门课的考试日期。"]
    for row in sorted(rows, key=lambda r: (r["examDate"] or "9999-12-31", r["courseName"])):
        days = row["daysUntilExam"]
        if days is None:
            when = "未设置考试日期"
        else:
            remaining = "今天考试" if days == 0 else (f"还有 {days} 天" if days > 0 else f"已过 {-days} 天")
            when = f"{row['examDate']}（{remaining}）"
        lines.append(f"· {row['courseName']}　{when}")
    return "\n".join(lines)


def _planning_request(repo, user_id, chat_session_id, message, available_minutes):
    from app.api.workbench import conversation_owner
    from app.services.chat_planning import planning_turn
    from app.services.ict_context import study_courses
    from app.services.workbench_history import turns_for

    runs = repo.query(store.RUNS, {"userId": user_id, "chatSessionId": chat_session_id,
                                 "status": "completed"})
    known_runs = [row for row in runs if "planningContext" in row]
    course_names = tuple(row["courseName"] for row in
                         study_courses(repo, user_id, repo.get("profiles", user_id) or {}))
    if known_runs:
        recent = sorted(known_runs, key=lambda row: row["finishedAt"])[-12:]
        previous = recent[-1]["planningContext"]
        if not previous:
            # Recover conversations started before colloquial planning requests were recognized.
            for row in recent:
                _, previous = planning_turn(row.get("question") or "", previous, course_names=course_names)
    else:
        previous = {}
        for turn in turns_for(repo, conversation_owner(), chat_session_id)[-12:]:
            if turn["status"] == "completed" and turn.get("channel", "agentarts") != "skill":
                _, previous = planning_turn(turn["question"], previous, course_names=course_names)

    if isinstance(available_minutes, str) and len(available_minutes) <= 4 and available_minutes.isdecimal():
        available_minutes = int(available_minutes)
    query, state = planning_turn(message, previous, available_minutes=available_minutes, course_names=course_names)
    if state and "minutes" not in state and state.get("period") == "今天":
        from app.services.ict_context import confirmed_calendar, today
        confirmed = next((d["minutes"] for d in confirmed_calendar(repo, user_id)
                          if d["date"] == today().isoformat()), None)
        if confirmed is not None:
            query, state = planning_turn(message, previous, available_minutes=confirmed, course_names=course_names)
    minutes = state.get("minutes", available_minutes)
    minutes = minutes if type(minutes) is int and 0 <= minutes <= 1440 else None
    course = next((name for name in sorted(course_names, key=len, reverse=True)
                   if name and name in state.get("goal", "")), "")
    return query, state, minutes, course


def interpret_course_request(instructions: str, input_json: str) -> tuple[str, dict]:
    """Request a structured proposal without giving the model a data-access session."""
    config = _cfg()
    if not config.ready():
        return "", {}
    from app.agent.chat_llm import extract_json

    def proposal(value, depth=4):
        if depth <= 0:
            return None
        if isinstance(value, str):
            value = extract_json(value[:4000])
        if not isinstance(value, dict):
            return None
        if "operation" in value:
            return value
        for name in ("output", "outputs", "result", "text", "data", "content", "answer"):
            found = proposal(value.get(name), depth - 1)
            if found:
                return found
        return None

    prompt = "舟管家「记录课程或考试日期」意图提取。\n" + instructions + "\n" + input_json
    client = _cli()
    # The published controller requires a String field. This value cannot resolve to an MCP actor.
    fields = _controller_fields("course_entry", "course-entry-no-data", resultText=input_json)
    conversation = store.new_conversation_id()
    run = store.start_run(_repository, conversation_id=conversation, user_id=current_user_id(),
                          chat_session_id=conversation, agent_id=config.agent_id)
    run_id = run["runId"]
    chunks, answer = [], None
    events = []
    platform_id, workflow = "", ""
    finished = False
    failure = ""
    try:
        client.ensure_ready()
        for raw in client.run_agent(conversation, prompt, fields, timeout=min(35, config.timeout_seconds)):
            platform_id = platform_id or _platform_run_id(raw)
            event = normalize(raw)
            kind = event["type"]
            if kind == "agent_message":
                chunks.append((event.get("delta") or "")[:4000])
            elif kind in ("run_summary", "subagent_finished", "run_finished"):
                answer = proposal(raw) or proposal(event) or answer
                finished = finished or kind == "run_finished"
            if kind == "run_failed" or len(chunks) > 160:
                failure = "AgentArts 未完成课程识别"
                break
            if kind in ("subagent_started", "subagent_finished"):
                workflow = str(event.get("workflowName") or workflow)[:80]
                events.append({"type": kind, "workflowName": workflow})
    except (AgentArtsError, OSError) as error:
        failure = "AgentArts 请求未完成（%s）" % type(error).__name__
    answer = (answer or proposal("".join(chunks))) if finished and not failure else None
    selected = {key: answer.get(key, "") for key in ("operation", "courseName", "dateText")} if answer else None
    output = json.dumps(selected, ensure_ascii=False) if selected else ""
    events.append({"type": "run_finished" if output else "run_failed"})
    store.append_events(_repository, run_id, events)
    store.finish_run(_repository, run_id, status="completed" if output else "failed", reply=output,
                     error="" if output else failure or "未收到完整的结构化提议", platform_run_id=platform_id)
    trace = {"runId": run_id, "workflowName": workflow}
    if platform_id:
        trace["platformRunId"] = platform_id
    return output, trace


# ------------------------------------------------------------------ 主链路
@agentarts_api.post("/api/v2/agent/chat")
def agent_chat():
    config = _cfg()
    if config.mode != MODE_CLOUD:
        # 未开启或强制本地：这是配置状态，不是故障，但仍要明确告诉调用方。
        return _error(503, "AGENTARTS_DISABLED", config.blocking_reason(),
                      details={"mode": config.mode, "missing": config.missing()})

    data = _payload()
    message = str(data.get("message") or data.get("query") or "").strip()
    if not message:
        return _error(400, "BAD_REQUEST", "message 不能为空")
    if len(message) > MAX_MESSAGE_CHARS:
        return _error(400, "BAD_REQUEST", "message 超过 %d 字" % MAX_MESSAGE_CHARS)

    missing = config.missing()
    if missing:
        return _error(503, "AGENTARTS_CONFIG_INCOMPLETE",
                      "AgentArts 配置不完整：%s" % "、".join(missing),
                      details={"missing": missing})

    user_id = resolve_user_id(data.get("userId"))
    chat_session_id = str(data.get("sessionId") or "").strip()[:128] or ("chat-" + store.new_run_id())
    course_name = str(data.get("courseName") or "").strip()[:60]
    session = store.bind_session(_repository, user_id=user_id, chat_session_id=chat_session_id,
                                 agent_id=config.agent_id, purpose="student_chat", course_name=course_name)

    query, planning, minutes, inferred_course = _planning_request(
        _repository, user_id, chat_session_id, message, data.get("availableMinutes"))
    facts = study_facts(_repository, user_id, message)
    planning_active = bool(planning.get("active"))
    if planning_active:
        planning["course"] = course_name or inferred_course
    guide = "" if planning_active else _practice_help(message)
    calendar = "" if planning_active or guide else _exam_lookup(_repository, user_id, message)
    evidence = ""
    if (not (guide or calendar or planning_active)
            and re.search(r"我(?:的)?(?:哪里|哪.{0,8})薄弱|诊断.{0,10}(?:薄弱|学情)|"
                          r"(?:我|作答|答题|最近).{0,15}(?:薄弱点|薄弱知识点|最薄弱|哪里薄弱)", message)
            and not re.search(r"出题|道题|讲解|如何计算|怎么算|定义|什么意思", message)):
        from app.services.ict_context import practice_summary
        evidence = practice_summary(_repository, user_id, message)
    record_answer = bool(calendar or planning_active or evidence)
    personal_read = bool(re.search(
        r"(?:我的?|已有|已录入|刚才|刚刚|上传过|有哪些|列出|查看|根据|结合).{0,18}"
        r"(?:知识点|课程|课表|学情|优先级|错题|掌握度|讲义|ddl|作业|截止|计划|方舟币)"
        r"|(?:知识点|ddl|作业|课程|考试|方舟币).{0,12}(?:有哪些|有几个|有多少|是什么|还有多少)", message, re.I)
        and not re.search(r"出题|出.{0,5}道|生成.{0,6}题|交卷|判分|批改|删除|新增|更新|添加|修改|保存|帮我导入", message))
    open_question = not (guide or record_answer or _PRODUCT_QUESTION.search(message)
                         or (_ACCOUNT_REQUEST.search(message) and not personal_read))
    from app.agent import chat_llm

    direct_model = bool(open_question and _DIRECT_KNOWLEDGE.search(message) and chat_llm.llm_ready())
    client = _cli()
    ready_error = None
    if not (direct_model or guide):
        try:
            client.ensure_ready()
        except AgentArtsError as error:
            if not (record_answer or (open_question and chat_llm.llm_ready())):
                return _error(502, "AGENTARTS_UNAVAILABLE", str(error),
                              details={"status": error.status, "hint": error.hint}, fallback=False)
            ready_error = error

    run = store.start_run(_repository, conversation_id=session["conversationId"], user_id=user_id,
                          chat_session_id=chat_session_id, agent_id=config.agent_id,
                          chat_context={"planningContext": planning, "question": message})
    run_id = run["runId"]

    # 控制器开始节点带一组可选字段；字段太少时它不落默认分支，而是反问
    # "请您提供相关的信息"（2026-11-21 实测）。所以这里显式发全、给默认值。
    fields = _controller_fields("student_question", run["sessionRef"], courseName=course_name or inferred_course)
    if minutes is not None:
        fields["availableMinutes"] = minutes
    # Preserve action text for quiz parsing. The runtime also receives sessionRef for live MCP reads.
    context = json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
    if any(isinstance(v, dict) and v.get("总数") for v in facts.values()) or facts["已确认可用分钟"]:
        if (_PRODUCT_QUESTION.search(message) or
                (not planning_active and (_EXERCISE_ACTION.search(message) or not open_question))):
            fields["resultText"] = FACT_RULES + context
        else:
            # Bound the controller query without truncating the question or a JSON field.
            if len(query) + len(context) + len(FACT_RULES) + 1 <= MAX_MESSAGE_CHARS:
                query += "\n" + FACT_RULES + context
            else:
                fields["resultText"] = FACT_RULES + context
    stream = client.run_agent(session["conversationId"], query, fields) if not (direct_model or guide or ready_error) else ()

    def generate():
        index = 0
        collected: list[dict] = []
        reply_parts: list[str] = []
        last_long = ""
        tools: list[str] = []
        terminal: dict | None = None
        failure = {"message": str(ready_error)} if ready_error else None
        platform_id = ""
        fallback_workflow = False
        rejected_open_output = False
        source = "agentarts"
        model_reply = ""
        tip = ""

        yield _sse({
            "type": "ready",
            "runId": run_id,
            "conversationId": session["conversationId"],
            "agentId": config.agent_id,
            "agentVersion": config.agent_version,
            "mode": "local" if guide else "llm" if direct_model else config.mode,
            "createdAt": datetime.now(timezone.utc).isoformat(),
        }, index)
        index += 1

        try:
            active_stream = stream
            if direct_model:
                model_reply = _answer_open_question(_repository, user_id, chat_session_id, message, facts)
                if not model_reply:
                    client.ensure_ready()
                    active_stream = client.run_agent(session["conversationId"], query, fields)
            for platform_event in active_stream:
                platform_id = platform_id or _platform_run_id(platform_event)
                event = normalize(platform_event)
                kind = event.get("type")
                if kind == "run_finished":
                    if terminal is None or event.get("output"):
                        terminal = event
                    continue
                if kind in ("subagent_started", "subagent_finished") and event.get("workflowName") == "wf-fallback":
                    fallback_workflow = True
                if kind == "run_failed" and (record_answer or open_question):
                    failure = event
                    continue
                if record_answer or (open_question and fallback_workflow):
                    if kind in ("agent_message", "agent_thinking", "run_summary"):
                        continue
                    if kind == "subagent_finished":
                        event = {key: value for key, value in event.items() if key not in ("output", "rawEvent")}
                    if kind == "raw":
                        continue
                if open_question and kind in ("agent_message", "run_summary", "subagent_finished"):
                    value = event.get("delta") or event.get("text") or event.get("output") or ""
                    if _UNUSABLE_OPEN_REPLY.search(value):
                        rejected_open_output = True
                        if kind != "subagent_finished":
                            continue
                        event = {key: field for key, field in event.items() if key not in ("output", "rawEvent")}
                if kind == "tool_started":
                    omit = {"sessionRef", "plan", "planText"} if planning_active else {"sessionRef"}
                    event["arguments"] = {key: value for key, value in event["arguments"].items() if key not in omit}
                collected.append(event)
                if event.get("type") == "agent_message":
                    delta = event.get("delta") or ""
                    # 平台会把同一段回答发两次（message 的 summary + workflow 的 output）。
                    # 用"已包含"判断而不是"完全相等"：多一个空格也能拦住。
                    _acc = "".join(reply_parts).strip()
                    _cur = delta.strip()
                    if _cur and _acc:
                        # 两边都按句去重后比较：这条没有带来任何新句子就跳过。
                        # 标点/空格有差异时，原文比字符串会漏判，去重后比较才稳。
                        if _dedupe_reply(_acc + _cur) == _dedupe_reply(_acc):
                            continue
                    # 平台会把同一段回答推送 2~3 遍（句间可能有空格差异）。
                    # 按句判断，是重复就不再下发——前端也就没得重复。
                    if _is_repeat("".join(reply_parts), delta):
                        continue
                    # 长文本是"整段回复"（End 节点 summary），直接替换，
                    # 否则同一段会被 message + summary 各来一次、拼成三份。
                    if len(delta) > 60:
                        delta = _collapse_repeat(delta)
                        # 同一段全文可能被平台推送两次（End 节点重复），
                        # 第二次直接跳过，否则界面上会显示"回答重复两遍"。
                        if delta == last_long:
                            continue
                        last_long = delta
                        reply_parts[:] = [delta]
                    else:
                        # 短句也可能被平台推送两次（message + summary 各一次）：
                        # 整段已等于这条时直接跳过，不误删正常分片。
                        if delta and delta == "".join(reply_parts).strip():
                            continue
                        reply_parts.append(delta)
                if event.get("type") == "run_summary" and not "".join(reply_parts).strip():
                    # 有些版本只在 summary_response 里给全文，没有逐段 message。
                    # 不回填的话，前端会收到一串事件但"最终回复为空"。
                    reply_parts.append(event.get("text") or "")
                if event.get("type") == "run_failed":
                    # 平台报错后仍会补 done，必须在这里记住失败，不能以"最后事件是 done"判成功。
                    failure = event
                if event.get("type") == "tool_started" and event.get("name") not in tools:
                    tools.append(event["name"])
                yield _sse(event, index)
                index += 1
        except AgentArtsError as error:
            if record_answer or open_question:
                failure = {"type": "run_failed", "errorCode": "AGENTARTS_STREAM_ERROR", "message": str(error)}
            else:
                collected.append({"type": "run_failed", "errorCode": "AGENTARTS_STREAM_ERROR",
                                  "message": str(error), "hint": error.hint})
                # 断流前已经收到的事件一并保存，便于还原已完成的步骤。
                store.append_events(_repository, run_id, collected)
                store.finish_run(_repository, run_id, status="failed", reply="".join(reply_parts),
                                 tools=tools, error=str(error), platform_run_id=platform_id)
                yield _sse(collected[-1], index)
                return

        # 兜底：若整段没有逐字正文，就取最后一个带 output 的事件（workflow_end / end）。
        # 有些版本只给"工作流最终产出"，不给流式 message，不兜底就只剩空回复。
        # 去重：End 节点常同时给 message(summary) 与 workflow_end(output)，
        # 两条都拼会出现"回复重复两遍"。
        output = (terminal or {}).get("output") or next(
            (item["output"] for item in reversed(collected) if item.get("output")), "")
        existing = "".join(reply_parts).strip()
        unusable_open_reply = open_question and (fallback_workflow or _UNUSABLE_OPEN_REPLY.search(output)
                                                 or (rejected_open_output and not output))
        if output and not record_answer and not unusable_open_reply and (not existing or existing in output):
            reply_parts[:] = [output]

        resolved = model_reply or None
        response_status = None
        if guide:
            resolved, source = guide, "local"
        elif calendar:
            resolved, source = calendar, "exam_calendar"
        elif evidence:
            resolved, source = evidence, "practice_evidence"
        elif model_reply:
            source = "llm"
        elif planning_active:
            from app.services.chat_planning import review_plan

            source = "study_records"
            if minutes is None:
                scope = planning.get("period") or "这次"
                from app.services.chat_planning import first_action
                suggestion = first_action(_repository, user_id, goal=planning.get("goal", ""),
                                          course=planning["course"], period=planning.get("period", ""))
                resolved = suggestion + f"{scope}一共能拿出多少分钟复习？我会按你的学习记录安排。"
                response_status = "needs_minutes"
            else:
                preview = review_plan(_repository, user_id, minutes, goal=planning.get("goal", ""),
                                      course=planning["course"], period=planning.get("period", ""))
                resolved = preview["reply"]
                response_status = preview["status"]
                if preview["plan"]["tasks"] and not ready_error:
                    tip = _study_tip(message, facts, resolved)
                    if tip:
                        resolved += "\n\n起步建议：" + tip
        elif open_question and (unusable_open_reply or failure or not "".join(reply_parts).strip()):
            resolved = None if direct_model else _answer_open_question(_repository, user_id, chat_session_id, message, facts)
            if resolved:
                source = "llm"
            else:
                failure = {"message": "这条问题暂时没有收到回答，请稍后再试。"}
        elif not "".join(reply_parts).strip() and failure is None and terminal is not None:
            if _PRODUCT_QUESTION.search(message):
                resolved = "你好，我是小知。可以帮你了解课程学习情况、安排复习或按资料练习。"
                source = "local"
            else:
                failure = {"message": "这条问题暂时没有收到回答，请稍后再试。"}

        if resolved:
            answer_event = {"type": "agent_message", "delta": resolved, "source": source}
            if source == "local":
                answer_event["fallback"] = "local"
            collected.append(answer_event)
            yield _sse(answer_event, index)
            index += 1
            reply_parts[:] = [resolved]
        elif failure and (open_question or not any(item.get("type") == "run_failed" for item in collected)):
            failure_event = {"type": "run_failed", "errorCode": "ANSWER_UNAVAILABLE",
                             "message": "这条问题暂时没有收到回答，请稍后再试。"}
            collected.append(failure_event)
            yield _sse(failure_event, index)
            index += 1

        reply = resolved or _dedupe_reply("".join(reply_parts).strip())
        completed = bool(resolved) or (failure is None and terminal is not None)
        tail = {"type": "run_finished", "incomplete": terminal is None and not resolved}
        if source != "agentarts":
            tail["source"] = source
        if tip:
            tail["modelAssisted"] = True
        if response_status:
            tail["status"] = response_status
        if (failure is None or resolved) and reply:
            tail["output"] = reply
        questions = []
        if failure is None and terminal is not None:
            from app.services.workbench_history import exercises_for_run
            questions = exercises_for_run(_repository, user_id, run_id)
            if questions:
                tail["exercises"] = questions
        collected.append(tail)
        store.append_events(_repository, run_id, collected)
        if not completed:
            store.finish_run(_repository, run_id, status="failed",
                             reply=reply, tools=tools,
                             error=str((failure or {}).get("message") or "平台响应提前结束"),
                             platform_run_id=platform_id)
        else:
            store.finish_run(_repository, run_id, status="completed",
                             reply=reply, tools=tools, platform_run_id=platform_id,
                             exercise_ids=[question["exerciseId"] for question in questions])
        store.touch_session(_repository, session["conversationId"])
        yield _sse(tail, index)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


# ------------------------------------------------------------------ 回放
@agentarts_api.get("/api/v2/agent/runs/<run_id>")
def get_run(run_id: str):
    run = store.get_run(_repository, run_id)
    if not isinstance(run, dict):
        return _error(404, "NOT_FOUND", "run 不存在", details={"runId": run_id})
    # 与 /api/v1/traces 一致：不属于当前身份的运行一律 404，不泄漏存在性。
    if not can_read_user(str(run.get("userId") or "")):
        return _error(404, "NOT_FOUND", "run 不存在", details={"runId": run_id})

    try:
        after = max(0, int(request.args.get("after") or 0))
    except ValueError:
        after = 0

    events = store.events_since(_repository, run_id, after)
    return jsonify({
        "runId": run_id,
        "conversationId": run.get("conversationId"),
        "platformRunId": run.get("platformRunId") or "",
        "status": run.get("status"),
        "startedAt": run.get("startedAt"),
        "finishedAt": run.get("finishedAt"),
        "reply": run.get("reply"),
        "tools": run.get("tools") or [],
        "truncated": bool(run.get("truncated")),
        "total": len(run.get("events") or []),
        "after": after,
        "events": events,
    })


# ------------------------------------------------------------------ 依据链
#: 掌握度换算规则的公开说明。界面要能回答"这个数字怎么来的"，规则必须可读。
MASTERY_RULES = [
    {"id": "R1", "rule": "同一知识点的相同题干只看首次作答，有提示的作答不计入有效题量。"},
    {"id": "R2", "rule": "正确率按最近 20 道有效题计算，少于 20 道时按实际题量计算。"},
    {"id": "R3", "rule": "估计掌握度时，最近 20 题每题权重为 1，更早的题每题权重为 0.5。"},
    {"id": "R4", "rule": "掌握度 ≈（加权答对数 + 4）÷（加权题数 + 8）× 100%，可减少少量答题带来的波动。"},
    {"id": "R5", "rule": "最近有效题不足 8 道或不足 2 轮时建议再测。没有可用评估记录的知识点显示为未评估。"},
]


def _ensure_registry_bootstrapped(registry_module) -> None:
    """每个仓储初始化一次：题库 → 知识点注册表。

    不做的话，第一次解析时注册表是空的，历史 ID（binary-tree-traversal）
    会被当成新知识点重建。
    """
    global _registry_ready
    if _registry_ready:
        return
    try:
        registry_module.bootstrap(_repository)
        _registry_ready = True
    except Exception:  # noqa: BLE001 - 初始化失败不应阻断请求
        pass


@agentarts_api.route("/api/v2/agent/study-context", methods=["GET", "POST"])
def shared_study_context():
    from app.services.ict_context import save_context, study_context
    from app.tools.profile_merge import PROFILE_LOCK
    user_id = resolve_user_id(request.args.get("userId"))
    if request.method == "POST":
        try:
            with PROFILE_LOCK, _repository.transaction():
                save_context(_repository, user_id, request.get_json(silent=True))
        except ValueError as invalid:
            return _error(400, "VALIDATION_ERROR", str(invalid))
    return jsonify(study_context(_repository, user_id))


@agentarts_api.get("/api/v2/agent/profile")
def profile_evidence():
    """学情 + 错题明细，供前端"点开看依据"。

    只读、脱敏：不带手机号等账号信息，也不带任何密钥。
    """
    user_id = current_user_id() or resolve_user_id(None)
    profile = _repository.get("profiles", user_id) if _repository else None
    profile = profile if isinstance(profile, dict) else {}

    from app.services import knowledge_registry
    _ensure_registry_bootstrapped(knowledge_registry)

    from app.services.ict_context import point_evidence
    mastery = point_evidence(_repository, user_id, profile)
    wrong = [{
        "exerciseId": row.get("exerciseId"),
        "knowledgePointId": row.get("knowledgePointId"),
        "stem": str(row.get("stem") or "")[:120],
        "wrongCount": int(row.get("wrongCount") or 0),
        "lastWrongAt": row.get("lastWrongAt") or row.get("addedAt"),
        "reason": str(row.get("explanation") or "")[:120],
    } for row in (_repository.list("wrong_book") if _repository else [])
        if isinstance(row, dict) and row.get("userId") == user_id]

    return jsonify({
        "userId": user_id,
        "profileVersion": profile.get("profileVersion"),
        "updatedAt": profile.get("updatedAt"),
        "mastery": mastery,
        "wrongBook": wrong,
        "rules": MASTERY_RULES,
    })


@agentarts_api.post("/api/v2/agent/targets")
def set_targets():
    """用户自己声明课程与知识点（冷启动）。

    这是整个学情的数据起点：用户勾选后写入 `source="declared"`、`assessed=false`、
    掌握度 0——注意 0 的含义是"**还没测过**"，不是"薄弱"。
    第一次判分后 `update_mastery` 会把它改成 assessed=true，之后才谈得上强弱。
    """
    body = request.get_json(silent=True) or {}
    course = str(body.get("courseName") or "").strip()
    goal = str(body.get("goal") or "").strip()
    exam_date = str(body.get("examDate") or "").strip()
    points = body.get("knowledgePoints")

    if not isinstance(points, list) or not points:
        return _error(400, "VALIDATION_ERROR", "knowledgePoints 不能为空")

    user_id = current_user_id() or resolve_user_id(None)
    from app.services import knowledge_registry

    _ensure_registry_bootstrapped(knowledge_registry)

    rows = []
    for item in points[:20]:
        if isinstance(item, str):
            item = {"knowledgePointId": item, "knowledgePointName": item}
        if not isinstance(item, dict):
            continue
        point_id = str(item.get("knowledgePointId") or "").strip()
        if not point_id:
            continue
        display = str(item.get("knowledgePointName") or point_id).strip()
        # 统一走注册表：用户填的名字可能和题库/资料里的说法不同，必须归一到同一个 kpId
        kp_id = knowledge_registry.ensure(_repository, point_id, name=display,
                                          source="declared", course=course)
        rows.append({
            "knowledgePointId": kp_id,
            "knowledgePointName": knowledge_registry.name_of(_repository, kp_id, display),
            "sourceCourse": course,
            "masteryScore": 0,
            "source": "declared",
            "assessed": False,
            "attempts": 0,
        })
    if not rows:
        return _error(400, "VALIDATION_ERROR", "没有有效的知识点")

    from app.tools.profile_merge import PROFILE_LOCK
    with PROFILE_LOCK, _repository.transaction():
        profile = _repository.get("profiles", user_id) or {"userId": user_id}
        existing = {r["knowledgePointId"]: r for r in profile.get("mastery", [])}
        for row in rows:
            existing.setdefault(row["knowledgePointId"], row)
        profile["mastery"] = list(existing.values())
        profile["courseName"] = course or profile.get("courseName") or ""
        profile["goal"] = goal or profile.get("goal") or ""
        profile["examDate"] = exam_date or profile.get("examDate") or ""
        if course:
            if goal:
                profile["courseGoals"] = {**(profile.get("courseGoals") or {}), course: goal}
            if exam_date:
                profile["courseExams"] = {**(profile.get("courseExams") or {}), course: exam_date}
        profile["profileVersion"] = int(profile.get("profileVersion") or 0) + 1
        profile["updatedAt"] = datetime.now(timezone.utc).isoformat()
        _repository.save("profiles", user_id, profile)

    return jsonify({"ok": True, "profileVersion": profile["profileVersion"],
                    "knowledgePointCount": len(rows),
                    "nextStep": "先做一组短测，掌握度才会有真实值"})


@agentarts_api.get("/api/v2/agent/catalog")
def catalog_list():
    """课程 + 知识点目录（用户可维护）。"""
    user_id = current_user_id() or resolve_user_id(None)
    from app.services import catalog, knowledge_registry
    _ensure_registry_bootstrapped(knowledge_registry)
    course = str(request.args.get("course") or "").strip()
    return jsonify({"courses": catalog.list_courses(_repository, user_id),
                    "points": catalog.list_points(_repository, user_id, course),
                    # 未归类条目：题库初始化时没有 course，提示用户归入某门课
                    "unassigned": catalog.unassigned_points(_repository)})


@agentarts_api.post("/api/v2/agent/courses")
def course_save():
    body = request.get_json(silent=True) or {}
    user_id = current_user_id() or resolve_user_id(None)
    from app.services import ark_rewards, catalog
    old_name = str(body.get("oldName") or "")
    name = str(body.get("courseName") or "").strip()[:60]
    try:
        with _workspace_transaction(user_id) as repo:
            known = {ark_rewards.stable_label(row["courseName"]) for row in catalog.list_courses(repo, user_id)}
            saved = catalog.save_course(repo, user_id, name, body.get("examDate") or "",
                                        old_name=old_name, priority=body.get("priority") or "")
            reward = (ark_rewards.course_reward(repo, user_id, name)
                      if not old_name and ark_rewards.stable_label(name) not in known else None)
    except ValueError as error:
        return _error(400, "VALIDATION_ERROR", str(error))
    courses = catalog.list_courses(_repository, user_id)
    result = dict(ok=True, course=saved, courses=courses,
                  recommendCourses=[name] if any(row["courseName"] == name and not row["pointCount"]
                                                  for row in courses) else [])
    if reward:
        result["rewards"] = [reward]
    return jsonify(result)


@agentarts_api.delete("/api/v2/agent/courses/<path:course_name>")
def course_delete(course_name: str):
    user_id = current_user_id() or resolve_user_id(None)
    from app.services import catalog
    with _workspace_transaction(user_id) as repo:
        ok = catalog.delete_course(repo, user_id, course_name)
    return jsonify({"ok": ok}), (200 if ok else 404)


@agentarts_api.post("/api/v2/agent/points")
def points_add():
    """批量创建知识点并加入学习范围（一行一个）。已存在的会自动复用。"""
    body = request.get_json(silent=True) or {}
    user_id = current_user_id() or resolve_user_id(None)
    names = body.get("names")
    if isinstance(names, str):
        names = [line for line in names.replace(",", "\n").replace("，", "\n").splitlines()]
    if not isinstance(names, list) or not names:
        return _error(400, "VALIDATION_ERROR", "names 不能为空")
    from app.services import catalog, knowledge_registry
    _ensure_registry_bootstrapped(knowledge_registry)
    course = str(body.get("courseName") or "").strip()
    try:
        with _workspace_transaction(user_id) as repo:
            if body.get("requireCourse") is True and not any(
                row["courseName"] == course for row in catalog.list_courses(repo, user_id)
            ):
                return _error(409, "CONFLICT", "课程已删除或改名，请重新选择课程")
            result = catalog.upsert_points(repo, user_id, course, names)
    except ValueError as error:
        return _error(400, "VALIDATION_ERROR", str(error))
    return jsonify({"ok": True, **result,
                    "points": catalog.list_points(_repository, user_id, course)})


@agentarts_api.patch("/api/v2/agent/points/<kp_id>")
def points_rename(kp_id: str):
    body = request.get_json(silent=True) or {}
    user_id = current_user_id() or resolve_user_id(None)
    from app.services import catalog
    ok = False
    if body.get("name"):
        ok = catalog.rename_point(_repository, user_id, kp_id, body.get("name"))
    if body.get("courseName"):
        # 把未归类的知识点挂到某门课下
        ok = catalog.assign_course(_repository, user_id, kp_id, body.get("courseName")) or ok
    return jsonify({"ok": ok}), (200 if ok else 404)


@agentarts_api.delete("/api/v2/agent/points/<kp_id>")
def points_remove(kp_id: str):
    user_id = current_user_id() or resolve_user_id(None)
    from app.services import catalog
    ok = catalog.remove_point(_repository, user_id, kp_id)
    return jsonify({"ok": ok}), (200 if ok else 404)


@agentarts_api.post("/api/v2/agent/schedule")
def import_schedule():
    """导入课程表：截图识别或直接给课程列表，落库到 `courses`。"""
    body = _payload()
    user_id = current_user_id() or resolve_user_id(None)

    from app.services import ark_rewards, catalog, study_import

    courses = body.get("courses")
    if isinstance(courses, list) and courses:
        normalized = []
        for item in courses:
            course = {"courseName": item} if isinstance(item, str) else item
            if not isinstance(course, dict):
                continue
            name = course.get("courseName")
            if isinstance(name, str) and name.strip():
                normalized.append({
                    "courseName": name.strip(),
                    "examDate": str(course.get("examDate") or "").strip(),
                    "priority": str(course.get("priority") or "中").strip(),
                })
        if not normalized:
            return _error(400, "VALIDATION_ERROR", "请至少填写一门有效课程")
    else:
        image = body.get("imageBase64") or body.get("image") or ""
        result = study_import.recognize_schedule(image)
        if not result.get("ok"):
            return jsonify({"errorCode": result.get("error_code"),
                            "message": result.get("message"),
                            "fallback": False}), 400
        normalized = result["courses"]

    with _workspace_transaction(user_id) as repo:
        known = {ark_rewards.stable_label(row["courseName"]) for row in catalog.list_courses(repo, user_id)}
        saved = study_import.save_courses(repo, user_id, normalized)
        rewards = [reward for row in normalized if ark_rewards.stable_label(row["courseName"]) not in known
                   if (reward := ark_rewards.course_reward(repo, user_id, row["courseName"]))]
        empty_courses = {row["courseName"] for row in catalog.list_courses(repo, user_id) if not row["pointCount"]}
        recommend_courses = list(dict.fromkeys(row["courseName"] for row in normalized
                                               if row["courseName"] in empty_courses))
        result = dict(ok=True, saved=saved, courses=study_import.courses_of(repo, user_id),
                      recommendCourses=recommend_courses)
        if rewards:
            result["rewards"] = rewards
    return jsonify(result)


@agentarts_api.post("/api/v2/agent/deadlines")
def import_deadlines():
    """导入作业/考试 DDL。文本解析是确定性的，不调模型（避免编日期）。"""
    body = _payload()
    user_id = current_user_id() or resolve_user_id(None)

    from app.services import study_import

    items = body.get("items")
    skipped: list[str] = []
    if not (isinstance(items, list) and items):
        parsed = study_import.parse_deadlines(body.get("text") or "")
        items, skipped = parsed["items"], parsed["skipped"]
    from app.services import ark_rewards, plan_review
    if len(items) > 300:
        return _error(400, "VALIDATION_ERROR", "每次最多导入300个截止日期")
    changes = []
    with _workspace_transaction(user_id) as repo:
        saved = study_import.save_deadlines(repo, user_id, items, changes=changes)
        if not saved:
            return _error(400, "VALIDATION_ERROR", "请填写有效的标题与日期，例如：数据结构 作业3 2026-12-01")
        if changes:
            facts = plan_review.deadline_facts(plan_review.current_plan(repo, user_id), changes)
            record = plan_review.prepare(repo, user_id, "deadline", facts)
        else:
            record = plan_review.latest(repo, user_id)
        result = dict(ok=True, saved=saved, skipped=skipped, deadlines=study_import.upcoming(repo, user_id),
                      review=plan_review.public(record))
        rewards = [reward for change in changes if not change["previousDueDate"]
                   if (reward := ark_rewards.award(repo, user_id, "task_added", change["deadlineId"], change["title"]))]
        if rewards:
            result["rewards"] = rewards
    if changes and record["facts"].get("deadlines"):
        result["evaluation"] = _review_committed_event(user_id, result["review"],
            {"deadlineChanges": [{k: r.get(k) for k in
                                  ("deadlineId", "title", "courseName", "dueDate", "previousDueDate")} for r in changes]})
        result["review"]["evaluation"] = result["evaluation"]
    return jsonify(result)


@agentarts_api.get("/api/v2/agent/study")
def study_overview():
    """课程与 DDL 概览，供页面显示"已导入什么"。"""
    user_id = current_user_id() or resolve_user_id(None)
    from app.services.ict_context import study_context
    context = study_context(_repository, user_id)
    courses = [{k: row[k] for k in ("courseName", "examDate", "priority")} for row in context["courses"]]
    return jsonify({"courses": courses, "deadlines": context["deadlines"]})


@agentarts_api.get("/api/v2/agent/wrongbook")
def wrongbook_list():
    """错题本列表（倒序，最近错的在前）。"""
    user_id = current_user_id() or resolve_user_id(None)
    from app.services import wrongbook
    return jsonify({"items": wrongbook.listing(_repository, user_id),
                    "total": wrongbook.count(_repository, user_id)})


@agentarts_api.post("/api/v2/agent/wrongbook")
def wrongbook_add():
    """手动加入错题本（拍题确认做错、或用户自己说"记一下"）。

    只记录、不动掌握度：掌握度的调整走 `record_wrong_question` 或判分，
    这里再加一次就会重复扣分。
    """
    body = request.get_json(silent=True) or {}
    user_id = current_user_id() or resolve_user_id(None)
    from app.services import wrongbook

    stem = str(body.get("stem") or "").strip()
    if len(stem) < 4:
        return _error(400, "VALIDATION_ERROR", "缺少题干（stem）")
    row = wrongbook.record(_repository, user_id, {
        "exerciseId": body.get("exerciseId"),
        "stem": stem,
        "knowledgePointId": body.get("knowledgePointId"),
        "knowledgePointName": body.get("knowledgePointName"),
        "answer": body.get("answer"),
        "correctAnswer": body.get("correctAnswer"),
        "reason": body.get("reason"),
        "sources": body.get("sources") or [],
        "sourceType": body.get("sourceType") or "manual",
    })
    return jsonify({"ok": True, "exerciseId": row["exerciseId"],
                    "wrongCount": row["wrongCount"],
                    "total": wrongbook.count(_repository, user_id)})


@agentarts_api.delete("/api/v2/agent/wrongbook/<exercise_id>")
def wrongbook_delete(exercise_id: str):
    user_id = current_user_id() or resolve_user_id(None)
    from app.services import wrongbook
    ok = wrongbook.remove(_repository, user_id, exercise_id)
    return jsonify({"ok": ok, "total": wrongbook.count(_repository, user_id)}), (200 if ok else 404)


@agentarts_api.get("/api/v2/agent/knowledge")
def knowledge_evidence():
    """把检索命中的资料片段给前端，用于"引用可点开"。

    浏览器不能直连 MCP（需要 MCP_API_KEY），所以由网关代调、只回传脱敏结果。
    """
    query = str(request.args.get("q") or "").strip()
    try:
        top_k = int(request.args.get("topK") or 5)
    except (TypeError, ValueError):
        top_k = 5

    from app.services import course_materials
    owner = resolve_user_id(request.args.get("userId"))
    course = (request.args.get('courseName') or request.args.get('course') or '').strip()
    try:
        return jsonify(course_materials.search(_repository, owner, query[:200], course,
                                               request.args.get('kbId', '').strip(), top_k))
    except LookupError as invalid:
        return _error(404, "NOT_FOUND", str(invalid))


# ------------------------------------------------------------------ 练习闭环
@agentarts_api.post("/api/v2/agent/short-quiz")
def course_short_quiz():
    from app.api.exercises import _EXERCISE_BANK
    from app.services.short_quiz import draw

    course = _payload().get("courseName")
    if not isinstance(course, str) or not 0 < len(course.strip()) <= 60:
        return _error(400, "VALIDATION_ERROR", "请先选择一门课程")
    return jsonify(draw(_repository, resolve_user_id(None), course.strip(), _EXERCISE_BANK))


@agentarts_api.get("/api/v2/agent/exercises")
def recent_exercises():
    """最近生成的题目（不含答案键），给页面渲染成可点的练习卡。"""
    from app.services.workbench_history import public_exercise
    user_id = current_user_id() or resolve_user_id(None)
    try:
        limit = max(1, min(int(request.args.get("limit") or 6), 20))
    except (TypeError, ValueError):
        limit = 6

    rows = [row for row in (_repository.list("exercises") if _repository else [])
            if isinstance(row, dict) and row.get("userId") == user_id]
    rows.sort(key=lambda row: str(row.get("createdAt") or ""), reverse=True)

    items = [public_exercise(row) for row in rows[:limit]]
    return jsonify({"exercises": items, "total": len(rows)})


def _platform_review(prompt: str, session_key: str, result_text: str = "",
                     facts: dict | None = None) -> dict:
    """Ask the cloud controller to interpret a committed result. Keep its actual trace."""
    config = _cfg()
    if not config.ready():
        return {"ok": False, "errorCode": "AGENTARTS_CONFIG_INCOMPLETE",
                "message": config.blocking_reason()}
    user_id = resolve_user_id(None)
    fields = dict(facts or {})
    trigger = fields.get("trigger", "assessment")
    session = store.bind_session(_repository, user_id=user_id,
                                 chat_session_id=session_key[:80] + "-" + store.new_run_id(),
                                 agent_id=config.agent_id, purpose="review",
                                 course_name=str(fields.get("courseName") or ""))
    run = store.start_run(_repository, conversation_id=session["conversationId"], user_id=user_id,
                          chat_session_id=session["chatSessionId"], agent_id=config.agent_id)
    run_id = run["runId"]
    fields.update(sessionRef=session["sessionRef"], resultText=result_text[:1500], trigger=trigger)
    events = [{"type": "review_triggered", "trigger": trigger,
               "submissionId": fields.get("submissionId"), "planVersion": fields.get("planVersion")}]
    chunks, summary, final_text = [], "", ""
    terminal, error_code, message, platform_id = False, "", "", ""
    try:
        client = _cli()
        client.ensure_ready()
        for raw in client.run_agent(session["conversationId"], prompt, fields):
            platform_id = platform_id or _platform_run_id(raw)
            event = normalize(raw)
            kind = event["type"]
            events.append(event)
            if kind == "agent_message":
                chunks.append(event.get("delta", ""))
            elif kind == "run_summary":
                summary = event.get("text") or summary
            elif kind == "run_finished":
                terminal = True
                final_text = event.get("output") or final_text
            elif kind == "subagent_finished":
                summary = event.get("output") or summary
            elif kind == "run_failed":
                error_code, message = event.get("errorCode") or "PLATFORM_ERROR", event["message"]
                break
    except AgentArtsError as error:
        error_code, message = "AGENTARTS_UNAVAILABLE", str(error)[:200]
    except Exception as error:
        error_code, message = "REVIEW_FAILED", "平台评估未完成（%s）" % type(error).__name__
    answer = (final_text or summary or "".join(chunks)).strip()
    if not error_code and not terminal:
        error_code, message = "INCOMPLETE_STREAM", "平台响应提前结束"
    if not error_code and not answer:
        error_code, message = "EMPTY_REPLY", "平台已结束，但未返回评语"
    names = list(dict.fromkeys(e["name"] for e in events if e.get("type") == "tool_started"))
    store.append_events(_repository, run_id, events)
    store.finish_run(_repository, run_id, status="failed" if error_code else "completed",
                     reply=answer, tools=names, error=message, platform_run_id=platform_id)
    trace = {"runId": run_id, "conversationId": session["conversationId"], "platformRunId": platform_id}
    if error_code:
        return {"ok": False, "errorCode": error_code, "message": message, **trace}
    return {"ok": True, "text": answer, **trace}


@contextmanager
def _workspace_transaction(owner):
    from app.repositories.staged_repository import StagedRepository
    from app.tools.profile_merge import PROFILE_LOCK
    with PROFILE_LOCK, _repository.transaction(user_id=owner):
        staged = StagedRepository(_repository)
        yield staged
        staged.commit()


def _review_committed_event(owner, review, details):
    fields = dict(details, trigger=review["trigger"], planVersion=review["baseVersion"], review=review)
    prompt = ("请复核本次交卷，结合逐知识点结果说明下一步。本次答对数和题量只表示本次表现，"
              "newScore 为学情画像中的累计掌握度估计，不能将两者当成前后分数比较。请用知识点名称，勿展示内部字段。"
              if review["trigger"] == "assessment"
              else "作业截止日期已变更，请说明对当前计划的影响。")
    try:
        if review["trigger"] == "assessment" and "perKnowledgeResults" in fields:
            from app.services.workspace_grade import review_results
            fields["perKnowledgeResults"] = review_results(_repository, owner, fields["perKnowledgeResults"])
        evaluation = _platform_review(prompt, review["reviewId"], review["reason"], fields)
    except Exception as error:
        evaluation = dict(ok=False, errorCode="REVIEW_FAILED", message="平台评估未完成（%s）" % type(error).__name__)
    with _workspace_transaction(owner) as repo:
        record = repo.get("plan_reviews", review["reviewId"])
        if record:
            repo.save("plan_reviews", review["reviewId"], dict(record, evaluation=evaluation))
    return evaluation



def _dedupe_text(text: str) -> str:
    """去掉重复句子：平台有时把同一段点评发多次。"""
    import re as _re
    raw = str(text or "").strip()
    if not raw:
        return ""
    seen, out = set(), []
    for seg in _re.split(r"(?<=[。！？\n])", raw):
        key = seg.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(seg)
    return "".join(out).strip()


@agentarts_api.post("/api/v2/agent/grade")
def grade_answers():
    from app.services import workspace_grade
    owner = resolve_user_id(None)
    body = _payload()
    try:
        with _workspace_transaction(owner) as repo:
            result, key, fresh = workspace_grade.submit(repo, owner, body.get("submissionId"), body.get("answers"))
    except workspace_grade.GradeConflict as error:
        return _error(409, "CONFLICT", str(error))
    except LookupError as error:
        return _error(404, "NOT_FOUND", str(error))
    except ValueError as error:
        return _error(400, "VALIDATION_ERROR", str(error))
    if fresh:
        courses = {row["courseName"] for row in result["perQuestion"] if row.get("courseName")}
        scope = {"courseName": next(iter(courses))} if len(courses) == 1 else {}
        evaluation = _review_committed_event(owner, result["review"], {
            "submissionId": result["submissionId"], "score": result["score"],
            "perKnowledgeResults": result["mastery"], **scope})
        with _workspace_transaction(owner) as repo:
            record = repo.get("submissions", key)
            result.update(evaluation=evaluation, review=dict(result["review"], evaluation=evaluation))
            if evaluation.get("text"):
                result["reply"] += "\n平台评估：" + _dedupe_text(evaluation["text"])
            repo.save("submissions", key, dict(record, workspaceResult=result))
    return jsonify(result)


@agentarts_api.get("/api/v2/agent/plan-review")
def workspace_plan():
    from app.services import plan_review
    owner = resolve_user_id(None)
    with _repository.transaction(user_id=owner):
        return jsonify(plan_review.state(_repository, owner))


@agentarts_api.post("/api/v2/agent/plan-review/refresh")
def refresh_workspace_plan():
    from app.services import plan_review
    owner = resolve_user_id(None)
    with _workspace_transaction(owner) as repo:
        previous = plan_review.latest(repo, owner)
        if previous and previous["status"] in ("proposed", "needs_time"):
            if not plan_review.is_current(repo, owner, previous, plan_review.current_plan(repo, owner)):
                plan_review.prepare(repo, owner, previous["trigger"], previous["facts"], refreshing=True)
        result = plan_review.state(repo, owner)
    return jsonify(result)


@agentarts_api.post("/api/v2/agent/plan-review/<review_id>/accept")
def accept_workspace_plan(review_id):
    from app.services import plan_review
    owner = resolve_user_id(None)
    expected = _payload().get("expectedPlanVersion")
    if type(expected) is not int or expected < 0:
        return _error(400, "VALIDATION_ERROR", "请提供候选计划对应的原版本")
    try:
        with _workspace_transaction(owner) as repo:
            result = plan_review.accept(repo, owner, review_id, expected)
    except LookupError as error:
        return _error(404, "NOT_FOUND", str(error))
    except ValueError as error:
        return _error(409, "CONFLICT", str(error))
    return jsonify(result)


# ------------------------------------------------------------------ 状态
@agentarts_api.get("/demo")
def demo_page():
    """可视化 Demo 页面（单文件，无构建链）。

    放在网关而不是单独部署前端：演示时只暴露一个端口，少一个会挂的组件。
    """
    return send_from_directory(DEMO_DIR, "index.html")


# ------------------------------------------------------------------ 图片错题
@agentarts_api.post("/api/v2/agent/vision")
def vision_analyze():
    """把一张拍照题转成结构化文本。

    只做识别，不做诊断结论：识别出的题干由前端填进输入框，
    再由用户确认后走正常的云端诊断链路（见 wf-diagnosis）。
    这样"识别错"和"诊断错"在日志里能分开定位。
    """
    body = request.get_json(silent=True) or {}
    image = body.get("imageBase64") or body.get("image") or ""
    hint = str(body.get("hint") or "")

    from app.services import wrong_photo

    result = wrong_photo.analyze(image, hint)
    if not result.get("ok"):
        return jsonify({"fallback": False,
                        "errorCode": result.get("error_code"),
                        "message": result.get("message")}), 400
    payload = result["data"]
    payload["fallback"] = False
    return jsonify(payload)


@agentarts_api.get("/api/v2/agent/runtime")
def runtime_status():
    config = _cfg()
    payload = config.describe()
    payload["auth"] = _tokens.snapshot() if _tokens is not None else {"cached": False}
    payload["contractNote"] = "v2 端点暂不校验 X-API-Contract-Version，契约升到 v0.4 后统一"
    return jsonify(payload)


# ------------------------------------------------------------------ 反馈
@agentarts_api.post("/api/v2/agent/feedback")
def submit_feedback():
    data = _payload()
    rating = str(data.get("rating") or "").strip()
    if rating not in ("helpful", "unhelpful"):
        return _error(400, "BAD_REQUEST", "rating 只能是 helpful / unhelpful")

    run_id = str(data.get("runId") or "").strip()
    run = store.get_run(_repository, run_id) if run_id else None
    if not isinstance(run, dict):
        return _error(404, "NOT_FOUND", "run 不存在", details={"runId": run_id})

    user_id = current_user_id() or resolve_user_id(data.get("userId"))
    if not can_read_user(str(run.get("userId") or "")):
        return _error(404, "NOT_FOUND", "run 不存在", details={"runId": run_id})

    record = store.save_feedback(_repository, run_id=run_id, user_id=user_id, rating=rating,
                                note=str(data.get("note") or ""))
    return jsonify({"status": "ok", "feedbackId": record["feedbackId"]}), 201
