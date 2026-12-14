"""Carry a study goal and time budget between turns of the same chat."""

import re
import unicodedata
from datetime import timedelta

from app.services.ict_context import latest_plan, point_evidence, study_courses, today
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
_PRIORITY_PLAN = re.compile(
    r"(?:现在|今天|下午|今晚|我|^)(?:应该|该|要|可以)?(?:优先|先)(?:做|学|复习)(?:什么|啥|哪)"
    r"|(?:现在|今天|下午|今晚)(?:应该|该|要|可以)?(?:做什么|干什么|怎么安排|怎么学)"
    r"|(?:课程|ddl|截止|优先级|作业).{0,24}(?:安排任务|安排一下|排计划|排个计划|怎么排|先做哪|安排复习|帮我排|安排学习|排任务|安排个计划)"
    r"|(?:帮我|给我|今天|下午|现在)(?:按.{0,16})?(?:安排任务|排个计划|排一下任务)"
    r"|(?:按|根据).{0,16}(?:ddl|截止日期|优先级).{0,8}(?:排|规划)", re.I)
_TIME_PREFIX = re.compile(r"(?:我)?(?:一整个|整个|今天|今天的|这)?(?:上午|下午|晚上|今晚|早上|中午)"
                          r"(?:有空|有时间|有|空闲|可用|能用|能学)?[, ]*(?:大概|约|大约|差不多)?")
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
        bare_time = _BARE_TIME.fullmatch(prefix) or _TIME_PREFIX.fullmatch(prefix) or (previous and _PLAN_TIME_CHANGE.fullmatch(prefix))
    priority_request = bool(_PRIORITY_PLAN.search(content)) and not _OTHER_TASK.search(content)
    plan_request = bool(_PLAN.search(content) or priority_request)
    if previous and duration and re.fullmatch(r"(?:我)?(?:只有|还有|有|剩下)?(?:\d+|[一二三四五六七八九十两]+)(?:个)?(?:小时|分钟)(?:时间)?[。!?]?", content):
        bare_time = True
    if previous and content.strip("。!?") in course_names:
        goal = content.strip("。!?")
    if _OTHER_TASK.search(content) and not plan_request:
        return message, {}
    if not (goal or plan_request or (previous and (bare_time or _FOLLOW_UP.fullmatch(content.strip("。!?"))))):
        return message, {}

    state = dict(previous)
    if priority_request:
        state.pop("goal", None)
        state.pop("course", None)
        if "现在" in content or "下午" in content or not state.get("period"):
            state["period"] = "今天"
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
        query += "请先指出最应优先处理的事项。"
    query += "请读取当前账号已有课程、考试日期、作业截止时间和优先级，不要重复询问已提供的信息。"
    return query, {**state, "active": True}


def _review_tasks(repo, owner, plan, *, goal, course, period):
    from app.services.study_import import deadline_id
    from app.services.chat_facts import active_deadlines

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
        # A pending web task is a snapshot of a DDL. Rebuild it below from
        # the live record, including any priority, date or title edits.
        if row.get("sourceDeadlineId") and row.get("status") == "pending":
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
    courses = {c["courseName"]: c for c in study_courses(repo, owner, profile)}
    for row in active_deadlines(repo, owner):
        title = row.get("title")
        due, source_course = row.get("dueDate"), row.get("courseName")
        if not title or not due or (end and due[:10] > end):
            continue
        key = deadline_id(f"{owner}:{due}:{title[:40]}")
        if (title, source_course, due[:10]) in known_deadlines or not matches(title, source_course, key):
            continue
        known_deadlines.add((title, source_course, due[:10]))
        estimate = row.get("estimatedMinutes")
        needs_estimate = type(estimate) is not int or estimate <= 0
        tasks.setdefault(key, dict(taskId=key, knowledgePointId=key, source="ddl", priority=row.get("priority"),
            knowledgePointName=f"确认要求和预计用时 · {title}" if needs_estimate else title,
            sourceCourse=source_course or "", dueDate=due, status="pending",
            durationMinutes=15 if needs_estimate else estimate))
    # An exam is actionable even for older courses without any imported points.
    undated = {}
    for name, info in courses.items():
        exam = str(info.get("examDate") or "")[:10]
        if not matches(name, name, "") or (exam and exam < current.isoformat()):
            continue
        if (end and exam and exam > end) or any(
                t.get("sourceCourse") == name and (not exam or t.get("source") != "ddl")
                for t in tasks.values()):
            continue
        key = "review-" + deadline_id(f"{owner}:{name}:{exam}")
        target = tasks if exam else undated
        target[key] = dict(taskId=key, knowledgePointId=key, source="exam_review", sourceCourse=name,
                          knowledgePointName=("考前复习" if exam else "梳理课程重点") + " · " + name,
                          status="pending", durationMinutes=15)
    if not tasks:
        tasks = undated
    ranks = {"高": "high", "中": "medium", "低": "low"}
    for task in tasks.values():
        info = courses.get(task.get("sourceCourse"), {})
        priority = (task.get("priority") if task.get("source") == "ddl" else None) or info.get("priority") or task.get("priority")
        priority = str(priority or "")
        task["priority"] = ranks.get(priority, priority if priority in ranks.values() else "medium")
        exam = str(info.get("examDate") or "")[:10]
        if task.get("source") != "ddl" and exam >= current.isoformat() and not task.get("dueDate"):
            task.update(dueDate=exam, examDate=exam)
    return [tasks[key] for key in sorted(tasks)]


def _task_label(task):
    name = task["knowledgePointName"]
    course = task.get("sourceCourse")
    if course and course not in name:
        name = course + " · " + name
    facts = []
    if task.get("examDate"):
        facts.append(task["examDate"] + "考试")
    elif task.get("dueDate"):
        facts.append(task["dueDate"][:10] + "截止")
    if course or facts:
        facts.append({"high": "高", "medium": "中", "low": "低"}[task["priority"]] + "优先级")
    return name + ("（" + "，".join(facts) + "）" if facts else "")


def first_action(repo, owner, **filters):
    tasks = _review_tasks(repo, owner, latest_plan(repo, owner) or {}, **filters)
    if not tasks:
        return ""
    from app.tools.time_budget import budget_order
    return "建议先做" + _task_label(min(tasks, key=budget_order)) + "。"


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
    lines.extend(f"{index}. {_task_label(task)} · {task['durationMinutes']} 分钟"
                 for index, task in enumerate(fitted["tasks"], 1))
    if fitted["unscheduledTasks"]:
        titles = "、".join(task["knowledgePointName"] for task in fitted["unscheduledTasks"][:4])
        lines.append(f"暂未安排 {len(fitted['unscheduledTasks'])} 项，包括{titles}。")
    if summary["unallocatedMinutes"]:
        lines.append(f"还剩 {summary['unallocatedMinutes']} 分钟可灵活使用。")
    if summary["conflictMinutes"]:
        lines.append(f"进行中的任务已超出可用时间 {summary['conflictMinutes']} 分钟。")
    return dict(plan=fitted, changed=result["changed"], budgetSummary=summary, status="ready", reply="\n".join(lines))
