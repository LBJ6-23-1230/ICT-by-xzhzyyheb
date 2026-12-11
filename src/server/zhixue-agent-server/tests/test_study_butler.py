from datetime import date
from types import SimpleNamespace

import pytest

from app import create_app
from app.agentarts import session
from app.api import agentarts_api
from app.services import ict_context
from zhixue_mcp.tools.read import get_learning_context


BUTLER = "/api/v2/workbench/butler"
CATALOG = "/api/v2/agent/catalog"


@pytest.fixture(params=["json", "sqlite"])
def workspace(tmp_path, monkeypatch, request):
    monkeypatch.setenv("DEMO_ENABLED", "1")
    monkeypatch.setenv("AGENTARTS_ENABLED", "0")
    if request.param == "sqlite":
        monkeypatch.setenv("ZHIXUE_DB", f"sqlite:{tmp_path / 'courses.sqlite'}")
    monkeypatch.setattr(ict_context, "today", lambda: date(2026, 12, 7))
    app = create_app(tmp_path / "butler.json")
    with app.test_client() as client:
        yield client, app.extensions["repository"]
    app.extensions["repository"].close()


def register(client, account):
    response = client.post("/api/v1/auth/register", json={
        "loginName": account, "nickname": account, "password": "Butler-test-75629",
    })
    assert response.status_code == 201
    record = response.get_json()
    return record["user"]["userId"], {"Authorization": "Bearer " + record["token"]}


def request(client, headers, **data):
    response = client.post(BUTLER, headers=headers, json=data)
    assert response.status_code == 200, response.get_json()
    assert response.headers["Cache-Control"] == "no-store"
    return response.get_json()


def courses(client, headers):
    return {row["courseName"]: row["examDate"]
            for row in client.get(CATALOG, headers=headers).get_json()["courses"]}


def test_one_sentence_saves_course_exam_and_reward_once(workspace):
    client, repo = workspace
    owner, headers = register(client, "butler-owner")
    _, other = register(client, "butler-other")
    message = "帮我加一门数据结构，2027年1月12日考试"

    assert client.post(BUTLER, json={"message": message}).status_code == 401
    saved = request(client, headers, message=message)
    assert saved["status"] == "saved"
    assert saved["course"] == {"courseName": "数据结构", "examDate": "2027-01-12"}
    assert saved["recommendCourses"] == ["数据结构"]
    assert saved["rewards"][0]["coins"] == 2
    assert request(client, headers, message=message)["status"] == "unchanged"
    assert courses(client, headers) == {"数据结构": "2027-01-12"}
    assert courses(client, other) == {}
    assert client.get("/api/v2/workbench/ark", headers=headers).get_json()["balance"] == 2
    assert ict_context.study_context(repo, owner)["courses"][0]["examDate"] == "2027-01-12"
    bound = session.bind_session(repo, user_id=owner, chat_session_id="butler-test",
                                 agent_id="test", purpose="student_chat")
    result = get_learning_context({"sessionRef": bound["sessionRef"]}, SimpleNamespace(repository=repo))
    assert result["ok"]
    assert result["data"]["courses"][0]["examDate"] == "2027-01-12"


def test_disambiguation_keeps_request_and_confirms_overwrite(workspace):
    client, repo = workspace
    owner, headers = register(client, "butler-owner")
    _, other = register(client, "butler-other")
    client.post("/api/v2/agent/schedule", headers=headers, json={"courses": [
        {"courseName": "高等数学（上）", "examDate": "2026-12-18", "priority": "高"},
        {"courseName": "高等数学（下）", "examDate": "2026-12-25"},
    ]})
    choice = request(client, headers, message="把高数考试改到下周三")
    assert choice["draft"]["kind"] == "choose_course"
    assert set(choice["draft"]["choices"]) == {"高等数学（上）", "高等数学（下）"}
    step = {"draftId": choice["draft"]["id"], "courseName": "高等数学（上）"}
    assert client.post(BUTLER, headers=other, json=step).status_code == 409
    confirm = request(client, headers, **step)
    assert confirm["draft"]["previousDate"] == "2026-12-18"
    assert confirm["draft"]["examDate"] == "2026-12-16"
    assert courses(client, headers)["高等数学（上）"] == "2026-12-18"
    saved = request(client, headers, draftId=confirm["draft"]["id"], decision="confirm")
    assert saved["course"]["examDate"] == "2026-12-16"
    assert saved["rewards"] == []
    assert saved["recommendCourses"] == []
    assert repo.get("courses", f"{owner}:高等数学（上）")["priority"] == "高"


def test_dates_require_year_and_reject_invalid_values(workspace):
    client, _ = workspace
    _, headers = register(client, "butler-owner")
    draft = request(client, headers, message="新建课程计算机网络，1月15日考试")["draft"]
    assert (draft["kind"], draft["month"], draft["day"]) == ("need_year", 1, 15)
    assert courses(client, headers) == {}
    assert request(client, headers, draftId=draft["id"], year=2027)["course"]["examDate"] == "2027-01-15"
    invalid = request(client, headers, message="增加课程操作系统，2027年2月30日考试")
    assert invalid["draft"]["kind"] == "need_date"
    assert client.post(BUTLER, headers=headers, json={
        "draftId": invalid["draft"]["id"], "examDate": "2027-02-30",
    }).status_code == 400
    assert courses(client, headers) == {"计算机网络": "2027-01-15"}


def test_existing_course_is_untouched_on_cancel_and_stale_confirmation(workspace):
    client, _ = workspace
    _, headers = register(client, "butler-owner")
    request(client, headers, message="新建一门操作系统，2027-01-12考试")
    draft = request(client, headers, message="把操作系统考试改到2027-01-14")["draft"]
    assert request(client, headers, draftId=draft["id"], decision="cancel")["status"] == "cancelled"
    assert courses(client, headers) == {"操作系统": "2027-01-12"}
    draft = request(client, headers, message="把操作系统考试改到2027-01-14")["draft"]
    client.post("/api/v2/agent/courses", headers=headers, json={
        "courseName": "操作系统", "oldName": "操作系统", "examDate": "2027-01-16",
    })
    result = request(client, headers, draftId=draft["id"], decision="confirm")
    assert result["draft"]["previousDate"] == "2027-01-16"
    assert courses(client, headers) == {"操作系统": "2027-01-16"}


def test_commands_without_write_intent_do_not_change_courses(workspace):
    client, _ = workspace
    _, headers = register(client, "butler-owner")
    for message in (
        "不要添加数学", "数据结构什么时候考试？", "取消高数考试", "把我的课全部删除",
        "新建课程数据结构，2027年1月12日开课", "介绍一下数据结构这门课程",
    ):
        assert request(client, headers, message=message)["status"] == "clarify"
    assert courses(client, headers) == {}


def test_cloud_proposal_is_grounded_and_has_no_storage_capability(workspace, monkeypatch):
    client, _ = workspace
    _, headers = register(client, "butler-owner")
    monkeypatch.setattr(agentarts_api, "_cfg", lambda: SimpleNamespace(
        ready=lambda: True, timeout_seconds=120, agent_id="test-agent"))

    def run_agent(conversation, query, fields, *, timeout):
        assert fields["sessionRef"] == "course-entry-no-data"
        assert "userId" not in fields
        assert fields["trigger"] == "course_entry"
        assert fields["review"] == "{}" and fields["perKnowledgeResults"] == "[]"
        assert timeout == 35
        assert "数据结构" in query
        outcome = {"operation": "create_course", "courseName": "数据结构", "dateText": "2027-01-12"}
        yield {"event": "workflow_end", "run_id": "butler-cloud-1",
               "data": {"output": outcome, "workflow_name": "wf-butler"}}
        yield {"event": "end", "data": {}}

    cloud = SimpleNamespace(ensure_ready=lambda: None, run_agent=run_agent)
    monkeypatch.setattr(agentarts_api, "_cli", lambda: cloud)
    result = request(client, headers, message="帮我加数据结构，2027-01-12考试")
    assert result["source"] == "agentarts"
    assert result["platformRunId"] == "butler-cloud-1"
    assert result["workflowName"] == "wf-butler"
    replay = client.get("/api/v2/agent/runs/" + result["runId"], headers=headers).get_json()
    assert replay["status"] == "completed"
    assert any(event.get("workflowName") == "wf-butler" for event in replay["events"])
    assert result["course"]["examDate"] == "2027-01-12"

    result = request(client, headers, message="帮我加数据结构基础，2027-01-19考试")
    assert result["source"] == "local_rules"
    assert courses(client, headers) == {"数据结构": "2027-01-12", "数据结构基础": "2027-01-19"}


def test_existing_planner_override_stays_consistent_with_course_and_mcp(workspace):
    client, repo = workspace
    owner, headers = register(client, "butler-owner")
    repo.save("profiles", owner, {
        "userId": owner, "mastery": [], "courseExams": {"数据库原理": "2027-01-13"},
    })
    draft = request(client, headers, message="把数据库原理考试改到2027-01-19")["draft"]
    assert draft["previousDate"] == "2027-01-13"
    request(client, headers, draftId=draft["id"], decision="confirm")
    assert repo.get("courses", f"{owner}:数据库原理")["examDate"] == "2027-01-19"
    assert repo.get("profiles", owner)["courseExams"]["数据库原理"] == "2027-01-19"


def test_missing_course_and_unknown_course_each_get_the_right_followup(workspace):
    client, _, = workspace
    _, headers = register(client, "butler-owner")
    request(client, headers, message="请把《数据结构》放进我的课表")
    draft = request(client, headers, message="把这门课的考试日期设为 2027 年 1 月 12 日")["draft"]
    assert draft["choices"] == ["数据结构"]
    assert request(client, headers, draftId=draft["id"], courseName="数据结构")["course"]["examDate"] == "2027-01-12"
    draft = request(client, headers, message="线性代数 2027年1月13日考试")["draft"]
    assert draft["reason"] == "new_course"
    assert courses(client, headers) == {"数据结构": "2027-01-12"}
    request(client, headers, draftId=draft["id"], decision="confirm")
    assert courses(client, headers) == {"数据结构": "2027-01-12", "线性代数": "2027-01-13"}
