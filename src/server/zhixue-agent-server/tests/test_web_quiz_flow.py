from datetime import datetime, timezone

import pytest

from app import create_app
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
