"""Shared plan-task completion, used by focus sessions and the Web workbench."""
from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo


def mark_completed(plan, task_id):
    updated = deepcopy(plan)
    tasks = updated.get("tasks", [])
    deferred = updated.get("unscheduledTasks", [])
    task = next((row for row in tasks + deferred if row.get("taskId") == task_id), None)
    if task is None or task.get("status") == "completed":
        return task, None
    task["status"] = "completed"
    updated["tasks"] = tasks + [row for row in deferred if row.get("status") == "completed"]
    updated["unscheduledTasks"] = [row for row in deferred if row.get("status") != "completed"]
    if "budgetSummary" in updated:
        summary = updated["budgetSummary"]
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        active = [row for row in updated["tasks"] if row.get("status") != "completed"]
        calendar = updated.get("calendarDays") or []
        summary["scheduledMinutes"] = sum(row["durationMinutes"] for row in active
                                          if not calendar or row.get("scheduledDate") == today)
        summary["unallocatedMinutes"] = summary["availableMinutes"] - summary["scheduledMinutes"]
        summary["unscheduledMinutes"] = sum(row["durationMinutes"] for row in updated["unscheduledTasks"])
        for day in calendar:
            day["scheduledMinutes"] = sum(row["durationMinutes"] for row in active
                                           if row.get("scheduledDate") == day["date"])
    return task, updated
