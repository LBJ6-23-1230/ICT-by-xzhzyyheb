from copy import deepcopy

import pytest

from app import create_app
from app.api import plans
from app.tools.time_budget import fit_plan_to_budget

URL = "/api/v1/plans/current/availability"


@pytest.mark.parametrize("capacity", [0, 25, 60])
def test_budget_change_keeps_adopted_review_instead_of_sampling_a_new_topic(tmp_path, capacity):
    from app.services import ict_context, plan_review

    app = create_app(tmp_path / "adopt.json")
    client, repo = app.test_client(), app.extensions["repository"]
    user = client.post("/api/v1/auth/register", json={
        "loginName": "calendar-tester", "nickname": "日历", "password": "Calendar-test-2026!"}).get_json()
    owner, headers = user["user"]["userId"], {"Authorization": "Bearer " + user["token"]}
    today = ict_context.today().isoformat()
    course = "数据结构"
    repo.save("profiles", owner, dict(userId=owner, mastery=[
        dict(knowledgePointId="unassessed", knowledgePointName="二叉树后序遍历", sourceCourse=course,
             masteryScore=0, assessed=False),
        dict(knowledgePointId="bfs", knowledgePointName="广度优先搜索", sourceCourse=course,
             masteryScore=50, assessed=True)]))
    ict_context.save_context(repo, owner, dict(date=today, availableMinutes=60))
    record = plan_review.prepare(repo, owner, "assessment", {
        "reason": "复习刚刚答错的广度优先搜索", "evidenceIds": ["result1"], "submissionId": "result1",
        "point": dict(knowledgePointId="bfs", name="广度优先搜索", courseName=course, masteryScore=50),
        "deadlines": [dict(deadlineId="lab", courseName=course, dueDate=today, title="遍历实验")]})
    original = plan_review.accept(repo, owner, record["reviewId"], record["baseVersion"])["plan"]
    assert len(original["tasks"]) == 2

    def change(version, minutes, key):
        result = client.post(URL, headers=headers, json=dict(targetCourse=course, availableMinutes=minutes,
                             expectedPlanVersion=version, idempotencyKey=key))
        assert result.status_code == 200, result.get_json()
        return result.get_json()

    result = change(original["version"], capacity, "available")
    plan = result["plan"]
    tasks = plan["tasks"] + plan["unscheduledTasks"]
    assert {(t["taskId"], t["durationMinutes"]) for t in tasks} == {(t["taskId"], 15) for t in original["tasks"]}
    assert {t["knowledgePointId"] for t in tasks} == {"lab", "bfs"}
    assert plan["budgetSummary"]["scheduledMinutes"] == {0: 0, 25: 15, 60: 30}[capacity]
    assert ict_context.confirmed_calendar(repo, owner) == [dict(date=today, minutes=capacity)]
    assert change(original["version"], capacity, "available") == result
    if capacity == 25:
        assert plan["tasks"][0]["taskId"] == "lab"
        assert "核对" in plan["tasks"][0]["knowledgePointName"]
        assert all("新题" not in s for s in plan["tasks"][0]["steps"])
        pending = client.get("/api/v1/today", headers=headers).get_json()["allTasks"]
        assert any("广度优先搜索" in t["title"] and "待安排" in t["reason"] for t in pending)
        assert plan["budgetSummary"]["unscheduledMinutes"] == 15
    restored = change(plan["version"], 60, "restore")["plan"]
    assert not restored["unscheduledTasks"]
    assert {t["taskId"] for t in restored["tasks"]} == {t["taskId"] for t in original["tasks"]}


def test_dated_adjustment_adds_today_without_spending_tomorrow_or_moving_running_work(tmp_path):
    from datetime import timedelta
    from app.services import ict_context

    app = create_app(tmp_path / "multi.json")
    client, repo = app.test_client(), app.extensions["repository"]
    user = client.post("/api/v1/auth/register", json={
        "loginName": "budget-calendar", "nickname": "日程", "password": "Calendar-plan-2026!"}).get_json()
    owner, headers = user["user"]["userId"], {"Authorization": "Bearer " + user["token"]}
    today = ict_context.today().isoformat()
    tomorrow = (ict_context.today() + timedelta(days=1)).isoformat()
    plan_id = "plan-" + owner
    tasks = [dict(taskId="p", knowledgePointId="p", knowledgePointName="二叉树",
                  source="assessment", status="pending", sourceCourse="数据结构", durationMinutes=15),
             dict(taskId="q", knowledgePointId="q", knowledgePointName="图搜索", scheduledDate=tomorrow,
                  source="assessment", status="running", sourceCourse="数据结构", durationMinutes=30)]
    repo.save("plans", plan_id, dict(planId=plan_id, userId=owner, version=1, tasks=tasks,
                                   calendarDays=[dict(date=tomorrow, minutes=30)]))
    payload = dict(targetCourse="数据结构", availableMinutes=15, expectedPlanVersion=1, idempotencyKey="earlier")
    response = client.post(URL, json=payload, headers=headers)
    assert response.status_code == 200
    revised = response.get_json()["plan"]
    assert {(t["taskId"], t["scheduledDate"]) for t in revised["tasks"]} == {("p", today), ("q", tomorrow)}
    assert revised["budgetSummary"]["scheduledMinutes"] == 15
    assert ict_context.confirmed_calendar(repo, owner) == [
        dict(date=today, minutes=15), dict(date=tomorrow, minutes=30)]
    assert not any(t.get("kind") == "conflict" for t in client.get("/api/v1/today", headers=headers).get_json()["allTasks"])
    for t in revised["tasks"]:
        if t["taskId"] == "p":
            t["status"] = "running"
    repo.save("plans", plan_id, revised)
    payload.update(availableMinutes=5, expectedPlanVersion=revised["version"], idempotencyKey="insufficient")
    blocked = client.post(URL, json=payload, headers=headers)
    assert blocked.status_code == 400 and "进行中" in blocked.get_json()["message"]
    assert ict_context.confirmed_calendar(repo, owner)[0]["minutes"] == 15
    assert repo.get("plans", plan_id) == revised


def apply(client, minutes, version, key):
    return client.post(URL, json={"availableMinutes": minutes, "expectedPlanVersion": version,
                                  "idempotencyKey": key})


def test_time_change_defers_and_restores_tasks_without_losing_ids(tmp_path):
    client = create_app(tmp_path / "budget.json").test_client()
    original = plans._repository.get("plans", "plan-demo-001")
    first = apply(client, 60, original["version"], "sixty").get_json()
    reduced_response = apply(client, 30, first["plan"]["version"], "thirty")
    assert reduced_response.status_code == 200
    reduced = reduced_response.get_json()
    assert reduced["plan"]["budgetSummary"]["scheduledMinutes"] == 30
    assert len(reduced["plan"]["tasks"]) == len(reduced["plan"]["unscheduledTasks"]) == 1
    assert {t["taskId"] for t in reduced["plan"]["tasks"] + reduced["plan"]["unscheduledTasks"]} == {
        t["taskId"] for t in original["tasks"]}
    assert any(t.get("change") == "deferred" for t in reduced["planDiff"]["changedTasks"])
    assert apply(client, 30, first["plan"]["version"], "thirty").get_json() == reduced
    expanded = apply(client, 60, reduced["plan"]["version"], "again").get_json()
    assert expanded["plan"]["unscheduledTasks"] == []
    assert expanded["plan"]["tasks"] == original["tasks"]
    trace = client.get(f"/api/v1/traces/{expanded['traceId']}").get_json()
    assert trace["events"][0]["toolCalls"] == ["fit_plan_to_budget"]


@pytest.mark.parametrize("entry", ["submit", "workflow"])
def test_assessment_replanning_respects_saved_budget(tmp_path, entry):
    client = create_app(tmp_path / "assessment-budget.json").test_client()
    assert apply(client, 60, 1, "budget").status_code == 200
    answers = [{"exerciseId": "exercise-preorder-001", "answer": "WRONG"},
               {"exerciseId": "exercise-inorder-001", "answer": "WRONG"},
               {"exerciseId": "exercise-postorder-001", "answer": "WRONG"}]
    if entry == "submit":
        response = client.post("/api/v1/exercises/set-demo-binary-tree-001/submit",
                               json={"answers": answers, "idempotencyKey": "grade"})
    else:
        workflow = client.post("/api/v1/workflows", json={"goal": "有限时间复习"}).get_json()
        url = f"/api/v1/workflows/{workflow['sessionId']}/run"
        client.post(url, json={})
        response = client.post(url, json={"answers": answers})
    assert response.status_code == 200
    plan = plans._repository.get("plans", "plan-demo-001")
    assert sum(t["durationMinutes"] for t in plan["tasks"] if t["status"] != "completed") <= 60
    assert plan["budgetSummary"]["scheduledMinutes"] == 55
    assert plan["budgetSummary"]["unscheduledMinutes"] == 15
    assert len(plan["unscheduledTasks"]) == 1


def test_zero_budget_and_completed_tasks_are_retained(tmp_path):
    client = create_app(tmp_path / "zero.json").test_client()
    plan = plans._repository.get("plans", "plan-demo-001")
    plan["tasks"][0]["status"] = "completed"
    plans._repository.save("plans", plan["planId"], plan)
    response = apply(client, 0, 1, "none").get_json()
    assert response["plan"]["tasks"] == [plan["tasks"][0]]
    assert response["plan"]["budgetSummary"]["scheduledMinutes"] == 0
    assert len(response["plan"]["unscheduledTasks"]) == 1


def test_stale_version_and_conflicting_keys_do_not_overwrite_plan(tmp_path):
    client = create_app(tmp_path / "versions.json").test_client()
    response = apply(client, 30, 1, "change").get_json()
    before = deepcopy(plans._repository.get("plans", "plan-demo-001"))
    assert apply(client, 60, 1, "stale").status_code == 409
    assert apply(client, 60, 1, "change").status_code == 409
    assert plans._repository.get("plans", "plan-demo-001") == before
    unchanged = apply(client, 30, response["plan"]["version"], "same-budget").get_json()
    assert unchanged["changed"] is False
    assert unchanged["plan"]["version"] == before["version"]


@pytest.mark.parametrize("minutes", [-1, 1441, True, 1.5, "30", None])
def test_invalid_budget_is_rejected(tmp_path, minutes):
    client = create_app(tmp_path / "invalid.json").test_client()
    assert apply(client, minutes, 1, "invalid").status_code == 400
    assert plans._repository.get("plans", "plan-demo-001")["version"] == 1


def test_budget_failure_does_not_commit_constraint_or_drop_tasks(tmp_path, monkeypatch):
    client = create_app(tmp_path / "failure.json").test_client()
    before = deepcopy(plans._repository.get("plans", "plan-demo-001"))
    def fail():
        raise OSError("disk unavailable")
    monkeypatch.setattr(plans._repository, "_flush", fail)
    assert apply(client, 30, 1, "fail").status_code == 500
    assert plans._repository.get("plans", "plan-demo-001") == before
    assert plans._repository.list("plan_adjustments") == []


def test_same_budget_key_is_scoped_to_login_and_cannot_target_other_account(tmp_path):
    client = create_app(tmp_path / "owners.json").test_client()
    users = []
    for phone in ("13900007801", "13900007802"):
        result = client.post("/api/v1/auth/register", json={'password': 'test-pw-123456', "phone": phone, "nickname": phone,
            "seedDemoData": True}).get_json()
        users.append((result["user"]["userId"], {"Authorization": f"Bearer {result['token']}"}))
    owner_a, auth_a = users[0]
    owner_b, auth_b = users[1]
    payload = {"availableMinutes": 30, "expectedPlanVersion": 1, "idempotencyKey": "same", "userId": owner_b}
    assert client.post(URL, json=payload, headers=auth_a).get_json()["plan"]["userId"] == owner_a
    assert plans._repository.get("plans", f"plan-{owner_b}")["version"] == 1
    assert client.post(URL, json=payload, headers=auth_b).get_json()["plan"]["userId"] == owner_b
    assert len(plans._repository.list("plan_adjustments")) == 2


def test_focus_completion_of_deferred_task_preserves_progress_and_budget(tmp_path):
    from datetime import datetime, timezone
    client = create_app(tmp_path / "deferred-focus.json").test_client()
    reduced = apply(client, 0, 1, "zero").get_json()["plan"]
    task = reduced["unscheduledTasks"][0]
    response = client.post("/api/v1/focus-sessions", json={"taskId": "resumed-focus", "planTaskId": task["taskId"],
        "course": "数据结构", "task": task["knowledgePointName"], "plannedMinutes": 30, "actualMinutes": 30,
        "pauseCount": 0, "interruptionCount": 0, "completionRate": 100, "selfAssessment": "completed",
        "timerType": "countdown", "status": "completed", "endedAt": datetime.now(timezone.utc).isoformat()})
    assert response.status_code == 200
    assert response.get_json()["planTaskMatched"]
    plan = plans._repository.get("plans", "plan-demo-001")
    assert plan["tasks"][0]["status"] == "completed"
    assert all(t["taskId"] != task["taskId"] for t in plan["unscheduledTasks"])
    assert plan["budgetSummary"]["scheduledMinutes"] == 0
