import json

from app import create_app
from app.agent import chat_llm


def test_import_suggests_per_course_without_writing_unconfirmed_points(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_ENABLED", "0")
    app = create_app(tmp_path / "course-recommendations.json")
    client = app.test_client()
    repo = app.extensions["repository"]
    account = client.post("/api/v1/auth/register", json={
        "loginName": "course-recommendations", "nickname": "课程测试", "password": "course-test-23456",
    }).get_json()
    owner = account["user"]["userId"]
    headers = {"Authorization": "Bearer " + account["token"]}
    courses = [{"courseName": "数据库"}, {"courseName": "计算机网络"}, {"courseName": "数据库"}]
    imported = client.post("/api/v2/agent/schedule", headers=headers, json={"courses": courses})
    assert imported.status_code == 200
    assert imported.get_json()["recommendCourses"] == ["数据库", "计算机网络"]

    calls = []
    responses = [
        {"courses": [
            {"courseName": "计算机网络", "points": ["TCP 三次握手", "分组交换"]},
            {"courseName": "数据库", "points": ["事务隔离级别", "Ｂ树索引", "B树索引", "数据库"]},
            {"courseName": "未请求课程", "points": ["无关知识点"]},
        ]},
        {"points": ["事务隔离级别", "连接查询"]},
    ]

    def complete(_system, prompt, **_kwargs):
        calls.append(json.loads(prompt))
        return json.dumps(responses[len(calls) - 1])

    monkeypatch.setattr(chat_llm, "llm_ready", lambda: True)
    monkeypatch.setattr(chat_llm, "_call_llm", complete)
    before = repo.get("profiles", owner)
    endpoint = "/api/v2/workbench/recommend-points"
    response = client.post(endpoint, headers=headers, json={"courses": ["数据库", "计算机网络", "数据库"]})
    assert response.status_code == 200
    assert response.get_json()["recommendations"] == [
        {"courseName": "数据库", "points": ["事务隔离级别", "Ｂ树索引"], "source": "model", "usedMaterials": False},
        {"courseName": "计算机网络", "points": ["TCP 三次握手", "分组交换"], "source": "model", "usedMaterials": False},
    ]
    assert len(calls) == 1
    assert repo.get("profiles", owner) == before

    accepted = client.post("/api/v2/agent/points", headers=headers, json={
        "courseName": "数据库", "names": ["事务隔离级别"], "requireCourse": True,
    })
    assert accepted.status_code == 200
    points = client.get("/api/v2/agent/catalog", headers=headers).get_json()["points"]
    assert [(point["name"], point["course"], point["assessed"]) for point in points] == [
        ("事务隔离级别", "数据库", False),
    ]
    manual = client.post(endpoint, headers=headers, json={"courseName": "数据库"})
    assert manual.get_json() == {"points": ["连接查询"], "source": "model", "usedMaterials": False}
    assert calls[1]["已选知识点"] == ["事务隔离级别"]

    stale = client.post("/api/v2/agent/points", headers=headers, json={
        "courseName": "已删除课程", "names": ["知识点"], "requireCourse": True,
    })
    assert stale.status_code == 409
    assert repo.get("courses", owner + ":已删除课程") is None


def test_model_unavailable_keeps_a_manually_added_course(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_ENABLED", "0")
    client = create_app(tmp_path / "course-unavailable.json").test_client()
    account = client.post("/api/v1/auth/register", json={
        "loginName": "course-unavailable", "nickname": "课程测试", "password": "course-test-23456",
    }).get_json()
    headers = {"Authorization": "Bearer " + account["token"]}
    response = client.post("/api/v2/agent/courses", headers=headers, json={"courseName": "高等数学"})
    assert response.status_code == 200
    assert response.get_json()["recommendCourses"] == ["高等数学"]

    monkeypatch.setattr(chat_llm, "llm_ready", lambda: False)
    unavailable = client.post("/api/v2/workbench/recommend-points", headers=headers, json={"courses": ["高等数学"]})
    assert unavailable.status_code == 503
    catalog = client.get("/api/v2/agent/catalog", headers=headers).get_json()
    assert [course["courseName"] for course in catalog["courses"]] == ["高等数学"]
    assert catalog["points"] == []
