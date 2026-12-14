# -*- coding: utf-8 -*-
"""只读工具：读上下文、检索资料、取学习证据。

三个工具都只依赖 repository 与纯逻辑模块，不调用大模型——诊断与规划的证据基础
必须可复现，不能用"再问一次模型"来生成"证据"。
"""

from __future__ import annotations

from .. import envelope
from ..auth import require_actor
from ..business import modules

SESSION_REF = {"type": "string", "description": "网关签发的一次性会话引用，用于换取真实 userId"}


def _recent_plan(repository, user_id: str):
    plans = [item for item in repository.list("plans")
             if isinstance(item, dict) and item.get("userId") == user_id]
    if not plans:
        return None
    return max(plans, key=lambda item: int(item.get("version") or 0))


def _mastery_rows(repository, owner, profile):
    from app.services.ict_context import point_evidence

    history = modules().assessment.assessment_attempts(profile)
    rows = []
    for row in profile.get("mastery") or []:
        if not isinstance(row, dict):
            continue
        rounds = history.get(row.get("knowledgePointId"), 0)
        rows.append(dict(row, attempts=max(row.get("attempts") or 0, rounds),
                         assessed=bool(row.get("assessed") or rounds)))
    return point_evidence(repository, owner, dict(profile, mastery=rows))


def _weakest(rows):
    from app.decision.mastery_rules import is_mastery_below_threshold
    return sorted((row for row in rows if row["assessed"] and is_mastery_below_threshold(row["masteryScore"])),
                  key=lambda row: row["masteryScore"])[:5]


def _practice_counts(row):
    return {key: row.get(key) for key in ("assessmentRoundCount", "effectiveQuestionCount",
                                           "correctCount", "recentAccuracy", "assessmentStatus")}


def get_learning_context(arguments: dict, ctx) -> dict:
    actor, error = require_actor(ctx.repository, arguments)
    if error:
        return error
    user_id = actor["userId"]

    profile = ctx.repository.get("profiles", user_id) or {}
    plan = _recent_plan(ctx.repository, user_id)
    mastery = _mastery_rows(ctx.repository, user_id, profile)
    weakest = _weakest(mastery)
    tasks = (plan or {}).get("tasks") or []

    # 课程表与 DDL：排计划必须先知道"什么时候有课、什么时候交作业"。
    # 复用同一个工具返回，避免新增工具导致平台侧 schema 再刷新一次。
    from app.services import ict_context
    from app.services.chat_facts import active_deadlines
    deadlines = active_deadlines(ctx.repository, user_id)
    as_of, courses = ict_context.exam_calendar(ctx.repository, user_id, profile)

    return envelope.ok({
        "userId": user_id,
        "today": as_of,
        "goal": profile.get("goal") or "",
        "examDate": profile.get("examDate") or "",
        "freeTimeSlots": profile.get("freeTimeSlots") or [],
        "profileVersion": profile.get("profileVersion"),
        # 最近 20 条 DDL（按截止日期升序）；daysLeft 为负表示已过期
        "deadlines": deadlines[:20],
        "knowledgePoints": [
            {key: row.get(key) for key in ("knowledgePointName", "sourceCourse", "masteryScore", "assessed")}
            for row in mastery[:80]
        ],
        "knowledgePointCount": len(mastery),
        "deadlineCount": len(deadlines),
        "courses": courses,
        "weakPoints": [
            {"knowledgePointId": row.get("knowledgePointId"),
             "knowledgePointName": row.get("knowledgePointName") or "",
             "masteryScore": row.get("masteryScore"), **_practice_counts(row)}
            for row in weakest
        ],
        "untestedPoints": [
            {"knowledgePointId": row.get("knowledgePointId"),
             "knowledgePointName": row.get("knowledgePointName") or row.get("knowledgePointId")}
            for row in mastery if not row["assessed"]
        ][:8],
        "plan": None if plan is None else {
            "planId": plan.get("planId"),
            "version": plan.get("version"),
            "taskCount": len(tasks),
            "totalMinutes": sum(int(task.get("durationMinutes") or 0) for task in tasks
                                if isinstance(task, dict)),
            "budgetSummary": plan.get("budgetSummary"),
        },
        "availableMinutes": ((plan or {}).get("constraints") or {}).get("availableMinutes"),
        "generatedAt": (plan or {}).get("generatedAt") or "",
    })


def search_learning_materials(arguments: dict, ctx) -> dict:
    actor, error = require_actor(ctx.repository, arguments)
    if error:
        return error
    user_id = actor["userId"]

    query = str(arguments.get("query") or "").strip()
    kb_id = str(arguments.get("kbId") or "").strip()
    try:
        top_k = max(1, min(int(arguments.get("topK") or 5), 10))
    except (TypeError, ValueError):
        top_k = 5

    chunks = [row for row in ctx.repository.list("chunks")
              if isinstance(row, dict) and row.get("userId") == user_id
              and (not kb_id or row.get("kbId") == kb_id)]
    if not chunks:
        # 没资料时如实说"没有"，不要编一段看起来像引用的话。
        return envelope.ok({"query": query, "retrievalMode": "none", "hits": [],
                            "note": "该用户还没有可用资料切片"}, trace_id=envelope.new_trace_id())

    result = modules().knowledge.search(chunks, query, top_k=top_k)
    hits, mode = result if isinstance(result, tuple) else (result, "keyword")

    # 文件名/解析时间在 documents 表，切片表里没有 —— 不 join 的话
    # 前端只能显示"来源：空"，"知识接入"就失去可视化证据。
    documents = {row.get("documentId"): row for row in ctx.repository.list("documents")
                 if isinstance(row, dict) and row.get("userId") == user_id}

    import hashlib

    rows = []
    for hit in hits or []:
        if not isinstance(hit, dict):
            continue
        text = str(hit.get("text") or "")
        doc = documents.get(hit.get("documentId")) or {}
        rows.append({
            "chunkId": hit.get("chunkId") or "",
            "documentId": hit.get("documentId") or "",
            "kbId": hit.get("kbId") or "",
            "fileName": hit.get("fileName") or doc.get("fileName") or "",
            "headingPath": hit.get("headingPath") or "",
            # 切片里没存哈希，就按文本现算一个，保证引用可校验。
            "contentHash": hit.get("contentHash") or hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "parsedAt": doc.get("parsedAt") or "",
            "score": hit.get("score"),
            "text": text[:600],
        })

    return envelope.ok({"query": query, "retrievalMode": mode, "hits": rows,
                        "hitCount": len(rows)}, trace_id=envelope.new_trace_id())


def get_learning_evidence(arguments: dict, ctx) -> dict:
    actor, error = require_actor(ctx.repository, arguments)
    if error:
        return error
    user_id = actor["userId"]
    point = str(arguments.get("knowledgePointId") or "").strip()

    profile = ctx.repository.get("profiles", user_id) or {}
    mastery = _mastery_rows(ctx.repository, user_id, profile)
    if point:
        mastery = [row for row in mastery if row.get("knowledgePointId") == point]

    wrong_book = [row for row in ctx.repository.list("wrong_book")
                  if isinstance(row, dict) and row.get("userId") == user_id]
    if point:
        wrong_book = [row for row in wrong_book if row.get("knowledgePointId") == point]

    evidence = [row for row in ctx.repository.list("evidences")
                if isinstance(row, dict) and row.get("userId") == user_id]

    # 未评估（assessed=false，分数 0）不是"薄弱"，只是"还没测过"。
    # 以前它们被按分数升序混进 weakPoints，模型就把"0 分"说成最薄弱。
    assessed = [row for row in mastery if row.get("assessed")]
    untested = [row for row in mastery if not row.get("assessed")]

    weak = [{"knowledgePointId": row.get("knowledgePointId"),
             "knowledgePointName": row.get("knowledgePointName") or row.get("knowledgePointId"),
             "masteryScore": row.get("masteryScore"),
             "assessed": True,
             "attempts": row.get("attempts") or 0,
             "source": row.get("source") or "", **_practice_counts(row)}
            for row in _weakest(assessed)]

    untested_points = [{"knowledgePointId": row.get("knowledgePointId"),
                        "knowledgePointName": row.get("knowledgePointName") or row.get("knowledgePointId")}
                       for row in untested[:8]]

    recent = [{"exerciseId": row.get("exerciseId"),
               "knowledgePointId": row.get("knowledgePointId") or "",
               "wrongCount": row.get("wrongCount") or 0,
               "lastPracticedAt": row.get("lastPracticedAt") or ""}
              for row in wrong_book[:5]]

    return envelope.ok({
        "userId": user_id,
        # `hasEvidence` 是给诊断工作流做分支判断用的：没有证据时它应当去要一次短测，
        # 而不是直接给"薄弱点"结论。
        "hasEvidence": bool(assessed or wrong_book),
        "assessedCount": len(assessed),
        "countRule": "轮次按交卷统计，题数按同一知识点去重后最近20题统计。错题本条数不代表本轮答错题数。",
        "weakPoints": weak,
        "untestedPoints": untested_points,
        "wrongBookCount": len(wrong_book),
        "recentWrong": recent,
        "evidenceCount": len(evidence),
        "evidenceIds": [row.get("evidenceId") for row in evidence[:10]
                        if row.get("evidenceId")],
    })
