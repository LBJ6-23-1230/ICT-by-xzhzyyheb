"""Draw a two-question course diagnostic without depending on a model connection."""
from datetime import datetime, timezone
import hashlib

from app.services import document_bank
from app.services.grounded_exercises import content_hash
from app.tools.exercise_tools import select_exercises


def _originals(repo, owner, course):
    profile = repo.get("profiles", owner) or {}
    points = []
    for point in profile.get("mastery", []):
        kp_id = point.get("knowledgePointId")
        if not kp_id:
            continue
        declared = repo.get("knowledge_points", kp_id) or {}
        if (point.get("sourceCourse") or declared.get("course")) == course:
            points.append(point)
    for doc in document_bank.for_course(repo, owner, course):
        chunks = repo.query("chunks", {"userId": owner, "documentId": doc["documentId"], "kbId": doc["kbId"]})
        for q in document_bank.candidates(repo, owner, doc):
            stem = q["stem"]
            chunk = next((c for c in chunks if "".join(stem.split()) in "".join(c["text"].split())), None)
            if not chunk:
                continue
            source = {"fileName": doc["fileName"], "documentId": doc["documentId"], "kbId": doc["kbId"],
                      "chunkId": chunk["chunkId"], "contentHash": content_hash(chunk["text"]),
                      "parsedAt": doc.get("parsedAt"), "headingPath": chunk.get("headingPath"), "quote": stem}
            matches = [p for p in points if p.get("knowledgePointName") and p["knowledgePointName"] in stem]
            question = dict(q, sources=[source], supportingQuote=stem, sourceDocumentId=doc["documentId"])
            if len(matches) == 1:
                question.update(knowledgePointId=matches[0]["knowledgePointId"],
                                knowledgePointName=matches[0]["knowledgePointName"])
            yield question


def draw(repo, owner, course, builtin):
    items = list(_originals(repo, owner, course))
    source_label = "本课程上传题库原题"
    if not items and course == "数据结构":
        # Some legacy bank entries group preorder and inorder under postorder.
        # The diagnostic only draws entries with a verified point/name pairing.
        points = {"binary-tree-postorder": "二叉树后序遍历", "binary-tree-search": "二叉搜索树",
                  "graph-algorithm": "图算法", "binary-tree-traversal": "二叉树遍历基础"}
        items = [q for q in builtin if q.get("answerKey") and
                 points.get(q["knowledgePointId"]) == q.get("knowledgePointName")]
        source_label = "数据结构内置题库"
    seen, selected = set(), []
    for q in items:
        if q["knowledgePointId"] not in seen:
            selected.append(q)
            seen.add(q["knowledgePointId"])
        if len(selected) == 2:
            break
    if len(selected) == 1:
        selected.extend(q for q in items if q["exerciseId"] != selected[0]["exerciseId"] and q["stem"] != selected[0]["stem"])
    rows = []
    stamp = datetime.now(timezone.utc).isoformat()
    for q in selected[:2]:
        # Keep the original bank record immutable and bind each question to its owner.
        identity = "\0".join((owner, course, q["exerciseId"], q["knowledgePointId"]))
        qid = "short-" + hashlib.sha256(identity.encode()).hexdigest()[:32]
        rows.append(dict(q, exerciseId=qid, userId=owner, courseName=course, createdAt=stamp))
    if rows:
        repo.apply_batch([], [("exercises", q["exerciseId"], q) for q in rows])
    return {"exercises": select_exercises(rows, count=2), "sourceLabel": source_label if rows else "",
            "message": "" if rows else "本课程暂无可判分的短测题。请上传带题干、选项和标准答案的课程题库。"}
