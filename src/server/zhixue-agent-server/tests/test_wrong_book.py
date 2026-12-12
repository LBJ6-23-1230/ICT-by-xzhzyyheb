"""Wrong-book flow: review, auto-add, grouping, practice and removal."""
import time

from app import create_app


def test_photo_label_survives_list_and_retry_without_registered_point(tmp_path):
	from app.services import wrongbook

	app = create_app(tmp_path / "photo-legacy.json")
	repo = app.extensions["repository"]
	client = app.test_client()
	for index, label in enumerate(("二叉树后序遍历", "TCP", "BFS")):
		exercise_id = f"photo-{index}"
		wrongbook.record(repo, "demo-user", dict(
			exerciseId=exercise_id, knowledgePointId=label, knowledgePointName=label,
			stem="这是用户已核对的题干", options=["A. 一", "B. 二"], correctAnswer="A",
			sourceType="photo_review", courseName="课堂专题"))
		for attempt in (0, 1):
			rows = client.get("/api/v1/wrong-book").get_json()["courses"][0]["items"]
			item = next(entry for entry in rows if entry["exerciseId"] == exercise_id)
			assert item["knowledgePointName"] == label
			assert item["correctCount"] == attempt
			if not attempt:
				response = client.post("/api/v1/wrong-book/" + exercise_id + "/attempt", json={"answer": "A"})
				assert response.get_json()["correct"] is True


def test_photo_uses_only_exact_point_from_selected_course(tmp_path, monkeypatch):
	import json
	from app.agent import chat_llm

	app = create_app(tmp_path / "photo-link.json")
	repo = app.extensions["repository"]
	client = app.test_client()
	user = client.post("/api/v1/auth/register", json={"loginName": "photo-check", "nickname": "归档测试",
		"password": "Photo-check-2030!"}).get_json()
	owner = user["user"]["userId"]
	headers = {"Authorization": "Bearer " + user["token"]}
	profile = dict(userId=owner, profileVersion=1, mastery=[
		dict(knowledgePointId="graph-math", knowledgePointName="广度优先搜索", sourceCourse="离散数学"),
		dict(knowledgePointId="graph-ds", knowledgePointName="广度优先搜索", sourceCourse="数据结构"),
		dict(knowledgePointId="a1", knowledgePointName="广度优先搜索", sourceCourse="图论"),
		dict(knowledgePointId="a2", knowledgePointName="广度优先搜索", sourceCourse="图论")])
	repo.save("profiles", owner, profile)
	monkeypatch.setattr(chat_llm, "llm_ready", lambda: True)
	monkeypatch.setattr(chat_llm, "_call_llm", lambda *a, **kw: json.dumps(dict(
		status="solved", answer="B", knowledgePoint="另一术语", explanation="BFS 使用队列。")))
	cases = [("数据结构", "graph-ds"), ("离散数学", "graph-math"), ("算法", None), ("图论", None), ("", None)]
	for i, (course, expected) in enumerate(cases):
		payload = dict(draftId=f"draft-qa-{i}", stem="广度优先搜索需要什么结构？",
			options=["栈", "队列"], myAnswer="A", courseName=course, knowledgePoint="广度优先搜索")
		response = client.post("/api/v2/workbench/wrong-photo/confirm", json=payload, headers=headers)
		assert response.status_code == 200
		item = response.get_json()["item"]
		assert item["knowledgePointName"] == "广度优先搜索"
		if expected:
			assert item["knowledgePointId"] == expected
		else:
			assert item["knowledgePointId"] not in ("graph-math", "graph-ds", "a1", "a2")
	assert repo.get("profiles", owner) == profile


def test_wrong_answer_is_reviewed_and_auto_added_by_course(tmp_path):
	client = create_app(tmp_path / "wrong-book.json").test_client()
	response = client.post("/api/v1/exercises/set-demo-binary-tree-001/submit", json={
		"idempotencyKey": "wrong-book-auto-add",
		"answers": [{"exerciseId": "exercise-preorder-001", "answer": "C"}],
	})
	assert response.status_code == 200
	review = response.get_json()["review"]
	assert len(review) == 1
	assert review[0]["exerciseId"] == "exercise-preorder-001"
	assert review[0]["selectedAnswer"] == "C"
	assert review[0]["correctAnswer"] == "A"
	assert review[0]["correct"] is False
	assert review[0]["inWrongBook"] is True
	assert review[0]["explanationSource"] == "fallback"
	assert review[0]["explanation"] == ""

	book = client.get("/api/v1/wrong-book").get_json()
	assert book["total"] == 1
	assert book["courses"][0]["courseName"] == "数据结构"
	item = book["courses"][0]["items"][0]
	assert item["exerciseId"] == "exercise-preorder-001"
	assert item["wrongCount"] == 1
	assert "answerKey" not in item


def test_three_correct_attempts_remove_item_and_manual_toggle_works(tmp_path):
	client = create_app(tmp_path / "wrong-book-practice.json").test_client()
	added = client.post("/api/v1/wrong-book/exercise-preorder-001", json={"added": True})
	assert added.status_code == 200
	assert added.get_json()["added"] is True

	for expected_count in (1, 2):
		attempt = client.post("/api/v1/wrong-book/exercise-preorder-001/attempt",
			json={"answer": "A"}).get_json()
		assert attempt["correct"] is True
		assert attempt["correctCount"] == expected_count
		assert attempt["removed"] is False
	third = client.post("/api/v1/wrong-book/exercise-preorder-001/attempt",
		json={"answer": "A"}).get_json()
	assert third["correctCount"] == 3
	assert third["removed"] is True
	assert client.get("/api/v1/wrong-book").get_json()["total"] == 0

	client.post("/api/v1/wrong-book/exercise-inorder-001", json={"added": True})
	removed = client.post("/api/v1/wrong-book/exercise-inorder-001", json={"added": False})
	assert removed.get_json() == {
		"exerciseId": "exercise-inorder-001", "added": False, "removed": True}
	assert client.get("/api/v1/wrong-book").get_json()["total"] == 0


def test_submission_uses_llm_detailed_review(monkeypatch, tmp_path):
	from app.agent import exercise_gen

	monkeypatch.setattr(exercise_gen, "generation_available", lambda: True)
	monkeypatch.setattr(exercise_gen.chat_llm, "_call_llm", lambda *_args, **_kwargs:
		'{"reviews":[{"exerciseId":"exercise-preorder-001",'
		'"explanation":"A 是前序遍历的根左右顺序；B 是后序，C 是中序，D 交换了左右子树。你选择 C，说明混淆了根节点访问时机；先看根在最前、中央还是最后即可快速判断。"}]}')
	client = create_app(tmp_path / "wrong-book-llm-review.json").test_client()
	response = client.post("/api/v1/exercises/set-demo-binary-tree-001/submit", json={
		"idempotencyKey": "llm-review",
		"answers": [{"exerciseId": "exercise-preorder-001", "answer": "C"}],
	})
	assert response.status_code == 200
	result = response.get_json()
	assert result["reviewStatus"] == "pending"
	assert result["review"][0]["explanation"] == ""
	deadline = time.monotonic() + 3
	while result["reviewStatus"] == "pending" and time.monotonic() < deadline:
		result = client.get(f'/api/v1/exercise-submissions/{result["submissionId"]}').get_json()
		time.sleep(.02)
	assert "B 是后序" in result["review"][0]["explanation"]
	assert result["review"][0]["explanationSource"] == "llm"
