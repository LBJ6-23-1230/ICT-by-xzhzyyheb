"""Fill spare study time from the selected course without stretching confirmed work."""
from hashlib import sha256

from app.services import catalog


def supplement(repo, owner, plan, course, minutes):
    rows = plan.get("tasks", []) + plan.get("unscheduledTasks", [])
    keep = [r for r in rows if not (r.get("source") == "practice_block" and r.get("status") == "pending")]
    points = [p for p in catalog.list_points(repo, owner, course) if p["inScope"] and p["course"] == course]
    points.sort(key=lambda p: (not p.get("assessed"), p.get("masteryScore") or 0, p["name"]))
    covered = {r.get("knowledgePointId") for r in keep}
    ids = {r["taskId"] for r in keep}
    # Calendar scheduling retains the original task order by deadline/priority.
    from app.services.calendar_plan import schedule
    from app.services.ict_context import today, confirmed_calendar
    date = today().isoformat()
    base = dict(plan, tasks=keep, unscheduledTasks=[], targetCourse=course)
    days = [d for d in confirmed_calendar(repo, owner, plan) if d["date"] != date]
    remaining = schedule(base, [dict(date=date, minutes=minutes), *days])["budgetSummary"]["unallocatedMinutes"]
    for phase, label in enumerate(("概念回顾", "独立练习", "错因复盘", "迁移练习")):
        for point in points:
            pid = point["kpId"]
            if phase == 0 and pid in covered:
                continue
            task_id = f"practice-{phase}-" + sha256(f"{course}:{pid}".encode()).hexdigest()[:20]
            if remaining < 5 or task_id in ids:
                continue
            duration = min(30, remaining)
            keep.append(dict(taskId=task_id, knowledgePointId=pid, knowledgePointName=point["name"],
                             title=label + " · " + point["name"], sourceCourse=course, source="practice_block",
                             status="pending", priority="low", masteryScore=100, durationMinutes=duration))
            remaining -= duration
    return base
