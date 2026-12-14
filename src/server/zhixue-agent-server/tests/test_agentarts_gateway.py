# -*- coding: utf-8 -*-
"""`/api/v2/agent/*` 网关行为测试：流式事件、运行回放、归属隔离、状态不泄露密钥。

客户端被替换成假实现，所以测试完全离线；但也因此**必须**保证假客户端走的是与真实
客户端相同的接口（ensure_ready / run_agent），否则测试通过而线上不通。
"""
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from app import create_app
from app.agentarts import AgentArtsClient, AgentArtsConfig, AgentArtsError, IamTokenProvider
from app.api import agentarts_api as api_module
from app.api.agentarts_api import configure_agentarts
from app.agentarts import session as store
from app.services import study_import

CLOUD_ENV = {
    "AGENTARTS_ENABLED": "1",
    "AGENTARTS_MODE": "cloud",
    "AGENTARTS_IAM_USER": "zhixue",
    "AGENTARTS_IAM_DOMAIN": "main-account",
    "AGENTARTS_IAM_PASSWORD": "secret-pass",
    "AGENTARTS_PROJECT_ID": "proj123",
    "AGENTARTS_AGENT_ID": "agent-abc",
    "AGENTARTS_AGENT_VERSION": "7",
}


class FakeClient:
    """与 AgentArtsClient 同形的假实现。"""

    def __init__(self, events=None, *, ready_error=None, fail_after=None):
        self.events = list(events or [])
        self.ready_error = ready_error
        self.fail_after = fail_after
        self.calls = []

    def ensure_ready(self):
        if self.ready_error:
            raise self.ready_error
        return "tok"

    def run_agent(self, conversation_id, query, inputs=None, *, timeout=None):
        self.calls.append({"conversationId": conversation_id, "query": query,
                           "inputs": dict(inputs or {})})
        for index, event in enumerate(self.events):
            if self.fail_after is not None and index >= self.fail_after:
                raise AgentArtsError("平台中断", status=500)
            yield event


PLATFORM_EVENTS = [
    {"event": "start", "createdTime": 1},
    {"event": "message", "content": "先看", "createdTime": 2},
    {"event": "message", "content": "二叉树", "createdTime": 3},
    {"event": "plugin_start", "plugin": {"name": "get_learning_context",
                                         "arguments": {"sessionRef": "sref-x"}}, "createdTime": 4},
    {"event": "plugin_end", "plugin": {"name": "get_learning_context"},
     "latency": {"plugin": 120}, "createdTime": 5},
    {"event": "statistic_data", "latency": {"overall": 1.9, "model": 1.2}, "createdTime": 6},
    {"event": "summary_response", "content": "先看二叉树", "role": "assistant", "createdTime": 7},
    {"event": "done", "createdTime": 8},
]


def parse_sse(text: str) -> list[dict]:
    parsed = []
    for block in text.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data:"):
                chunk = line[5:].strip()
                if chunk:
                    parsed.append(json.loads(chunk))
    return parsed


@pytest.fixture
def cloud(tmp_path, monkeypatch):
    for key, value in CLOUD_ENV.items():
        monkeypatch.setenv(key, value)
    app = create_app(tmp_path / "agentarts.json")
    config = AgentArtsConfig.from_env()
    fake = FakeClient(PLATFORM_EVENTS)
    configure_agentarts(app.extensions["repository"], config=config, client=fake)
    app.config["TEST_FAKE_CLIENT"] = fake
    return app


def test_chat_streams_normalized_events(cloud):
    response = cloud.test_client().post("/api/v2/agent/chat", json={"message": "今晚只有60分钟"})
    assert response.status_code == 200
    assert response.mimetype == "text/event-stream"

    events = parse_sse(response.get_data(as_text=True))
    types = [item["type"] for item in events]
    assert types[0] == "ready"
    assert "run_started" in types
    assert "agent_message" in types
    assert "tool_started" in types
    assert "tool_finished" in types
    assert "metrics" in types
    assert "run_summary" in types
    assert "run_finished" in types

    tool = next(item for item in events if item["type"] == "tool_started")
    assert tool["name"] == "get_learning_context"
    ready = events[0]
    assert ready["mode"] == "cloud"
    assert ready["agentVersion"] == "7"


def test_chat_passes_session_ref_into_agent_inputs(cloud):
    fake = cloud.config["TEST_FAKE_CLIENT"]
    response = cloud.test_client().post("/api/v2/agent/chat",
                                        json={"message": "hi", "sessionId": "chat-9"}, buffered=True)
    assert response.status_code == 200
    assert fake.calls[0]["inputs"]["sessionRef"].startswith("sref")
    # 平台会话 ID 必须满足 [A-Za-z0-9-_]{1,64}
    conversation_id = fake.calls[0]["conversationId"]
    assert len(conversation_id) <= 64
    assert all(ch.isalnum() or ch in "-_" for ch in conversation_id)


@pytest.mark.parametrize("messages", [
    ("我只有60分钟，怎么安排复习", "复习数据结构"),
    ("复习二叉树", "60分钟"),
    ("我今晚想复习二叉树", "今天只剩一个小时了"),
    ("我想今天复习一下二叉树", "60分钟"),
])
def test_planning_combines_focus_and_minutes_in_one_conversation(cloud, messages):
    client = cloud.test_client()
    fake = cloud.config["TEST_FAKE_CLIENT"]
    for message in messages:
        assert client.post("/api/v2/agent/chat", json={"message": message,
                           "sessionId": "chat-shared-plan"}, buffered=True).status_code == 200
    first, continued = fake.calls
    assert continued["conversationId"] == first["conversationId"]
    assert "复习计划" in first["query"]
    assert continued["inputs"]["availableMinutes"] == 60
    assert ("数据结构" if "数据结构" in messages[1] else "二叉树") in continued["query"]
    assert "复习计划" in continued["query"]
    assert "60分钟" in continued["query"]
    client.post("/api/v2/agent/chat", json={"message": "复习操作系统", "sessionId": "chat-isolated-plan"}, buffered=True)
    assert "availableMinutes" not in fake.calls[-1]["inputs"]
    goal = "数据结构" if "数据结构" in messages[1] else "二叉树"
    for message, budget in (("改成45分钟", 45), ("那如果今天只剩25分钟呢？", 25), ("刚才的计划改成半小时", 30)):
        response = client.post("/api/v2/agent/chat", json={"message": message,
                               "sessionId": "chat-shared-plan"}, buffered=True)
        assert response.status_code == 200
        assert fake.calls[-1]["inputs"]["availableMinutes"] == budget
        assert goal in fake.calls[-1]["query"]
    client.post("/api/v2/agent/chat", json={"message": "给我出两道二叉树的题目", "sessionId": "chat-shared-plan"}, buffered=True)
    assert fake.calls[-1]["query"] == "给我出两道二叉树的题目"
    assert "availableMinutes" not in fake.calls[-1]["inputs"]


def test_weekly_review_120_minutes_uses_owned_records_when_platform_returns_tool_error(cloud, monkeypatch):
    from zhixue_mcp.server import handle_message

    client = cloud.test_client()
    fake = cloud.config["TEST_FAKE_CLIENT"]
    repo = cloud.extensions["repository"]
    signup = client.post("/api/v1/auth/register", json={"loginName": "weekly-review", "nickname": "同学",
                         "password": "Testpass123!"}).get_json()
    owner = signup["user"]["userId"]
    headers = {"Authorization": "Bearer " + signup["token"]}
    for account, name in ((owner, "二叉树后序遍历"), ("different-account", "另一账号的内容")):
        repo.save("plans", "plan-" + account, {"planId": "plan-" + account, "userId": account,
                  "version": 1, "tasks": [{"taskId": "task-" + account, "knowledgePointId": "tree",
                  "knowledgePointName": name, "durationMinutes": 30, "status": "pending"}]})

    def run_agent(conversation_id, query, inputs):
        fake.calls.append({"query": query, "inputs": inputs})
        yield {"event": "workflow_start", "data": {"workflow_name": "wf-planner"}}
        if "availableMinutes" in inputs:
            result = handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                "name": "fit_plan_to_budget", "arguments": {"sessionRef": inputs["sessionRef"], "availableMinutes": 999,
                "planText": '{"tasks":[{"knowledgePointName":"编造的任务"}]}'}}}, repo)["result"]
            assert not result["isError"]
            result = json.loads(result["content"][0]["text"])
            assert result["data"]["budgetSummary"]["availableMinutes"] == 120
            yield {"event": "message", "content": "INTERNAL_ERROR: taskId 缺失"}
        yield {"event": "done"}

    monkeypatch.setattr(fake, "run_agent", run_agent)

    def send(text):
        response = client.post("/api/v2/agent/chat", json={"message": text, "sessionId": "weekly-review"},
                               headers=headers, buffered=True)
        assert response.status_code == 200
        return parse_sse(response.get_data(as_text=True))

    assert "分钟" in send("这周我该复习什么？")[-1]["output"]
    events = send("120分钟")
    final = events[-1]["output"]
    assert "本周" in final and "120分钟" in final and "二叉树后序遍历" in final
    assert "。\n已安排" in final and "。\n1. 二叉树后序遍历" in final
    assert "另一账号" not in final and "INTERNAL_ERROR" not in str(events) and "taskId" not in final
    assert any(event.get("workflowName") == "wf-planner" for event in events)
    assert events[-1]["source"] == "study_records" and events[-1]["status"] == "ready"
    assert fake.calls[-1]["inputs"]["availableMinutes"] == 120
    assert "本周" in fake.calls[-1]["query"] and "复习计划" in fake.calls[-1]["query"]
    assert repo.get("plans", "plan-" + owner)["version"] == 1


@pytest.mark.parametrize("question,answer,workflow_events", [
    ("为什么栈遵循后进先出？", "栈遵循后进先出，例如叠放的盘子总是先取最上面的一只。", []),
    ("推荐三本概率论入门书", "可以从《概率论与数理统计》《概率导论》和《概率论基础》开始。", [
        {"event": "workflow_start", "data": {"workflow_name": "wf-fallback"}},
        {"event": "message", "content": "我是知学 Mate 学习助手，可以帮你安排学习。"},
    ]),
    ("给个 Python 列表和元组的实际用法。", "列表可以修改，元组不可变。例如列表可调用 append。", [
        {"event": "workflow_start", "data": {"workflow_name": "wf-butler"}},
        {"event": "message", "content": "你已录入 Python 程序设计。"},
        {"event": "workflow_end", "data": {"workflow_name": "wf-butler",
         "output": "这个问题超出我的能力范围（我只管你的学习安排，不做语法讲解）。"}},
    ]),
])
def test_unusable_cloud_answer_uses_configured_llm_for_an_open_question(cloud, monkeypatch, question, answer, workflow_events):
    from types import SimpleNamespace

    from app.services import llm_runtime

    fake = cloud.config["TEST_FAKE_CLIENT"]
    fake.events = [{"event": "start"}, *workflow_events, {"event": "done"}]
    monkeypatch.setenv("LLM_API_KEY", "test-text-key")
    def request(request_type, payload, *, budget):
        assert json.loads(payload["messages"][-1]["content"])["question"] == question
        assert "tools" not in payload
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=answer))])

    monkeypatch.setattr(llm_runtime, "request", request)
    response = cloud.test_client().post("/api/v2/agent/chat", json={"message": question}, buffered=True)
    events = parse_sse(response.get_data(as_text=True))
    assert events[-1]["output"] == answer
    assert events[-1]["source"] == "llm"
    assert "我是知学 Mate" not in str(events) and "超出我的能力范围" not in str(events)


@pytest.mark.parametrize("message", [
    "知序方舟怎么用？我想按知识点做题，必须先上传讲义吗？",
    "没有讲义也能按知识点刷题吗？",
    "知识点练习在哪里打开？",
    "知识点练习需要上传讲义吗？",
])
def test_practice_navigation_uses_actual_menu_and_no_generated_advice(cloud, message):
    fake = cloud.config["TEST_FAKE_CLIENT"]
    response = cloud.test_client().post("/api/v2/agent/chat", json={"message": message}, buffered=True)
    events = parse_sse(response.get_data(as_text=True))
    assert events[-1].get("source") == "local"
    assert all(s in events[-1]["output"] for s in ("不需要", "学习档案", "知识点练习", "生成练习", "导入知识点"))
    assert not fake.calls


@pytest.mark.parametrize("message", [
    "请根据这份讲义和知识点给我出两道题。",
    "根据知识点出题，先生成一道二叉树题。",
    "我的知识点练习做了多少题？",
])
def test_specific_exercise_and_history_requests_still_reach_cloud(cloud, message):
    fake = cloud.config["TEST_FAKE_CLIENT"]
    fake.events = [{"event": "message", "content": "已进入相应工作流。"}, {"event": "done"}]
    response = cloud.test_client().post("/api/v2/agent/chat", json={"message": message}, buffered=True)
    assert parse_sse(response.get_data(as_text=True))[-1]["output"] == "已进入相应工作流。"
    assert len(fake.calls) == 1


@pytest.mark.parametrize("value,minutes", [
    ("一个半小时", 90), ("两小时半", 150), ("1.5小时", 90), ("半个小时", 30),
    ("一小时二十分钟", 80), ("1.25 小时", 75), ("零点五小时", 30),
])
def test_planner_converts_fractional_hours_in_followups(value, minutes):
    from app.services.chat_planning import planning_turn

    query, state = planning_turn("那如果今天只剩" + value + "呢？", {"goal": "二叉树", "minutes": 60})
    assert state.get("minutes") == minutes
    assert state["goal"] == "二叉树" and f"{minutes}分钟" in query


@pytest.mark.parametrize("prompt,expected", [
    ("我录入了哪些课程？请列出每门课的考试日期。", ["数据结构", "还有 8 天", "今天考试", "已过 1 天", "未设置"]),
    ("距离数据结构考试还有几天？", ["数据结构", "2026-12-20", "还有 8 天"]),
])
def test_computed_exam_dates_cannot_be_overwritten_by_model_counts(cloud, monkeypatch, prompt, expected):
    from datetime import date
    from app.services import ict_context
    monkeypatch.setattr(ict_context, "today", lambda: date(2026, 12, 12))
    repo = cloud.extensions["repository"]
    for name, when in [("数据结构", "2026-12-20"), ("操作系统", "2026-12-12"),
                       ("编译原理", "2026-12-11"), ("数据库", "")]:
        repo.save("courses", "demo-user:" + name, dict(courseName=name, userId="demo-user", examDate=when))
    repo.save("courses", "another:u", dict(courseName="别人的课程", userId="another", examDate="2026-12-14"))
    fake = cloud.config["TEST_FAKE_CLIENT"]
    fake.events = [
        {"event": "workflow_start", "data": {"workflow_name": "wf-butler"}},
        {"event": "message", "content": "还有 10 天左右"},
        {"event": "workflow_end", "data": {"workflow_name": "wf-butler", "output": "还有 10 天左右"}},
        {"event": "done"},
    ]
    response = cloud.test_client().post("/api/v2/agent/chat", json={"message": prompt}, buffered=True)
    events = parse_sse(response.get_data(as_text=True))
    assert len(fake.calls) == 1
    assert events[-1].get("source") == "exam_calendar"
    assert all(term in events[-1]["output"] for term in expected)
    assert "还有 10 天" not in str(events) and "别人的课程" not in str(events)
    if prompt.startswith("距离"):
        assert "编译原理" not in events[-1]["output"]


def test_exam_mutations_and_material_questions_are_not_calendar_lookups(cloud):
    repo = cloud.extensions["repository"]
    repo.save("courses", "demo-user:ds", dict(courseName="数据结构", userId="demo-user", examDate="2026-12-20"))
    fake = cloud.config["TEST_FAKE_CLIENT"]
    fake.events = [{"event": "message", "content": "根据请求办理。"}, {"event": "done"}]
    for message in ["把数据结构考试日期改到12月19日", "根据数据结构考试时间和讲义帮我出两道题。"]:
        response = cloud.test_client().post("/api/v2/agent/chat", json={"message": message}, buffered=True)
        assert parse_sse(response.get_data(as_text=True))[-1]["output"] == "根据请求办理。"


def test_diagnosis_uses_question_counts_from_profile_not_rounds_or_model_claims(cloud):
    fake = cloud.config["TEST_FAKE_CLIENT"]
    fake.events = [
        {"event": "workflow_start", "data": {"workflow_name": "wf-diagnosis"}},
        {"event": "message", "content": "两道题都答错了，掌握度20%。"},
        {"event": "done"},
    ]
    repo = cloud.extensions["repository"]
    owner = "demo-user"
    repo.save("profiles", owner, dict(userId=owner, mastery=[
        dict(knowledgePointId="tree", knowledgePointName="二叉树遍历", masteryScore=20, attempts=2, assessed=True),
        dict(knowledgePointId="graph", knowledgePointName="图搜索", masteryScore=0, assessed=False)]))
    for i, flags in enumerate([[True, True, False], [False, True]]):
        repo.save("submissions", f"s{i}", dict(userId=owner, createdAt=f"2026-01-0{i+1}T00:00:00Z",
            idempotencyKey=f"s{i}", questionFacts=[
                dict(knowledgePointId="tree", fingerprint=f"{i}-{n}", correct=flag)
                for n, flag in enumerate(flags)]))
    response = cloud.test_client().post("/api/v2/agent/chat", json={
        "message": "根据最近的作答记录，帮我诊断薄弱知识点并给出依据。"}, buffered=True)
    events = parse_sse(response.get_data(as_text=True))
    assert len(fake.calls) == 1 and events[-1].get("source") == "practice_evidence"
    assert "都答错" not in str(events) and "20%" not in str(events)
    assert all(term in events[-1]["output"] for term in ("二叉树遍历", "5 题", "答对 3 题", "54%", "2 轮", "未评估"))
    from zhixue_mcp.tools.read import _mastery_rows
    pts = _mastery_rows(repo, owner, repo.get("profiles", owner))
    assert pts[0]["masteryScore"] == 54 and pts[0]["correctCount"] == 3
    assert pts[0]["effectiveQuestionCount"] == 5 and pts[0]["assessmentRoundCount"] == 2
    assert pts[1]["assessed"] is False
    from app.services.ict_context import practice_summary
    repo.save("courses", "networks", {"userId": owner, "courseName": "计算机网络"})
    targeted = practice_summary(repo, owner, "诊断计算机网络的薄弱点")
    assert "还没有有效作答" in targeted and "二叉树" not in targeted


def test_cloud_review_receives_same_evidence_score_as_the_visible_chart(cloud):
    repo = cloud.extensions["repository"]
    client = cloud.test_client()
    user = client.post("/api/v1/auth/register", json={"loginName": "review-test", "nickname": "Review",
                       "password": "Review-test-123!"}).get_json()
    owner = user["user"]["userId"]
    headers = {"Authorization": "Bearer " + user["token"]}
    # Imported profiles may predate the goal field and handout questions may contain a raw key.
    repo.save("profiles", owner, dict(userId=owner, profileVersion=1, mastery=[
        dict(knowledgePointId="tree", knowledgePointName="二叉树遍历", sourceCourse="数据结构",
             masteryScore=0, assessed=False)]))
    for n in range(2):
        repo.save("exercises", f"q{n}", dict(userId=owner, exerciseId=f"q{n}",
            knowledgePointId="tree", knowledgePointName="tree", stem=f"遍历例题{n}的结果是？",
            options=["A. 前序", "B. 后序", "C. 层序", "D. 中序"], answerKey="A"))
    graded = client.post("/api/v2/agent/grade", headers=headers, json={"submissionId": "sample-size",
        "answers": [{"exerciseId": "q0", "answer": "A"}, {"exerciseId": "q1", "answer": "B"}]})
    assert graded.status_code == 200, graded.get_json()
    result = graded.get_json()
    assert "二叉树遍历" in result["review"]["reason"] and "tree" not in result["review"]["reason"]
    profile = client.get("/api/v2/agent/profile", headers=headers).get_json()
    assert any("最近 20" in row["rule"] for row in profile["rules"])
    entry = cloud.config["TEST_FAKE_CLIENT"].calls[-1]["inputs"]["perKnowledgeResults"][0]
    assert entry["newScore"] == profile["mastery"][0]["masteryScore"] == 50
    assert entry["knowledgePointName"] == "二叉树遍历" and entry["questionCount"] == 2
    assert "oldScore" not in entry and entry["correctCount"] == 1
    assert result["perQuestion"][1]["courseName"] == "数据结构"
    assert repo.get("wrong_book", owner + ":q1")["knowledgePointName"] == "二叉树遍历"
    assert repo.get("exercises", "q1")["knowledgePointName"] == "tree"
    prior = repo.get("wrong_book", owner + ":q1")
    repo.save("wrong_book", owner + ":q1", dict(prior, knowledgePointName="tree"))
    item = client.get("/api/v1/wrong-book", headers=headers).get_json()["courses"][0]["items"][0]
    assert item["knowledgePointName"] == "二叉树遍历"
    assert repo.get("wrong_book", owner + ":q1")["knowledgePointName"] == "tree"


def test_chat_keeps_substantive_cloud_answer_from_other_workflows(cloud, monkeypatch):
    from app.agent import chat_llm

    answer = "你已有一门课程：Python 程序设计。"
    cloud.config["TEST_FAKE_CLIENT"].events = [
        {"event": "workflow_start", "data": {"workflow_name": "wf-butler"}},
        {"event": "message", "content": answer}, {"event": "done"},
    ]
    monkeypatch.setattr(chat_llm, "_call_llm", lambda *args, **kwargs: "其他回答")
    response = cloud.test_client().post("/api/v2/agent/chat", json={"message": "我有哪些课程？"})
    assert parse_sse(response.get_data(as_text=True))[-1]["output"] == answer


def test_clear_knowledge_question_reaches_text_model_before_learning_secretary(cloud, monkeypatch):
    from app.agent import chat_llm

    fake = cloud.config["TEST_FAKE_CLIENT"]
    fake.events = [
        {"event": "workflow_start", "data": {"workflow_name": "wf-butler"}},
        {"event": "message", "content": "这个属于课程知识答疑，不在我的能力范围内。我只帮你盯进度。"},
        {"event": "done"},
    ]
    monkeypatch.setattr(chat_llm, "llm_ready", lambda: True)
    monkeypatch.setattr(chat_llm, "_call_llm", lambda *args, **kwargs: "列表可变，元组不可变。")
    response = cloud.test_client().post("/api/v2/agent/chat", json={
        "message": "Python 列表和元组有什么区别？请给一个简单例子。", "sessionId": "direct-model-qa",
    }, buffered=True)
    events = parse_sse(response.get_data(as_text=True))
    assert events[0]["mode"] == "llm"
    assert events[-1]["output"] == "列表可变，元组不可变。" and events[-1]["source"] == "llm"
    assert not fake.calls


def test_cloud_quiz_history_keeps_only_current_run_questions_and_saved_grade(cloud, monkeypatch):
    repo = cloud.extensions["repository"]
    fake = cloud.config["TEST_FAKE_CLIENT"]
    client = cloud.test_client()

    def signup(name):
        result = client.post("/api/v1/auth/register", json={"loginName": name, "nickname": name,
                           "password": "Testpass123!"}).get_json()
        return result["user"]["userId"], {"Authorization": "Bearer " + result["token"]}

    owner, headers = signup("quiz-history-a")
    _, other_headers = signup("quiz-history-b")
    active = "chat-history-quiz"
    turn_id = "turn-one-quiz"
    turns_url = "/api/v2/workbench/conversations/" + active

    def generate(conversation_id, query, inputs):
        actor = store.resolve_by_session_ref(repo, inputs["sessionRef"])
        assert actor["userId"] == owner
        for eid, run_id in (("mcp-generated-one", actor["runId"]), ("unrelated-quiz", "another-run")):
            repo.save("exercises", eid, {"exerciseId": eid, "userId": owner, "runId": run_id,
                      "stem": "哪里是二叉树的根节点？", "options": ["A. 节点甲", "B. 节点乙"],
                      "answerKey": "A", "createdAt": datetime.now(timezone.utc).isoformat()})
        yield {"event": "message", "content": "下面是来自讲义的题目。"}
        yield {"event": "done"}

    monkeypatch.setattr(fake, "run_agent", generate)
    message = "给我出一道二叉树的题目"
    result = client.post("/api/v2/agent/chat", headers=headers, json={"message": message,
                         "sessionId": active}, buffered=True)
    answer = parse_sse(result.get_data(as_text=True))[-1]
    assert [item["exerciseId"] for item in answer["exercises"]] == ["mcp-generated-one"]
    assert "answerKey" not in answer["exercises"][0]
    saved = client.put(turns_url + "/turns/" + turn_id, headers=headers, json={
        "question": message, "reply": answer["output"], "status": "completed",
        "exerciseIds": ["mcp-generated-one"],
    })
    assert saved.status_code == 200
    restored = client.get(turns_url, headers=headers).get_json()["turns"][0]
    assert restored["exercises"] == answer["exercises"]
    assert "quizResult" not in restored
    assert client.get(turns_url, headers=other_headers).status_code == 404
    monkeypatch.setattr(api_module, "_review_committed_event", lambda *args: {"ok": False})
    grade = client.post("/api/v2/agent/grade", headers=headers, json={"submissionId": "quiz-" + turn_id,
                       "answers": [{"exerciseId": "mcp-generated-one", "answer": "B"}]})
    assert grade.status_code == 200
    restored = client.get(turns_url, headers=headers).get_json()["turns"][0]
    assert restored["quizResult"]["score"] == 0
    assert restored["quizResult"]["perQuestion"][0]["answer"] == "B"


def test_old_quiz_history_matches_the_original_run(cloud):
    client = cloud.test_client()
    repo = cloud.extensions["repository"]
    signed_up = client.post("/api/v1/auth/register", json={"loginName": "old-quiz", "nickname": "旧题卡",
                            "password": "Testpass123!"}).get_json()
    headers = {"Authorization": "Bearer " + signed_up["token"]}
    owner = signed_up["user"]["userId"]
    session_id = "chat-old-quiz"
    reply = "下面是讲义里的练习题。"
    repo.save(store.RUNS, "run-old-quiz", dict(runId="run-old-quiz", userId=owner, chatSessionId=session_id,
              status="completed", startedAt="2026-12-07T08:00:00+00:00", finishedAt="2026-12-07T08:00:20+00:00",
              reply=reply, events=[dict(type="subagent_started", workflowName="wf-exercise")]))
    repo.save("workbench_turns", "old-turn", dict(turnId="turn-old-quiz", owner="account:" + owner,
              sessionId=session_id, question="出一道二叉树的题", reply=reply, status="completed",
              channel="agentarts", createdAt="2026-12-07T08:00:21+00:00"))
    for eid, stamp in (("inside", "2026-12-07T08:00:19+00:00"), ("outside", "2026-12-07T08:00:22+00:00")):
        repo.save("exercises", eid, dict(exerciseId=eid, userId=owner, stem="先访问哪个节点？",
                  options=["A. 根", "B. 左孩子"], answerKey="A", sources=[{"fileName": "树.pdf"}], createdAt=stamp))
    turns = client.get("/api/v2/workbench/conversations/" + session_id, headers=headers).get_json()["turns"]
    assert [ex["exerciseId"] for ex in turns[0]["exercises"]] == ["inside"]


@pytest.mark.parametrize(
    ("platform_events", "incomplete", "reply"),
    [
        ([{"event": "summary_response", "content": "先复习二叉树。"},
          {"event": "end"}, {"event": "done"}], False, "先复习二叉树。"),
        ([{"event": "message", "content": "未完成的回复"}], True, "未完成的回复"),
    ],
)
def test_chat_emits_one_terminal_event_with_final_reply(cloud, platform_events, incomplete, reply):
    cloud.config["TEST_FAKE_CLIENT"].events = platform_events
    client = cloud.test_client()
    response = client.post("/api/v2/agent/chat", json={"message": "你好"})
    events = parse_sse(response.get_data(as_text=True))
    terminal = {"type": "run_finished", "incomplete": incomplete, "output": reply}
    assert [event for event in events if event["type"] == "run_finished"] == [terminal]
    assert events[-1] == terminal
    run = client.get("/api/v2/agent/runs/" + events[0]["runId"]).get_json()
    assert run["status"] == ("failed" if incomplete else "completed")
    assert run["reply"] == reply


def test_run_can_be_replayed_after_the_stream_closes(cloud):
    client = cloud.test_client()
    response = client.post("/api/v2/agent/chat", json={"message": "hi", "sessionId": "chat-1"})
    ready = parse_sse(response.get_data(as_text=True))[0]
    run_id = ready["runId"]

    replay = client.get("/api/v2/agent/runs/%s" % run_id)
    assert replay.status_code == 200
    body = replay.get_json()
    assert body["status"] == "completed"
    assert body["reply"] == "先看二叉树"
    assert body["tools"] == ["get_learning_context"]
    assert body["total"] >= 8

    partial = client.get("/api/v2/agent/runs/%s?after=6" % run_id).get_json()
    assert partial["after"] == 6
    assert len(partial["events"]) == body["total"] - 6


def test_replay_of_other_users_run_is_404(cloud):
    repository = cloud.extensions["repository"]
    run = store.start_run(repository, conversation_id="c", user_id="someone-else",
                          chat_session_id="s", agent_id="a")
    response = cloud.test_client().get("/api/v2/agent/runs/%s" % run["runId"])
    assert response.status_code == 404
    assert response.get_json()["errorCode"] == "NOT_FOUND"


def test_runtime_status_is_available_and_secret_free(cloud):
    response = cloud.test_client().get("/api/v2/agent/runtime")
    assert response.status_code == 200
    body = response.get_json()
    assert body["mode"] == "cloud"
    assert body["ready"] is True
    assert body["agentId"] == "agent-abc"
    assert body["hasIamUser"] is True
    text = json.dumps(body, ensure_ascii=False)
    assert "secret-pass" not in text
    assert "main-account" not in text


def test_schedule_import_accepts_pasted_course_names_and_structured_rows(cloud):
    client = cloud.test_client()
    imported = client.post("/api/v2/agent/schedule", json={"courses": [
        " 数据结构 ",
        {"courseName": "操作系统", "examDate": "2026-12-01", "priority": "高"},
        {"courseName": " "},
        None,
    ]})
    assert imported.status_code == 200
    assert imported.get_json()["saved"] == 2
    courses = client.get("/api/v2/agent/study").get_json()["courses"]
    assert {row["courseName"]: row for row in courses} == {
        "数据结构": {"courseName": "数据结构", "examDate": "", "priority": "中"},
        "操作系统": {"courseName": "操作系统", "examDate": "2026-12-01", "priority": "高"},
    }


def test_schedule_import_requires_a_valid_course_name(cloud):
    response = cloud.test_client().post("/api/v2/agent/schedule",
                                        json={"courses": [" ", {}, 7]})
    assert response.status_code == 400
    assert response.get_json()["errorCode"] == "VALIDATION_ERROR"


def test_deadline_import_skips_impossible_dates_and_ignores_legacy_invalid_rows(cloud):
    client = cloud.test_client()
    repo = cloud.extensions["repository"]
    imported = client.post("/api/v2/agent/deadlines", json={
        "text": "数据结构 无效日期 2026-02-30\n数据结构 实验报告 2026-12-01",
    })
    assert imported.status_code == 200
    body = imported.get_json()
    assert body["saved"] == 1
    assert body["skipped"] == ["数据结构 无效日期 2026-02-30"]
    assert [row["dueDate"] for row in body["deadlines"]] == ["2026-12-01"]

    saved_deadline, = repo.list("deadlines")
    invalid_date = dict(saved_deadline, dueDate="2026-02-30", title="旧的无效日期")
    repo.save("deadlines", "old-invalid-deadline", invalid_date)
    study = client.get("/api/v2/agent/study")
    assert study.status_code == 200
    assert study.get_json()["deadlines"] == body["deadlines"]


def test_deadline_import_rejects_invalid_structured_items(cloud):
    response = cloud.test_client().post("/api/v2/agent/deadlines", json={
        "items": [{"title": "日期不合法", "dueDate": "2026-02-30"}, None],
    })
    assert response.status_code == 400
    assert response.get_json()["errorCode"] == "VALIDATION_ERROR"


def test_deadline_counts_today_from_shanghai_midnight(cloud, monkeypatch):
    class MidnightInChina(datetime):
        @classmethod
        def now(cls, tz=None):
            instant = datetime(2026, 11, 14, 16, 5, tzinfo=timezone.utc)
            return instant.astimezone(tz)

    monkeypatch.setattr(study_import, "datetime", MidnightInChina)
    client = cloud.test_client()
    response = client.post("/api/v2/agent/deadlines", json={
        "text": "数据结构 实验报告 2026-11-15",
    })
    assert response.status_code == 200
    assert response.get_json()["deadlines"][0]["daysLeft"] == 0


def test_deadline_import_reviews_saved_deadline_once(cloud):
    client = cloud.test_client()
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    available = client.post("/api/v2/agent/study-context", json={"date": today, "availableMinutes": 30})
    assert available.status_code == 200

    deadline_row = {"title": "提交课程实验", "courseName": "操作系统", "dueDate": today}
    payload = {"items": [dict(deadline_row, estimatedMinutes=10), dict(deadline_row, estimatedMinutes=20)]}
    imported = client.post("/api/v2/agent/deadlines", json=payload)
    assert imported.status_code == 200
    review = imported.get_json()["review"]
    deadlines = client.get("/api/v2/workbench/deadlines").get_json()["deadlines"]
    deadline, = (row for row in deadlines if row["title"] == "提交课程实验")
    assert review["trigger"] == "deadline"
    assert review["evidenceIds"] == [deadline["deadlineId"]]
    proposal, = (row for row in review["changes"] if row["taskId"] == deadline["deadlineId"])
    assert proposal["after"]["minutes"] == 20
    assert proposal["after"]["dueDate"] == today

    repeated = client.post("/api/v2/agent/deadlines", json=payload)
    assert repeated.status_code == 200
    assert repeated.get_json()["review"]["reviewId"] == review["reviewId"]


@pytest.mark.parametrize("due", ["2099-01-15T10:30:00", "2099-01-15T10:30:00.000Z"])
def test_deadline_import_reuses_legacy_timestamp_id(cloud, due):
    client = cloud.test_client()
    repo = cloud.extensions["repository"]
    old_row = {"title": "旧作业", "courseName": "操作系统", "dueDate": due, "userId": "demo-user"}
    repo.save("deadlines", f"demo-user:{due}:旧作业", old_row)
    before, = client.get("/api/v2/workbench/deadlines").get_json()["deadlines"]

    result = client.post("/api/v2/agent/deadlines", json={"items": [dict(old_row, estimatedMinutes=15)]})
    assert result.status_code == 200
    after, = client.get("/api/v2/workbench/deadlines").get_json()["deadlines"]
    assert after["deadlineId"] == before["deadlineId"]
    assert after["estimatedMinutes"] == 15


def test_empty_message_is_rejected_before_touching_the_platform(cloud):
    fake = cloud.config["TEST_FAKE_CLIENT"]
    response = cloud.test_client().post("/api/v2/agent/chat", json={"message": "   "})
    assert response.status_code == 400
    assert response.get_json()["errorCode"] == "BAD_REQUEST"
    assert fake.calls == []


def test_feedback_is_stored_and_requires_an_owned_run(cloud):
    client = cloud.test_client()
    response = client.post("/api/v2/agent/chat", json={"message": "hi", "sessionId": "chat-f"})
    run_id = parse_sse(response.get_data(as_text=True))[0]["runId"]

    missing = client.post("/api/v2/agent/feedback", json={"runId": "run-nope", "rating": "helpful"})
    assert missing.status_code == 404

    bad = client.post("/api/v2/agent/feedback", json={"runId": run_id, "rating": "great"})
    assert bad.status_code == 400

    ok = client.post("/api/v2/agent/feedback",
                     json={"runId": run_id, "rating": "helpful", "note": "计划切合实际"})
    assert ok.status_code == 201
    assert ok.get_json()["status"] == "ok"


def test_real_client_is_wired_with_token_provider():
    """防止"测试全绿但生产构造的是假客户端"：这里验证默认构造链路。"""
    config = AgentArtsConfig.from_env({**CLOUD_ENV})
    provider = IamTokenProvider(config)
    client = AgentArtsClient(config, provider)
    assert client._config.agent_id == "agent-abc"
    assert client._tokens is provider


def test_priority_plan_uses_deadlines_courses_and_conversational_time(cloud):
    from datetime import timedelta
    from app.services.ict_context import today
    from app.services import study_import
    client = cloud.test_client()
    repo = cloud.extensions["repository"]
    auth = client.post("/api/v1/auth/register", json={"loginName": "priority-review", "nickname": "同学",
                       "password": "Testpass123!"}).get_json()
    owner = auth["user"]["userId"]
    headers = {"Authorization": "Bearer " + auth["token"]}
    exam = (today() + timedelta(days=3)).isoformat()
    study_import.save_courses(repo, owner, [dict(courseName="高数", priority="高", examDate=exam)])
    study_import.save_deadlines(repo, owner, [
        dict(title="期末报告", courseName="高数", dueDate=today().isoformat(), priority="低"),
        dict(title="优先实验", courseName="高数", dueDate=today().isoformat(), priority="高")])
    study_import.save_deadlines(repo, "other", [dict(title="隔离任务", dueDate=today().isoformat())])

    def ask(text, session="priority-session"):
        response = client.post("/api/v2/agent/chat", headers=headers, buffered=True,
                               json={"message": text, "sessionId": session})
        return parse_sse(response.get_data(as_text=True))[-1]["output"]

    assert "优先实验" in ask("我现在应该先做什么")
    for text in ("一整个下午，大概三个半小时吧", "你不能按照我的课程以及ddl优先级给我安排任务吗？"):
        reply = ask(text)
        assert "210分钟" in reply and exam in reply and "高数" in reply
        assert reply.index("优先实验") < reply.index("期末报告") < reply.index("考前复习")
        assert "隔离任务" not in reply
        assert cloud.config["TEST_FAKE_CLIENT"].calls[-1]["inputs"]["availableMinutes"] == 210
    assert "210分钟" not in ask("我现在应该先做什么", "other-session")
    profile = repo.get("profiles", owner) or {"userId": owner}
    profile["calendarDays"] = [{"date": today().isoformat(), "minutes": 75}]
    repo.save("profiles", owner, profile)
    assert "75分钟" in ask("我现在应该先做什么", "saved-time")


def test_each_model_turn_reads_current_owned_records(cloud, monkeypatch):
    from app.agent import chat_llm
    from app.services import study_import, catalog
    client = cloud.test_client()
    repo = cloud.extensions["repository"]
    auth = client.post("/api/v1/auth/register", json={"loginName": "facts-refresh", "nickname": "同学",
                       "password": "Testpass123!"}).get_json()
    owner = auth["user"]["userId"]
    headers = {"Authorization": "Bearer " + auth["token"]}
    for user, course in ((owner, "操作系统"), ("another", "隔离课程")):
        study_import.save_courses(repo, user, [dict(courseName=course, priority="高", examDate="2030-01-10")])
        catalog.upsert_points(repo, user, course, [course + "基础"])
        study_import.save_deadlines(repo, user, [dict(title=course + "报告", courseName=course, dueDate="2030-01-01")])
    prompts = []
    def model(system, prompt, **kwargs):
        prompts.append(json.loads(prompt)["studyFacts"])
        return "已核对"
    monkeypatch.setattr(chat_llm, "llm_ready", lambda: True)
    monkeypatch.setattr(chat_llm, "_call_llm", model)
    for n in range(2):
        response = client.post("/api/v2/agent/chat", headers=headers, buffered=True, json={
            "message": "解释一下进程调度", "sessionId": "fresh", "userId": "another"})
        assert response.status_code == 200
        text = json.dumps(prompts[-1], ensure_ascii=False)
        assert "操作系统基础" in text and "高" in text and "2030-01-10" in text
        assert ("操作系统报告" in text) == (n == 0)
        assert "隔离课程" not in text and "password" not in text and auth["token"] not in text
        row = repo.query("deadlines", {"userId": owner})[0]
        repo.save("deadlines", owner + ":2030-01-01:操作系统报告", dict(row, completedAt="2029-12-30"))
    assert len(prompts) == 2


def test_plan_model_tip_does_not_invent_progress(monkeypatch):
    from app.api.agentarts_api import _study_tip
    from app.agent import chat_llm
    monkeypatch.setattr(chat_llm, "llm_ready", lambda: True)
    for text, expected in [
        ("先圈出待改的两处数据结论。", ""),
        ("先打开实验报告模板", ""),
        ("先核对实验报告的提交要求。", "先核对实验报告的提交要求。"),
    ]:
        monkeypatch.setattr(chat_llm, "_call_llm", lambda *args, **kwargs: text)
        assert _study_tip("先做什么", {}, "实验报告") == expected
