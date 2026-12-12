"""Confirmed study facts shared by the workbench, HarmonyOS and AgentArts tools."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.decision.mastery_rules import is_mastery_below_threshold


def today():
    return datetime.now(ZoneInfo('Asia/Shanghai')).date()


def latest_plan(repo, owner):
    return max((r for r in repo.list('plans') if r.get('userId') == owner),
               key=lambda r: (r.get('version', 0), r.get('planId', '')), default=None)


def validate_days(rows):
    first = today()
    if not isinstance(rows, list) or not 1 <= len(rows) <= 14:
        raise ValueError('请填写1至14天的可用时间')
    result = {}
    for row in rows:
        if not isinstance(row, dict) or type(row.get('minutes')) is not int or not 0 <= row['minutes'] <= 1440:
            raise ValueError('每天可用时间须为0至1440的整数分钟')
        try:
            value = date.fromisoformat(row['date'])
        except (ValueError, TypeError, KeyError):
            raise ValueError('请填写有效日期') from None
        if value.isoformat() != row['date'] or not first <= value < first + timedelta(days=14) or value in result:
            raise ValueError('日期须在今天起14天内且不能重复')
        result[value] = row['minutes']
    return [dict(date=day.isoformat(), minutes=result[day]) for day in sorted(result)]


def confirmed_calendar(repo, user_id, plan=None):
    profile = repo.get('profiles', user_id) or {}
    days = profile.get('calendarDays')
    if days is None:
        days = (plan or latest_plan(repo, user_id) or {}).get('calendarDays') or []
    result = []
    for row in days:
        try:
            result.extend(validate_days([row]))
        except ValueError:
            continue  # Old plan dates remain in version history, outside the current horizon.
    return sorted(result, key=lambda r: r['date'])


def save_context(repo, owner, data):
    if not isinstance(data, dict):
        raise ValueError('请提交课程或指定日期的可用时间')
    rows = data.get('calendarDays')
    if 'date' in data or 'availableMinutes' in data:
        if 'calendarDays' in data:
            raise ValueError('单日与多日时间不能同时提交')
        rows = [dict(date=data.get('date'), minutes=data.get('availableMinutes'))]
    days = validate_days(rows) if rows is not None else []
    course = data.get('courseName', '')
    if not isinstance(course, str) or len(course.strip()) > 80:
        raise ValueError('课程名称最多80字')
    course = course.strip()
    if (not days or any(k in data for k in ('goal', 'examDate'))) and not course:
        raise ValueError('请选择要更新的课程或填写日期和时长')
    goal = data.get('goal', '')
    if not isinstance(goal, str) or len(goal.strip()) > 200:
        raise ValueError('目标最多200字')
    exam = data.get('examDate', '')
    if not isinstance(exam, str):
        raise ValueError('考试日期请使用 YYYY-MM-DD')
    if exam:
        try:
            if date.fromisoformat(exam).isoformat() != exam:
                raise ValueError()
        except ValueError:
            raise ValueError('考试日期请使用 YYYY-MM-DD') from None
    profile = repo.get('profiles', owner) or dict(userId=owner, mastery=[])
    original = dict(profile)
    if days:
        existing = {d['date']: d for d in confirmed_calendar(repo, owner)}
        existing.update((d['date'], d) for d in days)
        profile['calendarDays'] = [existing[key] for key in sorted(existing)]
    if course:
        profile['targetCourses'] = list(dict.fromkeys([*(profile.get('targetCourses') or []), course]))
        if 'goal' in data:
            profile['courseGoals'] = {**(profile.get('courseGoals') or {}), course: goal.strip()}
        if 'examDate' in data:
            profile['courseExams'] = {**(profile.get('courseExams') or {}), course: exam or None}
    if profile != original:
        profile['profileVersion'] = (profile.get('profileVersion') or 0) + 1
        repo.save('profiles', owner, profile)


def point_evidence(repo, owner, profile):
    rows = [r for r in (profile.get('mastery') or []) if isinstance(r, dict) and r.get('knowledgePointId')]
    statistics = {}
    has_submissions = (repo.query('submissions', {'userId': owner}, limit=1) if hasattr(repo, 'query')
                       else any(s.get('userId') == owner for s in repo.list('submissions')))
    if has_submissions:
        from app.services.learning_effect import statistics as native_statistics
        statistics = native_statistics(repo, owner)
    result = []
    for row in rows:
        key = row['knowledgePointId']
        native = statistics.get(key) or {}
        attempts = max(row.get('attempts') or 0, native.get('effectiveQuestionCount') or 0)
        native_count = native.get('effectiveQuestionCount') or 0
        measured = bool(native_count or row.get('assessed') or
                        (attempts and row.get('source') in ('wrong_book', 'assessment')))
        score = native.get('evidenceAdjustedScore') if native_count else row.get('masteryScore')
        measured = measured and type(score) in (float, int) and 0 <= score <= 100
        result.append(dict(knowledgePointId=key, knowledgePointName=row.get('knowledgePointName') or key,
                           sourceCourse=row.get('sourceCourse') or '', source=row.get('source') or '',
                           masteryScore=score if measured else None, assessed=bool(measured), attempts=attempts,
                           effectiveQuestionCount=native_count, correctCount=native.get('correctCount'),
                           recentAccuracy=native.get('recentAccuracy'),
                           assessmentRoundCount=native.get('assessmentRoundCount'),
                           assessmentStatus=native.get('assessmentStatus') or ('assessed' if measured else 'unassessed')))
    return result


def practice_summary(repository, owner, message):
    """Use the same effective samples as the chart. A submission is not one question."""
    profile = repository.get("profiles", owner) or {}
    points = point_evidence(repository, owner, profile)
    names = {c["courseName"] for c in study_courses(repository, owner, profile)}
    names.update(p["sourceCourse"] for p in points if p["sourceCourse"])
    named = {name for name in names if name in message}
    if named:
        points = [p for p in points if p["sourceCourse"] in named]
    measured = [p for p in points if p["assessed"] and p["effectiveQuestionCount"]]
    if not measured:
        if named and not any(p["assessed"] for p in points):
            return f"「{'、'.join(sorted(named))}」还没有有效作答。请先选一个知识点完成练习，再来查看薄弱点。"
        return ""
    measured.sort(key=lambda p: p["masteryScore"])
    weak = [p for p in measured if is_mastery_below_threshold(p["masteryScore"])]
    focus = weak or measured
    heading = "建议先复习" if weak else "已有答题记录的知识点暂未低于 60%，可以巩固"
    lines = [f"{heading}「{focus[0]['knowledgePointName']}」。"]
    for row in focus[:3]:
        name = row["knowledgePointName"]
        lines.append(f"· {name}：共 {row['assessmentRoundCount']} 轮，最近 {row['effectiveQuestionCount']} 题"
                     f"答对 {row['correctCount']} 题，正确率 {row['recentAccuracy']}%，"
                     f"掌握度估计 {row['masteryScore']}%。")
    pending = sum(not row["assessed"] for row in points)
    if pending:
        lines.append(f"另有 {pending} 个知识点未评估，暂不列为薄弱点。")
    if focus[0]["assessmentStatus"] == "evidence_limited":
        lines.append("有效题量或练习轮次还少，建议换一组题再测。")
    if focus[0]["correctCount"] < focus[0]["effectiveQuestionCount"]:
        lines.append("先到「我的错题本」重做错题，写下误选原因，再到「知识点练习」用新题检验。")
    return "\n".join(lines)


def study_courses(repository, user_id, profile):
    names = {n: {} for n in (profile.get('targetCourses') or []) if n}
    for row in repository.list('courses'):
        if row.get('userId') != user_id or row.get('deleted'):
            continue
        course = row.get('data') or row
        name = course.get('courseName')
        if name:
            exam = course.get('examDate') or (course.get('exam') or {}).get('date')
            names.setdefault(name, {}).update(examDate=exam if exam != '未设置' else '',
                                              priority=course.get('priority'))
    legacy_course = profile.get('courseName') or profile.get('targetCourse')
    if legacy_course:
        names.setdefault(legacy_course, {})
    goals, exams = profile.get('courseGoals') or {}, profile.get('courseExams') or {}
    for name in (*goals, *exams):
        names.setdefault(name, {})
    return [dict(courseName=name, goal=goals.get(name, profile.get('goal', '') if name == legacy_course else ''),
                    examDate=exams.get(name, row.get('examDate') or
                                       (profile.get('examDate', '') if name == legacy_course else '')) or '',
                    priority=row.get('priority')) for name, row in sorted(names.items())]


def exam_calendar(repository, user_id, profile):
    """One Shanghai calendar day and the same confirmed course dates for chat and MCP."""
    as_of = today()
    entries = []
    for course in study_courses(repository, user_id, profile):
        try:
            exam = date.fromisoformat(course["examDate"])
        except (ValueError, TypeError):
            exam = None
        entries.append(dict(courseName=course["courseName"], priority=course.get("priority"),
                            examDate=exam.isoformat() if exam else "",
                            daysUntilExam=(exam - as_of).days if exam else None))
    return as_of.isoformat(), entries


def study_context(repository, user_id, plan=None):
    from app.services import study_import
    profile = repository.get('profiles', user_id) or {}
    plan = plan or latest_plan(repository, user_id)
    days = confirmed_calendar(repository, user_id, plan)
    courses = study_courses(repository, user_id, profile)
    deadlines = study_import.upcoming(repository, user_id, limit=None)
    if repository.get('learning_sync_state', user_id):
        from app.services.learning_data import snapshot
        deadlines.extend(dict(a, type='assignment') for a in snapshot(repository, user_id)['homeworkDDLs']
                         if not a.get('completed'))
    deadlines = list({(r.get('title'), r.get('courseName'), r.get('dueDate')): r for r in deadlines}.values())
    deadlines.sort(key=lambda r: (r.get('daysLeft') is None or r['daysLeft'] < 0,
                                  abs(r.get('daysLeft') or 0), r.get('title') or ''))
    points = point_evidence(repository, user_id, profile)
    weak = sorted((p for p in points if p['assessed'] and is_mastery_below_threshold(p['masteryScore'])),
                  key=lambda p: (p['masteryScore'], p['knowledgePointId']))
    return dict(calendarDays=days, availableMinutes=next((r['minutes'] for r in days
                if r['date'] == today().isoformat()), None), courses=courses, deadlines=deadlines,
                deadlineCount=len(deadlines), weakPoints=weak, unassessedPoints=[p for p in points if not p['assessed']],
                assessedCount=sum(p['assessed'] for p in points), profileVersion=profile.get('profileVersion'),
                goal=profile.get('goal') or '', examDate=profile.get('examDate') or '',
                freeTimeSlots=profile.get('freeTimeSlots') or [])
