# -*- coding: utf-8 -*-
"""MCP 工具层测试（pytest 版）。

与 `tools/verify_agentarts_s3.py` 的分工：
* 那个脚本是**端到端**：真起 HTTP、真发 JSON-RPC，用来证明"平台能发现并调用"。
* 这里是**单元级**：直接对 registry 发工具调用，用来快速定位是哪个工具坏了。

两者数据都落在临时目录，不碰开发库。
"""
import pytest

from zhixue_mcp import envelope
from zhixue_mcp.registry import ToolContext
from zhixue_mcp.tools import build_registry


class MemoryRepository:
    def __init__(self):
        self.data = {}

    def get(self, collection, item_id):
        return self.data.get((collection, item_id))

    def save(self, collection, item_id, value):
        self.data[(collection, item_id)] = dict(value)

    def list(self, collection):
        return [dict(value) for (name, _), value in self.data.items() if name == collection]


SESSION_REF = "sref-unit-test"


@pytest.fixture
def repo():
    repository = MemoryRepository()
    repository.save("agentarts_sessions", "conv-unit", {
        "conversationId": "conv-unit", "userId": "u-unit", "chatSessionId": "chat-unit",
        "agentId": "agent-unit", "sessionRef": SESSION_REF,
    })
    repository.save("profiles", "u-unit", {
        "userId": "u-unit", "goal": "期末复习", "examDate": "2027-01-10",
        "profileVersion": 1,
        "mastery": [{"knowledgePointId": "tree", "knowledgePointName": "树",
                     "masteryScore": 42, "source": "seed"}],
    })
    repository.save("exercises", "ex-1", {
        "exerciseId": "ex-1", "answerKey": "B", "knowledgePointId": "tree",
        "knowledgePointName": "树", "stem": "遍历顺序？", "options": ["A", "B"],
    })
    repository.save("plans", "plan-1", {
        "planId": "plan-1", "userId": "u-unit", "version": 1,
        "tasks": [{"taskId": "t1", "knowledgePointId": "tree",
                   "durationMinutes": 30, "status": "pending"}],
    })
    return repository


def call(repository, name, **arguments):
    registry = build_registry()
    context = ToolContext(repository=repository, user_id="",
                          session_ref=arguments.get("sessionRef", ""))
    return registry.call(name, arguments, context)


def test_mcp_calendar_uses_confirmed_dates_and_shanghai_day(repo, monkeypatch):
    from app.services import ict_context
    from datetime import date
    monkeypatch.setattr(ict_context, "today", lambda: date(2026, 12, 12))
    repo.save("courses", "ds", dict(userId="u-unit", courseName="数据结构", examDate="2026-12-22"))
    repo.save("courses", "old", dict(userId="u-unit", courseName="旧课", deleted=True))
    repo.save("courses", "other", dict(userId="other", courseName="私有课程"))
    profile = repo.get("profiles", "u-unit")
    repo.save("profiles", "u-unit", dict(profile, courseExams={"数据结构": "2026-12-20"}))
    data = call(repo, "get_learning_context", sessionRef=SESSION_REF)["data"]
    assert data["today"] == "2026-12-12"
    assert [c["courseName"] for c in data["courses"]] == ["数据结构"]
    assert data["courses"][0]["examDate"] == "2026-12-20"
    assert data["courses"][0]["daysUntilExam"] == 8


def test_registry_exposes_twelve_tools():
    registry = build_registry()
    assert len(registry.describe()) == 12
    assert set(registry.writes()) == {
        "save_learning_plan", "update_mastery", "request_replan", "record_wrong_question",
    }


def test_every_tool_requires_session_ref():
    registry = build_registry()
    for tool in registry.describe():
        assert "sessionRef" in tool["inputSchema"]["required"], tool["name"]


def test_forged_session_ref_is_rejected(repo):
    result = call(repo, "get_learning_context", sessionRef="sref-forged")
    assert result["ok"] is False
    assert result["errorCode"] == envelope.UNAUTHORIZED


def test_user_id_argument_is_refused(repo):
    result = call(repo, "get_learning_context", sessionRef=SESSION_REF, userId="victim")
    assert result["ok"] is False
    assert result["errorCode"] == envelope.VALIDATION_ERROR


def test_learning_context_reads_profile_and_plan(repo):
    result = call(repo, "get_learning_context", sessionRef=SESSION_REF)
    assert result["ok"] is True
    assert result["data"]["goal"] == "期末复习"
    assert result["data"]["plan"]["version"] == 1


def test_mcp_distinguishes_previous_assessments_from_unattempted_points(repo):
    profile = repo.get("profiles", "u-unit")
    profile["mastery"][0].update(assessed=False, masteryScore=0)
    profile["mastery"].append({"knowledgePointId": "graph", "masteryScore": 0, "assessed": False})
    profile["history"] = [{"knowledgePointId": "tree", "source": "assessment", "questionCount": 2}]
    repo.save("profiles", "u-unit", profile)

    evidence = call(repo, "get_learning_evidence", sessionRef=SESSION_REF)["data"]
    assert [(row["knowledgePointId"], row["attempts"]) for row in evidence["weakPoints"]] == [("tree", 1)]
    assert [row["knowledgePointId"] for row in evidence["untestedPoints"]] == ["graph"]
    context = call(repo, "get_learning_context", sessionRef=SESSION_REF)["data"]
    assert [row["knowledgePointId"] for row in context["weakPoints"]] == ["tree"]


def test_mcp_does_not_mark_strong_points_as_weak(repo):
    profile = repo.get("profiles", "u-unit")
    profile["mastery"][0].update(assessed=True, masteryScore=88, attempts=8)
    repo.save("profiles", "u-unit", profile)
    for tool in ("get_learning_context", "get_learning_evidence"):
        data = call(repo, tool, sessionRef=SESSION_REF)["data"]
        assert data["weakPoints"] == [] and data["untestedPoints"] == []
    assert data["hasEvidence"] is True


def test_material_quiz_retains_readable_name_course_and_verified_source(repo, monkeypatch):
    from types import SimpleNamespace
    from app.agent import exercise_gen
    from zhixue_mcp import business

    for kid, course in [("net", "计算机网络"), ("ds", "数据结构")]:
        repo.save("knowledge_bases", kid, dict(kbId=kid, userId="u-unit", courseName=course))
    repo.save("knowledge_points", "tree", dict(kpId="tree", name="二叉树遍历", aliases=["tree"]))
    calls = []
    def retrieve(repository, owner, term, kb):
        calls.append((owner, term, kb))
        return [dict(chunkId="p1", text="后序遍历先访问左子树，再访问右子树，最后访问根。")], ""
    def generate(term, count, sources):
        return [dict(exerciseId="m-1", knowledgePointId=term, knowledgePointName=term,
                     stem="后序遍历最后访问哪个结点？", answerKey="B", supportingQuote=sources[0]["text"])]
    monkeypatch.setattr(business, "grounded_exercises", lambda: SimpleNamespace(retrieve=retrieve, generate=generate))
    monkeypatch.setattr(exercise_gen, "generation_available", lambda: True)
    result = call(repo, "create_grounded_exercise", sessionRef=SESSION_REF, knowledgePointId="tree",
                  topic="请按数据结构讲义出一道二叉树遍历题。")
    assert result["ok"] and calls == [("u-unit", "二叉树遍历", "ds")]
    q = repo.get("exercises", "m-1")
    assert q["knowledgePointId"] == "tree" and q["knowledgePointName"] == "二叉树遍历"
    assert q["courseName"] == "数据结构" and q["supportingQuote"].startswith("后序遍历")
    assert "answerKey" not in result["data"]["exercises"][0]


def test_grading_uses_server_side_answer_keys(repo):
    result = call(repo, "grade_exercise", sessionRef=SESSION_REF,
                  answers=[{"exerciseId": "ex-1", "answer": "B"}],
                  answerKeys={"ex-1": "A"})
    assert result["ok"] is True
    assert result["data"]["score"] == 100


def test_grading_rejects_the_entire_round_if_one_question_is_not_owned(repo):
    repo.save("exercises", "private", dict(repo.get("exercises", "ex-1"), userId="another", exerciseId="private"))
    result = call(repo, "grade_exercise", sessionRef=SESSION_REF,
                  answers=[{"exerciseId": "ex-1", "answer": "B"}, {"exerciseId": "private", "answer": "A"}])
    assert not result["ok"] and result["errorCode"] == envelope.NOT_FOUND


def test_invalid_traversal_cannot_be_graded_by_mcp(repo):
    repo.save("exercises", "bad", {"exerciseId": "bad", "answerKey": "A", "userId": "u-unit",
        "stem": "二叉树的中序遍历是 DBEAFCG，后序遍历是 DEBGFCA，先序遍历是什么？",
        "options": ["A. ABDECFG", "B. ABDEFGC", "C. ABEDFCG", "D. ABDFECG"]})
    result = call(repo, "grade_exercise", sessionRef=SESSION_REF,
                  answers=[{"exerciseId": "bad", "answer": "A"}])
    assert not result["ok"] and result["errorCode"] == envelope.VALIDATION_ERROR


def test_plan_save_is_versioned_and_idempotent(repo):
    plan = {"planId": "plan-1", "tasks": [{"taskId": "t1", "status": "pending",
                                          "durationMinutes": 45}]}
    first = call(repo, "save_learning_plan", sessionRef=SESSION_REF, plan=plan,
                 expectedVersion=1, idempotencyKey="k1")
    assert first["ok"] is True and first["data"]["version"] == 2

    again = call(repo, "save_learning_plan", sessionRef=SESSION_REF, plan=plan,
                 expectedVersion=1, idempotencyKey="k1")
    assert again["data"]["version"] == 2
    assert again["details"]["replayed"] is True

    stale = call(repo, "save_learning_plan", sessionRef=SESSION_REF, plan=plan,
                 expectedVersion=1, idempotencyKey="k2")
    assert stale["ok"] is False and stale["errorCode"] == envelope.CONFLICT


def test_mastery_update_applies_documented_rule(repo):
    result = call(repo, "update_mastery", sessionRef=SESSION_REF,
                  updates=[{"knowledgePointId": "tree", "assessmentScore": 66.67}])
    assert result["ok"] is True
    assert result["data"]["mastery"][0]["newScore"] == 58


def test_budget_tool_defers_overflow(repo):
    plan = repo.get("plans", "plan-1")
    plan["tasks"].append({"taskId": "t2", "knowledgePointId": "b",
                          "durationMinutes": 30, "status": "pending"})
    repo.save("plans", "plan-1", plan)
    result = call(repo, "fit_plan_to_budget", sessionRef=SESSION_REF,
                  availableMinutes=30)
    assert result["ok"] is True
    assert len(result["data"]["plan"]["tasks"]) == 1
    assert len(result["data"]["plan"]["unscheduledTasks"]) == 1


def test_budget_tool_ignores_model_plan_without_task_ids(repo):
    repo.save("plans", "another-account", {"planId": "another-account", "userId": "other",
        "version": 9, "tasks": [{"taskId": "foreign", "knowledgePointId": "secret",
                                  "durationMinutes": 60, "status": "pending"}]})
    result = call(repo, "fit_plan_to_budget", sessionRef=SESSION_REF, availableMinutes=120,
                  planText='{"planId":"another-account","tasks":[{"knowledgePointName":"编造的任务"}]}')
    assert result["ok"] is True
    assert [task["taskId"] for task in result["data"]["plan"]["tasks"]] == ["t1"]
    assert result["data"]["budgetSummary"]["availableMinutes"] == 120
    assert repo.get("plans", "plan-1")["version"] == 1


def test_budget_tool_normalizes_legacy_recorded_tasks_without_inventing_duration(repo):
    plan = repo.get("plans", "plan-1")
    plan["tasks"] = [
        {"knowledgePointId": "tree", "title": "树", "durationMinutes": "30"},
        {"taskId": "unknown-time", "title": "未知时长", "baseDurationMinutes": "invalid"},
        {"taskId": "obsolete", "title": "已完成的任务", "durationMinutes": 20, "status": "done"},
    ]
    repo.save("plans", "plan-1", plan)
    result = call(repo, "fit_plan_to_budget", sessionRef=SESSION_REF, availableMinutes=30)["data"]
    assert [(row["taskId"], row["durationMinutes"], row["status"]) for row in result["plan"]["tasks"]] == [
        ("task-tree", 30, "pending")]
    assert [row["taskId"] for row in result["plan"]["unscheduledTasks"]] == ["unknown-time"]
    assert "任务时长未明确" in result["plan"]["unscheduledTasks"][0]["deferredReason"]


def test_unknown_tool_returns_not_found(repo):
    result = call(repo, "no_such_tool", sessionRef=SESSION_REF)
    assert result["ok"] is False
    assert result["errorCode"] == envelope.NOT_FOUND


def test_missing_required_argument_is_validation_error(repo):
    result = call(repo, "fit_plan_to_budget", sessionRef=SESSION_REF, plan={"tasks": []})
    assert result["ok"] is False
    assert result["errorCode"] == envelope.VALIDATION_ERROR
