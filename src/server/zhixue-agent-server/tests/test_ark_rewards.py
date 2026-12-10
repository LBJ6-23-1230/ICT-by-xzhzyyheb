from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app import create_app
from app.services import ark_rewards


@pytest.fixture(params=["json", "sqlite"])
def workspace(tmp_path, monkeypatch, request):
    monkeypatch.setenv("DEMO_ENABLED", "0")
    monkeypatch.setenv("AGENTARTS_ENABLED", "0")
    if request.param == "sqlite":
        monkeypatch.setenv("ZHIXUE_DB", "sqlite:" + str(tmp_path / "ark.sqlite"))
    app = create_app(tmp_path / "users.json")
    with app.test_client() as client:
        yield client
    app.extensions["repository"].close()


def register(client, name):
    response = client.post("/api/v1/auth/register", json={
        "loginName": name, "nickname": name, "password": "Ark-test-39423",
    })
    assert response.status_code == 201
    return {"Authorization": "Bearer " + response.get_json()["token"]}


def test_rewards_are_owned_and_claimed_once_through_workbench(workspace):
    client = workspace
    owner, other = register(client, "ark-owner"), register(client, "ark-other")
    base = "/api/v2/workbench"
    ark = base + "/ark"
    initial = client.get(ark, headers=owner)
    assert initial.status_code == 200
    assert initial.get_json()["balance"] == 0
    assert client.get(ark).status_code == 401
    assert client.post(ark + "/unlock", headers=owner, json={"itemId": "jade-paint"}).status_code == 409

    course = {"courseName": "数据结构"}
    saved = client.post("/api/v2/agent/schedule", json={"courses": [course, course]}, headers=owner)
    assert saved.status_code == 200
    assert [row["coins"] for row in saved.get_json()["rewards"]] == [2]
    client.post("/api/v2/agent/courses", json=course, headers=owner)
    client.post("/api/v2/agent/courses", json={"oldName": "数据结构", "courseName": "算法"}, headers=owner)
    task = {"title": "树遍历练习", "courseName": "算法", "dueDate": date.today().isoformat()}
    for _ in range(2):
        assert client.post("/api/v2/agent/deadlines", json={"items": [task]}, headers=owner).status_code == 200
    deadline = client.get(base + "/deadlines", headers=owner).get_json()["deadlines"][0]
    complete = base + "/deadlines/" + deadline["deadlineId"] + "/complete"
    assert client.post(complete, headers=other).status_code == 404
    result = client.post(complete, headers=owner).get_json()
    assert result["deadline"]["completed"]
    assert result["rewards"][0]["coins"] == 4
    assert client.post(complete, headers=owner).get_json()["rewards"] == []

    response = client.post("/api/v2/agent/wrongbook", headers=owner, json={
        "stem": "树的根节点是什么？", "correctAnswer": "起始节点", "reason": "没有父节点。",
    })
    wrong_path = ark + "/wrongbook/" + response.get_json()["exerciseId"] + "/resolve"
    assert client.post(wrong_path, headers=other).status_code == 404
    assert client.post(wrong_path, headers=owner).get_json()["rewards"][0]["coins"] == 3
    assert client.post(wrong_path, headers=owner).get_json()["rewards"] == []

    wallet = client.get(ark, headers=owner).get_json()
    assert wallet["balance"] == 10
    assert wallet["earned"] == 10
    assert {item["cost"] for item in wallet["shop"]} == {8, 12, 20, 80}
    for _ in range(2):
        response = client.post(ark + "/unlock", headers=owner, json={"itemId": "jade-paint"})
        assert response.status_code == 200
        assert response.get_json()["balance"] == 2
    assert client.get(ark, headers=other).get_json()["balance"] == 0
    assert client.post(ark + "/equip", headers=other,
                       json={"slot": "paint", "itemId": "jade-paint"}).status_code == 409
    assert client.post(ark + "/equip", headers=owner,
                       json={"slot": "paint", "itemId": None}).get_json()["equipped"]["paint"] is None
    assert client.post(ark + "/equip", headers=owner,
                       json={"slot": "paint", "itemId": "jade-paint"}).get_json()["equipped"]["paint"] == "jade-paint"


def test_shop_offers_distinct_styles_at_original_exchange_prices(workspace):
    headers = register(workspace, "ark-shop")
    response = workspace.get("/api/v2/workbench/ark", headers=headers)
    items = response.get_json()["shop"]
    prices = {"paint": 8, "lamp": 12, "flag": 12, "sails": 20, "hull": 80}
    for slot, expected_price in prices.items():
        variants = [item for item in items if item["slot"] == slot]
        assert len(variants) >= (5 if slot == "hull" else 10)
        assert len({item["style"] for item in variants}) >= (5 if slot == "hull" else 3)
        assert len({(item["color"], item["style"]) for item in variants}) == len(variants)
        assert all(item["cost"] == expected_price for item in variants)
    assert len({item["itemId"] for item in items}) == len(items)
    assert {
        "jade-paint", "blue-paint", "copper-paint", "indigo-paint", "harbor-lamp",
        "moon-globe", "reef-beacon", "study-flag", "swallowtail-flag", "crest-flag",
        "linen-sails", "tide-sails", "porcelain-sails", "cloud-gaff-sails",
        "expedition-hull", "cutter-hull", "catamaran-hull",
    } <= {item["itemId"] for item in items}


def test_leaderboard_ranks_lifetime_coins_and_exposes_only_public_fields(workspace):
    alpha = register(workspace, "ark-alpha")
    bravo = register(workspace, "ark-bravo")
    owner = register(workspace, "ark-owner")
    closed = register(workspace, "ark-closed")
    repo = workspace.application.extensions["repository"]
    courses = [{"courseName": "课程" + str(number)} for number in range(5)]
    for headers in (alpha, bravo, closed):
        assert workspace.post("/api/v2/agent/schedule", headers=headers,
                              json={"courses": courses}).status_code == 200
    assert workspace.post("/api/v2/agent/schedule", headers=owner,
                          json={"courses": courses[:4]}).status_code == 200
    assert workspace.delete("/api/v2/workbench/account", headers=closed,
                            json={"password": "Ark-test-39423"}).status_code == 200

    # A synthetic legacy guest must not appear even if it has an active row and a high balance.
    repo.save("users", "demo-user", {"userId": "demo-user", "status": "active", "nickname": "不应显示"})
    repo.save(ark_rewards.EVENTS, "legacy-demo", {"userId": "demo-user", "coins": 99})
    owner_id = next(user["userId"] for user in repo.list("users") if user.get("nickname") == "ark-owner")

    route = "/api/v2/workbench/ark/leaderboard"
    assert workspace.get(route).status_code == 401
    assert workspace.get(route + "?page=0", headers=owner).status_code == 400
    response = workspace.get(route, headers=owner)
    assert response.status_code == 200
    assert response.cache_control.no_store
    assert {row["nickname"] for row in response.get_json()["rows"]} == {"ark-alpha", "ark-bravo", "ark-owner"}

    board = ark_rewards.leaderboard(repo, owner_id, page_size=2)
    first, second = board["rows"]
    assert board["balanceBasis"] == "earned"
    assert board["total"] == 3
    assert first["coins"] == second["coins"] == 10
    assert first["rank"] == second["rank"] == 1
    assert {first["nickname"], second["nickname"]} == {"ark-alpha", "ark-bravo"}
    assert board["mine"] == {"nickname": "ark-owner", "coins": 8, "rank": 3, "isYou": True}
    assert board["top"] == [first, second, board["mine"]]

    purchase = workspace.post("/api/v2/workbench/ark/unlock", headers=alpha, json={"itemId": "jade-paint"})
    assert purchase.status_code == 200
    assert purchase.get_json()["balance"] == 2
    board = ark_rewards.leaderboard(repo, owner_id, page=2, page_size=2)
    assert board["page"] == 2
    assert board["top"] == [first, second, board["mine"]]
    assert board["rows"] == [{"nickname": "ark-owner", "coins": 8, "rank": 3, "isYou": True}]
    assert board["rows"] == [board["mine"]]


def test_sea_points_prioritize_a_live_deadline_without_leaking_other_accounts(workspace):
    owner = register(workspace, "ark-sail-owner")
    other = register(workspace, "ark-sail-other")
    route = "/api/v2/workbench/ark"
    assert workspace.get(route, headers=owner).get_json()["knowledgePoints"] == []
    due_date = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    deadline = {"title": "只导入截止不生成知识点", "courseName": "操作系统", "dueDate": due_date}
    assert workspace.post("/api/v2/agent/deadlines", json={"items": [deadline]}, headers=owner).status_code == 200
    assert workspace.get(route, headers=owner).get_json()["knowledgePoints"] == []
    first_course = {"courseName": "数据库原理", "names": ["关系代数", "关系代数", "关系逻辑", "事务隔离级别",
                                                          "组合索引", "函数依赖", "数据库范式", "冲突可串行化"]}
    urgent_course = {"courseName": "操作系统", "names": ["页面置换"]}
    for course in (first_course, urgent_course):
        assert workspace.post("/api/v2/agent/points", json=course, headers=owner).status_code == 200
    assert workspace.post("/api/v2/agent/points", headers=other,
                          json={"courseName": "现代物理", "names": ["量子隧穿"]}).status_code == 200
    points = workspace.get(route, headers=owner).get_json()["knowledgePoints"]
    assert len(points) == 6
    assert len({point["name"] for point in points}) == 6
    assert points[0] == {"name": "页面置换", "course": "操作系统"}
    assert {point["course"] for point in points} == {"数据库原理", "操作系统"}
    assert workspace.get(route, headers=other).get_json()["knowledgePoints"] == [
        {"name": "量子隧穿", "course": "现代物理"},
    ]
