"""One atomic Web submission, using the same assessment rules and report facts as the app."""
from datetime import date, datetime, timezone

from app.api.wrong_book import record_submission
from app.decision.priority import calculate_learning_priority
from app.services import plan_review
from app.services.assessment_replan import replan_request
from app.services.exercise_math import calculation_is_valid
from app.services.learning_effect import question_facts
from app.tools.assessment_tools import grade_exercise, mastery_scores, persist_mastery


class GradeConflict(ValueError):
    pass


def review_results(repo, owner, updates):
    """Keep this attempt's counts, but give the reviewer the same estimate as the chart."""
    if not updates:
        return []
    from app.services.ict_context import point_evidence
    points = point_evidence(repo, owner, repo.get("profiles", owner) or {})
    by_id = {point["knowledgePointId"]: point for point in points}
    rows = []
    for update in updates:
        point = by_id.get(update["knowledgePointId"], {})
        row = {key: value for key, value in update.items() if key not in ("newScore", "oldScore")}
        row["newScore"] = point.get("masteryScore")
        row["effectiveQuestionCount"] = point.get("effectiveQuestionCount", 0)
        row["assessmentStatus"] = point.get("assessmentStatus", "unassessed")
        rows.append(row)
    return rows


def _priority(repo, owner, assessment, details):
    from app.services.ict_context import study_context
    context = study_context(repo, owner)
    profile = repo.get("profiles", owner) or {}
    known = {p["knowledgePointId"]: p for p in profile.get("mastery", []) if p.get("knowledgePointId")}
    courses = {c["courseName"]: c for c in context.get("courses", []) if c.get("courseName")}
    candidates = []
    for point, accuracy in assessment.per_knowledge_accuracy.items():
        if point == "unknown" or accuracy == 1:
            continue
        row = known.get(point, {})
        course = courses.get(details[point].get("sourceCourse"), {})
        dates = [course.get("examDate")] + [d.get("dueDate") for d in context.get("deadlines", [])
            if d.get("courseName") == details[point].get("sourceCourse")]
        days = []
        for value in dates:
            try:
                remaining = (date.fromisoformat(str(value)[:10]) - plan_review.today()).days
                if remaining >= 0:
                    days.append(remaining)
            except ValueError:
                pass
        importance = row.get("importance", 0.5)
        candidates.append(dict(knowledgePointId=point, masteryScore=assessment.per_knowledge_mastery[point],
            errorIntensity=100 * (1 - accuracy), importance=importance * 100 if 0 <= importance <= 1 else importance,
            urgency=max(0, (30 - min(days, default=30)) / 30 * 100),
            prerequisiteImpact=row.get("prerequisiteImpact", 0)))
    return calculate_learning_priority(candidates)


def submit(repo, owner, submission_id, answers):
    if not isinstance(answers, list) or not 1 <= len(answers) <= 50:
        raise ValueError("请提交1至50道题目的作答")
    selected = {}
    for item in answers:
        if not isinstance(item, dict):
            raise ValueError("题目和选项格式不正确")
        key, option = item.get("exerciseId"), item.get("answer")
        if (not isinstance(key, str) or not 1 <= len(key) <= 256 or key in selected or
                not isinstance(option, str) or not 1 <= len(option.strip()) <= 200):
            raise ValueError("题目编号重复、缺失或未填写作答")
        selected[key] = option.strip().upper()
    digest = plan_review.fingerprint(selected)
    if submission_id is None:
        submission_id = "legacy-" + digest
    if not isinstance(submission_id, str) or not 1 <= len(submission_id.strip()) <= 128:
        raise ValueError("提交标识须为1至128个字符")
    key = owner + ":web-grade:" + plan_review.fingerprint(submission_id)
    previous = repo.get("submissions", key)
    if previous:
        if digest != previous["requestFingerprint"]:
            raise GradeConflict("同一提交标识已用于另一组答案")
        replay = dict(previous["workspaceResult"])
        prior = repo.get("plan_reviews", replay["review"]["reviewId"])
        if prior:
            if prior["status"] in ("proposed", "needs_time"):
                current = plan_review.latest(repo, owner)
                if current["reviewId"] != prior["reviewId"] or not plan_review.is_current(repo, owner, prior, plan_review.current_plan(repo, owner)):
                    prior = dict(prior, status="stale", reason="计划或复核依据已更新，请查看最新建议。")
            replay["review"] = plan_review.public(prior)
            if prior.get("evaluation"):
                replay["evaluation"] = prior["evaluation"]
        return replay, key, False
    from app.services.knowledge_registry import name_of
    profile = repo.get("profiles", owner) or dict(userId=owner, mastery=[], profileVersion=1)
    point_rows = {row["knowledgePointId"]: row for row in profile.get("mastery", []) if row.get("knowledgePointId")}
    questions = []
    for eid in selected:
        q = repo.get("exercises", eid)
        if not q or q.get("userId") != owner or not q.get("answerKey"):
            raise LookupError("找不到本账号的完整题目和答案键")
        if not calculation_is_valid(q):
            raise GradeConflict("这组题目的条件或答案未通过复核，请重新生成练习。本次不会计入学情。")
        # Older handout exercises sometimes stored the internal key in both fields.
        point = q.get("knowledgePointId")
        if point and point != "unknown":
            known = point_rows.get(point, {})
            label = q.get("knowledgePointName")
            if not label or label == point:
                label = known.get("knowledgePointName")
                if not label or label == point:
                    label = name_of(repo, point)
            q = dict(q, knowledgePointName=label,
                     courseName=q.get("courseName") or q.get("sourceCourse") or known.get("sourceCourse") or "")
        questions.append(q)
    by_point = {q["exerciseId"]: (q.get("knowledgePointId") or "unknown") for q in questions}
    keys = {q["exerciseId"]: str(q["answerKey"]).strip().upper() for q in questions}
    assessment = grade_exercise(answers, keys, by_point, old_mastery_by_point=mastery_scores(profile),
        exercise_result_id=key, knowledge_point_names={q["exerciseId"]: q.get("knowledgePointName") or "未归属知识点" for q in questions})
    stamp = datetime.now(timezone.utc)
    evidence_id = "evidence-" + key
    if not profile.get("goal") or not profile.get("profileVersion"):
        profile = dict(profile, goal=profile.get("goal") or "课程复习",
                       profileVersion=profile.get("profileVersion") or 1)
        repo.save("profiles", owner, profile)
    details = {by_point[q["exerciseId"]]: dict(knowledgePointName=q.get("knowledgePointName") or by_point[q["exerciseId"]],
               sourceCourse=q.get("courseName") or q.get("sourceCourse") or "") for q in questions}
    saved = persist_mastery(repo, owner, assessment, evidence_id, key, stamp, point_details=details)
    correct = {eid for eid in selected if selected[eid] == keys[eid]}
    rewards = record_submission(repo, owner, questions, selected, correct)
    per_question = []
    for q in questions:
        eid = q["exerciseId"]
        row = {k: q.get(k) for k in ("exerciseId", "stem", "options", "knowledgePointName", "courseName", "sources",
                                     "explanation", "supportingQuote")}
        row.update(knowledgePointId=by_point[eid], answer=selected[eid], correctAnswer=keys[eid], correct=eid in correct)
        per_question.append(row)
        if eid not in correct:
            wrong_id = owner + ":" + eid
            wrong = repo.get("wrong_book", wrong_id)
            repo.save("wrong_book", wrong_id, dict(wrong, myAnswer=selected[eid], lastWrongAt=stamp.isoformat()))
    rankings = _priority(repo, owner, assessment, details)
    facts = dict(submissionId=submission_id, evidenceIds=[evidence_id if saved else key],
                 reason="本次有明确知识点的题目均已答对，保留原计划。" if saved else "已按答案键判分，题目尚未归属知识点，保留原计划。")
    if rankings:
        chosen = rankings[0]
        point = chosen["knowledgePointId"]
        handoff = replan_request(assessment, target_point=point)
        name = details[point]["knowledgePointName"]
        facts.update(point=dict(handoff["replanState"], name=name, courseName=details[point]["sourceCourse"],
                                factors=chosen["factors"]),
            reason=f"{name}答对{assessment.correct_counts[point]}/{assessment.question_counts[point]}题，优先复习该知识点。")
    review = plan_review.prepare(repo, owner, "assessment", facts)
    rows = [dict(r, assessmentScore=round(r["accuracy"] * 100, 2),
                 knowledgePointName=details[r["knowledgePointId"]]["knowledgePointName"]) for r in assessment.mastery_updates()]
    result = dict(submissionId=submission_id, score=assessment.score, perKnowledgeAccuracy=assessment.per_knowledge_accuracy,
        errorTypes=assessment.error_types, perQuestion=per_question, mastery=rows, review=plan_review.public(review),
        replan=dict(ok=True, changed=False, needReplan=review["status"] == "proposed",
                    reasons=[review["reason"]], planDiff=review["changes"], errorCode=None),
        evaluation=dict(ok=False, errorCode="REVIEW_PENDING", message="等待平台评估"))
    if rewards:
        result["rewards"] = rewards
    lines = [f"本次得分 {assessment.score:g} 分。"]
    for i, q in enumerate(per_question, 1):
        answer = "答对" if q["correct"] else "答错，正确答案 " + q["correctAnswer"]
        lines.append(f"第{i}题 {q['stem']}\n你选 {q['answer']}，{answer}。")
        if q["explanation"]:
            lines.append("解析：" + q["explanation"])
    result["reply"] = "\n".join([*lines, review["reason"]])
    repo.save("submissions", key, dict(userId=owner, idempotencyKey=submission_id, requestFingerprint=digest,
        createdAt=stamp.isoformat(), questionFacts=question_facts(questions, correct), workspaceResult=result,
        response=dict(userId=owner, submissionId=key, assessment=assessment.to_dict(), review=per_question)))
    return result, key, True
