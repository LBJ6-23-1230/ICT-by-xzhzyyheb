"""Preview and commit the same dated plan used by the workspace and native app."""
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.services.calendar_plan import schedule
from app.tools.plan_tools import build_plan_diff, create_plan_history, replan_learning_path


def today():
    return datetime.now(ZoneInfo("Asia/Shanghai")).date()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def current_plan(repo, owner):
    from app.api.plans import plan_belongs_to
    return next((p for p in repo.list("plans") if plan_belongs_to(p, owner)), None) or dict(
        planId="plan-personal-" + owner, userId=owner, version=0, tasks=[], unscheduledTasks=[])


def task_states(plan):
    result = {}
    for key, placement in (("tasks", "scheduled"), ("unscheduledTasks", "deferred")):
        for task in plan.get(key, []):
            result[task["taskId"]] = dict(placement=placement, date=task.get("scheduledDate"),
                minutes=task.get("durationMinutes"), dueDate=task.get("dueDate"),
                title=task.get("knowledgePointName") or task.get("title") or task["taskId"])
    return result


def differences(before, after):
    old, new = task_states(before), task_states(after)
    return [dict(taskId=key, title=(new.get(key) or old[key])["title"],
                 before=old.get(key), after=new.get(key))
            for key in dict.fromkeys([*new, *old]) if old.get(key) != new.get(key)]


def _working_plan(plan, facts):
    candidate = deepcopy(plan)
    tasks = candidate.setdefault("tasks", [])
    deferred = candidate.setdefault("unscheduledTasks", [])
    by_id = {t["taskId"]: t for t in tasks + deferred}
    for ddl in facts.get("deadlines", []):
        key = ddl["deadlineId"]
        previous = by_id.get(key)
        if previous and previous.get("status") in ("completed", "cancelled", "deleted"):
            continue
        if previous is None:
            # This is a plan task linked to a Web deadline. Native assignment
            # reconciliation owns only source=ddl tasks in its device snapshot.
            previous = dict(taskId=key, knowledgePointId=key, source="today", status="pending",
                            sourceDeadlineId=key)
            by_id[key] = previous
            deferred.append(previous)
        duration = ddl.get("estimatedMinutes")
        label = ddl["title"] if duration else "核对要求 · " + ddl["title"]
        if duration:
            steps = ["核对要求并完成本项任务", "检查完成情况与提交时间"]
        else:
            steps = ["查看要求与截止日期", "列出待完成步骤，估算所需时间"]
        previous.update(knowledgePointName=label, sourceCourse=ddl["courseName"], dueDate=ddl["dueDate"],
            durationMinutes=duration or 15, priority="high", steps=steps)
    point = facts.get("point")
    if point:
        matching = next((t for t in tasks + deferred if t.get("knowledgePointId") == point["knowledgePointId"]
            and t.get("status") == "pending" and t.get("source") not in ("ddl", "manual", "partner", "today", "exam_review")), None)
        if matching:
            # Reuse the established assessment rule, then fit the suggestion to dated capacities.
            base = dict(candidate, tasks=tasks + deferred, unscheduledTasks=[])
            candidate = replan_learning_path(base, point)["plan"]
        else:
            task_id = "practice-review-" + fingerprint([point["knowledgePointId"], facts["submissionId"]])[:24]
            deferred.append(dict(taskId=task_id, knowledgePointId=point["knowledgePointId"],
                knowledgePointName="复习 · " + point["name"], sourceCourse=point.get("courseName") or "",
                source="assessment", durationMinutes=15, status="pending", priority="high",
                masteryScore=point["masteryScore"]))
    return candidate


def public(record):
    if not record:
        return None
    return {k: v for k, v in record.items() if k not in ("candidate", "facts", "userId", "basis")}


def latest(repo, owner):
    pointer = repo.get("plan_review_latest", owner) or {}
    return repo.get("plan_reviews", pointer["reviewId"]) if pointer.get("reviewId") else None


def _basis(plan, days):
    return fingerprint([plan, days, today().isoformat()])


def is_current(repo, owner, record, plan):
    from app.services.ict_context import confirmed_calendar
    return record["basis"] == _basis(plan, confirmed_calendar(repo, owner, plan))


def state(repo, owner):
    plan = current_plan(repo, owner)
    record = latest(repo, owner)
    if record and record["status"] in ("proposed", "needs_time") and not is_current(repo, owner, record, plan):
        record = dict(record, status="stale", reason="计划或可用时间已变化，请按最新信息重新复核。")
    return dict(plan=plan, review=public(record))


def prepare(repo, owner, trigger, facts, *, refreshing=False):
    from app.services.ict_context import confirmed_calendar
    plan = current_plan(repo, owner)
    previous = latest(repo, owner)
    # If two events arrive before acceptance, retain outstanding work from the
    # other branch and calculate a single candidate from the current plan.
    if previous and previous["status"] in ("proposed", "needs_time") and not refreshing:
        prior = previous["facts"]
        if trigger == "deadline" and prior.get("point"):
            facts = dict(facts, point=prior["point"], submissionId=prior["submissionId"],
                         evidenceIds=list(dict.fromkeys(facts["evidenceIds"] + prior["evidenceIds"])))
        if prior.get("deadlines"):
            merged = {d["deadlineId"]: d for d in prior["deadlines"]}
            merged.update({d["deadlineId"]: d for d in facts.get("deadlines", [])})
            facts = dict(facts, deadlines=list(merged.values()),
                         evidenceIds=list(dict.fromkeys(facts["evidenceIds"] + prior["evidenceIds"])))
    days = confirmed_calendar(repo, owner, plan)
    record = dict(reviewId="review-" + uuid4().hex, status="unchanged", trigger=trigger,
        reason=facts["reason"], evidenceIds=facts["evidenceIds"], baseVersion=plan["version"], changes=[],
        userId=owner, createdAt=datetime.now(timezone.utc).isoformat(), facts=facts, basis=_basis(plan, days))
    if previous and previous["status"] in ("proposed", "needs_time") and not refreshing:
        if trigger == "deadline" and facts.get("point") and prior.get("point"):
            record["reason"] += f" 上次交卷后待采纳的「{facts['point']['name']}」复习也一并复核。"
        elif trigger == "assessment" and prior.get("deadlines"):
            record["reason"] += " 已一并核对先前待采纳的临期任务。"
        if (facts.get("point") or facts.get("deadlines")) and "保留原计划。" in record["reason"]:
            record["reason"] = record["reason"].replace("，保留原计划。", "。")
        facts = dict(facts, reason=record["reason"])
        record["facts"] = facts
    if facts.get("point"):
        record["knowledgePointId"] = facts["point"]["knowledgePointId"]
        record["priorityFactors"] = facts["point"].get("factors", {})
    if facts.get("point") or facts.get("deadlines"):
        if not days:
            record.update(status="needs_time", reason=record["reason"] + " 请确认可用日期和分钟数后重新复核。")
        else:
            try:
                candidate = schedule(_working_plan(plan, facts), days)
            except ValueError as error:
                record.update(status="needs_time", reason=record["reason"] + " " + str(error))
            else:
                changes = differences(plan, candidate)
                if changes:
                    candidate.update(version=plan["version"] + 1, reason=record["reason"], userId=owner)
                    record.update(status="proposed", candidate=candidate, changes=changes)
                    if all(d["minutes"] == 0 for d in days):
                        record["reason"] += " 已确认时段均为 0 分钟，新增任务保留在待安排中。"
                else:
                    record["reason"] += " 现有任务和时段已覆盖本次变化，计划版本保持不变。"
    repo.save("plan_reviews", record["reviewId"], record)
    repo.save("plan_review_latest", owner, dict(userId=owner, reviewId=record["reviewId"]))
    return record


def deadline_facts(plan, changes):
    recent = today() + timedelta(days=2)
    existing = task_states(plan)
    eligible = [row for row in changes if row["deadlineId"] in existing or
                (today() <= date.fromisoformat(row["dueDate"]) <= recent) or
                (row.get("previousDueDate") and today() <= date.fromisoformat(row["previousDueDate"]) <= recent)]
    reasons = []
    for row in eligible:
        if row.get("previousDueDate") and row["previousDueDate"] != row["dueDate"]:
            reasons.append(f"{row['title']}截止日期从{row['previousDueDate']}改为{row['dueDate']}")
        else:
            reasons.append(f"{row['title']}于{row['dueDate']}截止")
    return dict(deadlines=eligible, evidenceIds=[r["deadlineId"] for r in changes],
                reason="；".join(reasons) + "。" if reasons else "本次截止日期未影响临期任务，保留原计划。")


def accept(repo, owner, review_id, expected):
    record = repo.get("plan_reviews", review_id)
    if not record or record["userId"] != owner:
        raise LookupError("当前账号没有这条建议")
    plan = current_plan(repo, owner)
    if record["status"] == "accepted" and expected == record["baseVersion"]:
        return dict(plan=plan, review=public(record))
    if (record["status"] != "proposed" or expected != record["baseVersion"] or
            latest(repo, owner)["reviewId"] != review_id or not is_current(repo, owner, record, plan)):
        raise ValueError("建议或计划已变化，请重新复核后采纳")
    updated = record["candidate"]
    if plan["version"]:
        history = create_plan_history(plan, updated, record["reason"], record["evidenceIds"])
    else:
        history = dict(build_plan_diff(plan, updated), reason=record["reason"], evidenceIds=record["evidenceIds"],
                       timestamp=datetime.now(timezone.utc).isoformat())

    history.update(planId=plan["planId"], adjustmentReason=record["reason"],
                   triggerEvidence=record["evidenceIds"], taskChanges=record["changes"])
    record.update(status="accepted", acceptedVersion=updated["version"])
    event_id = f"plan:{plan['planId']}:v{updated['version']}"
    repo.apply_batch([], [("plans", plan["planId"], updated), ("plan_reviews", review_id, record),
        ("plan_histories", f"{plan['planId']}:v{updated['version']}", history),
        ("learning_events", event_id, dict(eventId=event_id, userId=owner, type="PlanReplanned",
            objectId=plan["planId"], version=updated["version"], occurredAt=history["timestamp"],
            fromAgent=record["trigger"], toAgent="planner", evidenceIds=record["evidenceIds"], status="recorded"))])
    from app.services.reminders import reconcile
    reconcile(repo, owner)
    return dict(plan=updated, review=public(record))
