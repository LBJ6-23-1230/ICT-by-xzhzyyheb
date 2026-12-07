"""Carry a study goal and time budget between turns of the same chat."""

import re
import unicodedata


_NUMBER = r"(?:[0-9]{1,4}|[零〇一二两三四五六七八九十百]+)"
_DURATION = re.compile(
    rf"(?:(?P<hours>{_NUMBER})\s*(?:个\s*)?(?:小时|钟头)(?:\s*(?P<extra>{_NUMBER})\s*分钟?)?"
    rf"|(?P<minutes>{_NUMBER})\s*分钟?|半\s*(?:个\s*)?小时)"
)
_PLAN = re.compile(r"复习计划|安排(?:.{0,10})?(?:复习|预习|学习)|(?:复习|预习|学习)(?:.{0,10})?(?:怎么安排|如何安排|安排一下)")
_GOAL = re.compile(
    r"^(?:(?:我|今天|今晚|现在)(?:想|要|先)?|(?:改(?:为|成)|换成|重点|先|就))?\s*(?:复习|预习)\s*([^，。！？；,!?;\n]{1,80})"
)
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
    """Return the cloud query and state for completed planning turns."""
    content = unicodedata.normalize("NFKC", message).strip()
    duration = _DURATION.search(content)
    minutes = None
    if duration:
        hours, extra, direct = duration.group("hours", "extra", "minutes")
        minutes = (_number(hours) * 60 + _number(extra) if hours else _number(direct) if direct else 30)
    if type(available_minutes) is int:
        minutes = available_minutes
    if minutes is not None and not 0 <= minutes <= 1440:
        minutes = None

    goal_match = _GOAL.match(content)
    goal = goal_match.group(1).strip() if goal_match else ""
    if duration and goal_match and duration.start() < goal_match.end():
        goal = content[goal_match.start(1):duration.start()].rstrip(" ，,约用时")
    if goal in ("计划", "一下", "什么", "怎么安排", "如何安排"):
        goal = ""
    bare_time = False
    if duration and content[duration.end():].strip(" 。!?") in ("", "吧", "呢", "左右"):
        prefix = content[:duration.start()].strip()
        bare_time = _BARE_TIME.fullmatch(prefix) or (previous and _PLAN_TIME_CHANGE.fullmatch(prefix))
    plan_request = bool(_PLAN.search(content))
    if previous and content.strip("。!?") in course_names:
        goal = content.strip("。!?")
    if _OTHER_TASK.search(content) and not plan_request:
        return message, {}
    if not (goal or plan_request or bare_time or (previous and _FOLLOW_UP.fullmatch(content.strip("。!?")))):
        return message, {}

    state = dict(previous)
    if goal:
        state["goal"] = goal
    if minutes is not None:
        state["minutes"] = minutes
    if state.get("goal"):
        query = f"请为我制定复习计划。复习目标：{state['goal']}。"
        if state.get("minutes") is not None:
            query += f"今天可用{state['minutes']}分钟。"
        return query, state
    if plan_request and state.get("minutes") is not None:
        return f"请为我制定复习计划。今天可用{state['minutes']}分钟。\n我的要求：{message}", state
    return message, state
