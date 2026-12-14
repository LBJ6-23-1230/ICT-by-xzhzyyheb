from app import create_app
from app.services.chat_planning import planning_turn


def test_new_course_budget_and_streak(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_ENABLED", "0")
    app = create_app(tmp_path / "practice.json")
    client = app.test_client()
    account = client.post("/api/v1/auth/register", json={
        "loginName": "review-study", "nickname": "复习测试", "password": "course-test-23456",
    }).get_json()
    owner = account["user"]["userId"]
    headers = {"Authorization": "Bearer " + account["token"]}

    def post(url, **body):
        response = client.post("/api/" + url, headers=headers, json=body)
        assert response.status_code == 200, response.get_json()
        return response.get_json()

    course = "数据结构"
    post("v2/agent/schedule", courses=[dict(courseName=course)])
    post("v2/agent/points", courseName=course, names=["队列", "链表", "二叉树", "哈希表", "栈"])
    def plan(minutes, version):
        return post("v1/plans/current/availability", targetCourse=course, expectedPlanVersion=version,
                    availableMinutes=minutes, includePractice=True, idempotencyKey="budget-" + str(minutes))["plan"]

    first = plan(300, 0)
    assert first["budgetSummary"]["scheduledMinutes"] == 300
    assert len({x["taskId"] for x in first["tasks"]}) == len(first["tasks"])
    small = plan(25, first["version"])
    assert small["budgetSummary"]["scheduledMinutes"] == 25
    repo = app.extensions["repository"]
    key = owner + ":retry-question"
    repo.save("wrong_book", key, dict(userId=owner, exerciseId="retry-question", courseName=course,
              stem="哪一种结构先进先出？", options=["A 队列", "B 栈"], answerKey="A"))
    for answer, streak in zip("AABAAA", [1, 2, 0, 1, 2, 3]):
        result = post("v1/wrong-book/retry-question/attempt", answer=answer)
        assert result["correctCount"] == streak
        assert result["removed"] == (streak == 3)
    assert repo.get("wrong_book", key) is None


def test_followup_time():
    _, state = planning_turn("这周该复习什么", {})
    _, state = planning_turn("我有四个小时时间", state)
    _, state = planning_turn("复习二叉树", state)
    assert state["minutes"] == 240 and state["goal"] == "二叉树"


def test_import_preserves_subtopics(tmp_path, monkeypatch):
    from app.services import catalog, knowledge_registry as registry

    monkeypatch.setenv("DEMO_ENABLED", "0")
    repo = create_app(tmp_path / "topics.json").extensions["repository"]
    registry.register(repo, "queue", "队列", aliases=["Queue"])
    assert registry.resolve(repo, "双端队列") == "queue"
    result = catalog.upsert_points(repo, "student", "数据结构", ["队列", "双端队列", "Queue", "双端队列"])
    assert result["added"] == ["队列", "双端队列"]


def test_parallel_practice_preserves_context_and_filters_duplicates(monkeypatch):
    from app.agent import exercise_gen as gen
    from threading import Barrier

    ready = Barrier(2)

    def fake(point, count, focus):
        assert gen.avoid_questions.get() == ("旧题",)
        ready.wait(timeout=5)
        return [{"stem": "相同题干" if i == 0 else focus + str(i)} for i in range(count)]

    monkeypatch.setattr(gen, "generation_available", lambda: True)
    monkeypatch.setattr(gen, "_generate_batch", fake)
    token = gen.avoid_questions.set(("旧题",))
    try:
        assert len(gen.generate_exercises("双端队列", 10)) == 9
    finally:
        gen.avoid_questions.reset(token)
