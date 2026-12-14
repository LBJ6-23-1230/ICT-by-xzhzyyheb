"""Carry a study goal and time budget between turns of the same chat."""

import re
import unicodedata
from datetime import timedelta

from app.services.ict_context import latest_plan, point_evidence, today
from app.tools.time_budget import fit_plan_to_budget


_NUMBER = r"(?:[0-9]{1,4}|[零〇一二两三四五六七八九十百]+)"
_DURATION = re.compile(
    rf"(?<![\d.])(?:(?P<hours>{_NUMBER})(?:[.点](?P<fraction>[0-9零〇一二三四五六七八九]{{1,3}}))?"
    rf"\s*(?:个\s*)?(?P<half>半)?\s*(?:小时|钟头)(?:\s*(?:(?P<extra>{_NUMBER})\s*分钟?|(?P<trailing_half>半)))?"
    rf"|(?P<minutes>{_NUMBER})\s*分钟?|半\s*(?:个\s*)?小时)"
)
_PLAN = re.compile(r"(?:怎么|如何)(?:来)?复习|(?:复习|预习|学习)计划|安排(?:.{0,10})?(?:复习|预习|学习)|"
                   r"(?:复习|预习|学习)(?:.{0,10})?(?:怎么安排|如何安排|安排一下)|"
                   r"(?:复习|预习)(?:些|一下)?(?:什么|哪些)|"
                   r"(?:今天|今晚|这周|本周).{0,6}(?:学什么|学哪些)")
_PERIOD = re.compile(r"这周|本周|这一周|这个星期|今天|今晚")
_GOAL = re.compile(
    r"^(?:(?:我|这周|本周|这个星期|今天|今晚|现在|想|打算|要|先|该|重点|就)\s*){0,5}"
    r"(?:改为|改成|换成)?\s*(?:复习|预习)(?:一下)?\s*([^，。！？；,!?;\n]{1,80})"
)
_UNSPECIFIED_GOAL = re.compile(r"计划|一下|什么|哪些(?:课程|内容|知识点|科目)?|哪(?:个|门)(?:知识点|课|课程|科目)?|怎么安排|如何安排")
_BARE_TIME = re.compile(
    r"那?(?:如果|假如|要是)?(?:我)?(?:今天|今晚)?(?:大概|差不多)?"
    r"(?:只有|只剩下?|剩下?|还有|有|改(?:为|成)|换成|就|用)?"
)
_PLAN_TIME_CHANGE = re.compile(r"把?(?:刚才的)?(?:复习)?(?:计划|时间|时长|预算)(?:改(?:为|成)|调整(?:为|到)|换成)")
_FOLLOW_UP = re.compile(r"(?:那|然后)?(?:呢|怎么排|怎么安排|如何安排|继续安排|继续刚才的计划)")
_OTHER_TASK = re.compile(r"出(?:\s*[一二两三四五六七八九十0-9]+\s*(?:道|题)|题)|短测|讲解|是什么|的定义|的原理|有几|区别|举例|诊断|评估|解释")
_DIGITS = dict(zip("零一二三四五六七八九", range(10)), 两=2, 〇=0)


def _number(token):
    if not token:
        return 0
    if token.isdecimal():
        return int(token)
    total, digit = 0, 0
    for char in token:
        if char in "十百":
            total += (digit or 1) * (10 if char == "十" else 100)
            digit = 0
        else:
            digit = _DIGITS[char]
    return total + digit


def planning_turn(message, previous, *, available_minutes=None, course_names=()):
    """Preserve a named goal, period and time across turns of one chat."""
    content = unicodedata.normalize("NFKC", message).strip()
    duration = _DURATION.search(content)
    minutes = None
    if duration:
        hours, extra, direct = duration.group("hours", "extra", "minutes")
        if hours:
            minutes = _number(hours) * 60 + _number(extra)
            if duration["half"] or duration["trailing_half"]:
                minutes += 30
            fraction = duration["fraction"]
            if fraction:
                digits = "".join(str(_DIGITS.get(c, c)) for c in fraction)
                minutes += int(digits) * 60 // 10 ** len(digits)
        else:
            minutes = _number(direct) if direct else 30
    if type(available_minutes) is int:
        minutes = available_minutes
    if minutes is not None and not 0 <= minutes <= 1440:
        minutes = None

    goal_match = _GOAL.match(content)
    goal = goal_match.group(1).strip() if goal_match else ""
    if duration and goal_match and duration.start() < goal_match.end():
        goal = content[goal_match.start(1):duration.start()].rstrip(" ，,约用时")
    if _UNSPECIFIED_GOAL.fullmatch(goal):
        goal = ""
    bare_time = False
    if duration and content[duration.end():].strip(" 。!?") in ("", "吧", "呢", "左右", "了"):
        prefix = content[:duration.start()].strip()
        bare_time = _BARE_TIME.fullmatch(prefix) or (previous and _PLAN_TIME_CHANGE.fullmatch(prefix))
    plan_request = bool(_PLAN.search(content))
    if previous and duration and re.fullmatch(r"(?:我)?(?:只有|还有|有|剩下)?(?:\d+|[一二三四五六七八九十两]+)(?:个)?(?:小时|分钟)(?:时间)?[。!?]?", content):
        bare_time = True
    if previous and content.strip("。!?") in course_names:
        goal = content.strip("。!?")
    if _OTHER_TASK.search(content) and not plan_request:
        return message, {}
    if not (goal or plan_request or (previous and (bare_time or _FOLLOW_UP.fullmatch(content.strip("。!?"))))):
        return message, {}

    state = dict(previous)
    period = _PERIOD.search(content)
    if period:
        state["period"] = "今天" if period.group() in ("今天", "今晚") else "本周"
    if goal:
        state["goal"] = goal
    if minutes is not None:
        state["minutes"] = minutes
    period = state.get("period", "")
    query = f"请为我制定{period}复习计划。"
    if state.get("goal"):
        query += f"复习目标：{state['goal']}。"
    if state.get("minutes") is not None:
        query += f"{period or '本次'}共可用{state['minutes']}分钟。"
    else:
        query += "我还没有提供可用时长，请先询问。"
    return query, {**state, "active": True}


def _review_tasks(repo, owner, plan, *, goal, course, period):
    from app.services.study_import import deadline_id

    current = today()
    end = (current + timedelta(days=6 - current.weekday())).isoformat() if period == "本周" else None
    tasks = {}
    represented = set()

    def matches(name, source_course, point_id):
        if course and source_course and source_course != course:
            return False
        if not goal or goal == course:
            return not course or source_course == course
        return any(goal.casefold() in str(value).casefold() for value in (name, source_course, point_id))

    for row in [*(plan.get("tasks") or []), *(plan.get("unscheduledTasks") or [])]:
        if not isinstance(row, dict):
            continue
        point_id = str(row.get("knowledgePointId") or "")
        task_id = row.get("taskId") or (f"task-{point_id}" if point_id else None)
        status = row.get("status")
        if point_id:
            represented.add(point_id)
        if not isinstance(task_id, str) or status in ("completed", "done", "cancelled", "deleted"):
            continue
        name = row.get("knowledgePointName") or row.get("title") or row.get("name") or point_id
        if not name or not matches(name, row.get("sourceCourse"), point_id):
            continue
        due = str(row.get("scheduledDate") or row.get("dueAt") or row.get("dueDate") or "")
        if end and due and due[:10] > end:
            continue
        score = row.get("masteryScore")
        duration = row.get("durationMinutes")
        if isinstance(duration, str) and duration.strip().isascii() and duration.strip().isdigit() and len(duration.strip()) <= 4:
            duration = int(duration.strip())
        base = row.get("baseDurationMinutes")
        if type(base) is int and 0 < base <= 1440:
            duration = base
        normalized = {key: row[key] for key in ("source", "sourceCourse", "parentTaskId", "scheduledDate", "allowPartial")
                      if key in row}
        tasks.setdefault(task_id, dict(normalized, taskId=task_id, knowledgePointId=point_id,
            knowledgePointName=str(name), status=status if status in ("running", "in_progress") else "pending",
            priority=row.get("priority") if row.get("priority") in ("high", "medium", "low") else "medium",
            dueDate=str(row.get("dueDate") or ""), dueAt=str(row.get("dueAt") or ""),
            durationMinutes=duration if type(duration) is int and 0 < duration <= 1440 else 0,
            masteryScore=score if type(score) in (int, float) and 0 <= score <= 100 else 50))

    profile = repo.get("profiles", owner) or {}
    profile = dict(profile, mastery=[row for row in (profile.get("mastery") or []) if isinstance(row, dict)])
    for point in point_evidence(repo, owner, profile):
        point_id, name = point["knowledgePointId"], point["knowledgePointName"]
        if point_id in represented or not matches(name, point["sourceCourse"], point_id):
            continue
        task_id = f"task-{point_id}"
        score = point["masteryScore"]
        tasks.setdefault(task_id, dict(taskId=task_id, knowledgePointId=point_id,
            knowledgePointName=name, sourceCourse=point["sourceCourse"], status="pending",
            source="practice", priority="medium" if point["assessed"] else "low",
            masteryScore=score if score is not None else 50, durationMinutes=15))

    known_deadlines = {(row.get("knowledgePointName"), row.get("sourceCourse"), row.get("dueDate"))
                       for row in tasks.values()}
    for row in repo.list("deadlines"):
        if row.get("userId") != owner or row.get("completedAt"):
            continue
        title = row.get("title")
        due, source_course = row.get("dueDate"), row.get("courseName")
        if not title or not due or (end and due[:10] > end):
            continue
        key = deadline_id(f"{owner}:{due}:{title[:40]}")
        if (title, source_course, due[:10]) in known_deadlines or not matches(title, source_course, key):
            continue
        estimate = row.get("estimatedMinutes")
        needs_estimate = type(estimate) is not int or estimate <= 0
        tasks.setdefault(key, dict(taskId=key, knowledgePointId=key, source="ddl", priority="high",
            knowledgePointName=f"确认要求和预计用时 · {title}" if needs_estimate else title,
            sourceCourse=source_course or "", dueDate=due, status="pending",
            durationMinutes=15 if needs_estimate else estimate))
    return [tasks[key] for key in sorted(tasks)]


def review_plan(repo, owner, minutes, *, goal="", course="", period="", prioritize_point=None):
    """Create a read-only budget preview from the current account's study records."""
    original = latest_plan(repo, owner) or {}
    tasks = _review_tasks(repo, owner, original, goal=goal, course=course, period=period)
    plan = {key: original[key] for key in ("planId", "version", "userId") if key in original}
    plan["tasks"] = tasks
    result = fit_plan_to_budget(plan, minutes, prioritize_point, allocate_extra=False)
    fitted = result["plan"]
    summary = fitted["budgetSummary"]
    scope = period or "本次"
    focus = f"（{goal or course}）" if goal or course else ""
    header = f"{scope}复习{focus}共有 {minutes}分钟可用。"
    if not tasks:
        return dict(plan=fitted, changed=False, budgetSummary=summary, status="no_study_records",
                    reply=header + "当前还没有可用于安排的任务或知识点。可以先添加课程的知识点，或导入资料并确认提取的知识点。")
    lines = [header, f"已安排 {summary['scheduledMinutes']} 分钟。"]
    lines.extend(f"{index}. {task['knowledgePointName']} · {task['durationMinutes']} 分钟"
                 for index, task in enumerate(fitted["tasks"], 1))
    if fitted["unscheduledTasks"]:
        titles = "、".join(task["knowledgePointName"] for task in fitted["unscheduledTasks"][:4])
        lines.append(f"暂未安排 {len(fitted['unscheduledTasks'])} 项，包括{titles}。")
    if summary["unallocatedMinutes"]:
        lines.append(f"还剩 {summary['unallocatedMinutes']} 分钟可灵活使用。")
    if summary["conflictMinutes"]:
        lines.append(f"进行中的任务已超出可用时间 {summary['conflictMinutes']} 分钟。")
    return dict(plan=fitted, changed=result["changed"], budgetSummary=summary, status="ready", reply="\n".join(lines))
