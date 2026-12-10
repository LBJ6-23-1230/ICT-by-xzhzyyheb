from datetime import datetime, timezone

import pytest

from app import create_app
from app.agent import exercise_gen
from app.services.plan_review import today


@pytest.mark.parametrize("profile_version", ["new", "legacy", "complete"])
def test_blank_account_can_grade_and_accept_review(tmp_path, monkeypatch, profile_version):
    monkeypatch.setenv("DEMO_ENABLED", "0")
    monkeypatch.setenv("AGENTARTS_ENABLED", "0")
    app = create_app(tmp_path / "quiz.json")
    client = app.test_client()
    repo = app.extensions["repository"]
    account = client.post("/api/v1/auth/register", json={
        "loginName": "web-quiz", "nickname": "短测", "password": "quiz-test-23456",
    }).get_json()
    owner = account["user"]["userId"]
    headers = {"Authorization": "Bearer " + account["token"]}
    course = "数据结构"
    topic = "二叉树后序遍历"
    add = client.post("/api/v2/agent/points", headers=headers, json={
        "courseName": course, "names": [topic],
    })
    assert add.status_code == 200, add.get_json()
    point_id = next(row["kpId"] for row in add.get_json()["points"] if row["inScope"])
    saved_context = client.post("/api/v2/agent/study-context", headers=headers, json={
        "date": today().isoformat(), "availableMinutes": 30,
    })
    assert saved_context.status_code == 200

    if profile_version != "new":
        profile = repo.get("profiles", owner)
        point, = profile["mastery"]
        if profile_version == "legacy":
            point.pop("confidence", None)
            point.pop("lastUpdated", None)
        else:
            point.update(confidence=0, lastUpdated=datetime.now(timezone.utc).isoformat())
        repo.save("profiles", owner, profile)

    quiz = client.post("/api/v2/agent/short-quiz", headers=headers, json={"courseName": course})
    question = next(item for item in quiz.get_json()["exercises"] if item["knowledgePointName"] == topic)
    exercise_id = question["exerciseId"]
    answer_key = repo.get("exercises", exercise_id)["answerKey"]
    wrong_option = next(option[0] for option in question["options"] if option[0] != answer_key)
    answers = {"submissionId": "first-quiz", "answers": [{"exerciseId": exercise_id, "answer": wrong_option}]}
    grade = client.post("/api/v2/agent/grade", headers=headers, json=answers)
    assert grade.status_code == 200, grade.get_json()
    result = grade.get_json()
    assert result["score"] == 0
    assert result["mastery"][0]["knowledgePointId"] == point_id
    assert result["mastery"][0]["knowledgePointName"] == topic
    assert result["review"]["status"] == "proposed"
    evidence = client.get("/api/v2/agent/profile", headers=headers).get_json()
    assert [item["exerciseId"] for item in evidence["wrongBook"]] == [exercise_id]
    assert evidence["mastery"][0]["assessed"]
    retry = client.post("/api/v2/agent/grade", headers=headers, json=answers).get_json()
    assert retry["review"]["reviewId"] == result["review"]["reviewId"]
    saved_point = next(item for item in repo.get("profiles", owner)["mastery"]
                       if item["knowledgePointId"] == point_id)
    assert saved_point["assessed"] is True
    assert saved_point["attempts"] == 1

    review = result["review"]
    accept = client.post(f'/api/v2/agent/plan-review/{review["reviewId"]}/accept',
                         headers=headers, json={"expectedPlanVersion": review["baseVersion"]})
    assert accept.status_code == 200, accept.get_json()
    assert accept.get_json()["review"]["status"] == "accepted"


def test_declared_point_generates_new_rounds_without_lectures(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_ENABLED", "0")
    monkeypatch.setenv("AGENTARTS_ENABLED", "0")
    app = create_app(tmp_path / "topic.json")
    client = app.test_client()

    def register(name):
        response = client.post("/api/v1/auth/register", json={
            "loginName": name, "nickname": name, "password": "quiz-test-23456",
        }).get_json()
        return {"Authorization": "Bearer " + response["token"]}

    owner = register("topic-owner")
    other = register("topic-other")
    course = "算法竞赛基础"
    topic = "二叉树遍历"
    added = client.post("/api/v2/agent/points", headers=owner, json={"courseName": course, "names": [topic]})
    point_id = next(item["kpId"] for item in added.get_json()["points"] if item["inScope"])
    calls = []

    def generate(prompt, count):
        calls.append((prompt, count))
        return [
            dict(exerciseId=f"topic-{len(calls)}-{index}", stem=f"二叉树遍历例题编号 {len(calls)}{index}",
                 options=["A. 前序", "B. 后序", "C. 中序", "D. 层序"],
                 answerKey="A", explanation="根节点先访问。", source="llm")
            for index in range(count)
        ]

    monkeypatch.setattr(exercise_gen, "generate_exercises", generate)
    route = "/api/v1/exercises/set-demo-data-structures-001"
    query = dict(courseName=course, knowledgePointId=point_id, count=3, forceGenerate="true", roundId="one")
    assert client.get(route, headers=other, query_string=query).status_code == 400
    first = client.get(route, headers=owner, query_string=query)
    assert first.status_code == 200, first.get_json()
    assert client.get(route, headers=owner, query_string=query).get_json() == first.get_json()
    items = first.get_json()["exercises"]
    assert len(items) == 3
    assert all(item["source"] == "llm" and "answerKey" not in item for item in items)
    answers = [{"exerciseId": item["exerciseId"], "answer": "B"} for item in items]
    grade = client.post("/api/v2/agent/grade", headers=owner, json={"answers": answers, "submissionId": "topic-test"})
    assert grade.status_code == 200, grade.get_json()
    assert grade.get_json()["score"] == 0
    profile = client.get("/api/v2/agent/profile", headers=owner).get_json()
    assert any(row["knowledgePointId"] == point_id and row["assessed"] for row in profile["mastery"])
    assert {row["exerciseId"] for row in profile["wrongBook"]} == {item["exerciseId"] for item in items}
    second = client.get(route, headers=owner, query_string=dict(query, roundId="two")).get_json()
    assert len(second["exercises"]) == 3
    assert set(item["exerciseId"] for item in items).isdisjoint(item["exerciseId"] for item in second["exercises"])
    assert calls == [(course + "：" + topic, 3)] * 2
