# -*- coding: utf-8 -*-
"""课程与知识点目录的增删改查（用户可维护）。

设计
----
* 课程存在 `courses`，key = `{userId}:{courseName}`（与其它集合的隔离口径一致）。
* 知识点存在全局注册表 `knowledge_points`（跨用户共享词汇），
  但"我的学习范围"是 `profiles.mastery`——两者分开，互不污染。
* 用户维护的课程归属和展示名保存在自己的画像，历史数据仍通过同一个 kpId 关联。
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _course_key(user_id: str, name: str) -> str:
    return "%s:%s" % (user_id, name)


def list_courses(repository, user_id: str) -> list:
    from app.services.ict_context import study_courses
    rows = study_courses(repository, user_id, repository.get('profiles', user_id) or {})
    by_course = {}
    for point in list_points(repository, user_id):
        by_course[point["course"]] = by_course.get(point["course"], 0) + 1
    return [{
        "courseName": row.get("courseName"),
        "examDate": row.get("examDate") or "",
        "priority": row.get("priority") or "中",
        "pointCount": by_course.get(row.get("courseName") or "", 0),
    } for row in sorted(rows, key=lambda r: str(r.get("courseName") or ""))]


def save_course(repository, user_id: str, name: str, exam_date: str = "",
                old_name: str = "", priority: str = "") -> dict:
    name = str(name or "").strip()[:60]
    if not name:
        raise ValueError("课程名不能为空")
    if old_name and old_name != name:
        repository.delete("courses", _course_key(user_id, old_name))
        update_point_course(repository, user_id, old_name, name)
    update_course_exam(repository, user_id, name, str(exam_date or "").strip()[:20])
    if priority in ("高", "中", "低"):
        key = _course_key(user_id, name)
        row = repository.get("courses", key)
        if isinstance(row.get("data"), dict):
            row["data"]["priority"] = priority
        repository.save("courses", key, dict(row, priority=priority))
    return {"courseName": name, "examDate": exam_date}


def update_course_exam(repository, user_id: str, name: str, exam_date: str) -> None:
    """Keep the course record, its metadata and any existing planning override in sync."""
    key = _course_key(user_id, name)
    row = repository.get("courses", key) or {}
    if isinstance(row.get("data"), dict):
        row["data"] = dict(row["data"], courseName=name, examDate=exam_date)
    repository.save("courses", key, dict(row, userId=user_id, courseName=name,
                                        examDate=exam_date, updatedAt=_now()))
    profile = repository.get("profiles", user_id) or {}
    if name in (profile.get("courseExams") or {}):
        from app.services import ict_context
        ict_context.save_context(repository, user_id, {"courseName": name, "examDate": exam_date})


def delete_course(repository, user_id: str, name: str) -> bool:
    key = _course_key(user_id, str(name or "").strip())
    if not isinstance(repository.get("courses", key), dict):
        return False
    repository.delete("courses", key)
    update_point_course(repository, user_id, name, "")
    return True


def update_point_course(repository, user_id, old_name, new_name):
    profile = repository.get("profiles", user_id) or {}
    changed = False
    for point in profile.get("mastery") or []:
        if isinstance(point, dict) and point.get("sourceCourse") == old_name:
            point.update(sourceCourse=new_name, courseConfirmed=True)
            changed = True
    for field in ("courseGoals", "courseExams"):
        values = profile.get(field) or {}
        if old_name in values:
            value = values.pop(old_name)
            if new_name:
                values[new_name] = value
            changed = True
    if profile.get("courseName") == old_name:
        profile["courseName"] = new_name
        changed = True
    if changed:
        profile.update(profileVersion=int(profile.get("profileVersion") or 0) + 1, updatedAt=_now())
        repository.save("profiles", user_id, profile)


def list_points(repository, user_id: str, course: str = "") -> list:
    """Course membership comes from the student's profile, not the shared vocabulary."""
    from app.services.subject_classification import normalized_mastery

    profile = repository.get("profiles", user_id) or {}
    vocabulary = {str(row.get("kpId")): row for row in repository.list("knowledge_points")
                  if isinstance(row, dict)}

    result = []
    for mine_row in normalized_mastery(profile):
        kp_id = str(mine_row.get("knowledgePointId") or "")
        if not kp_id:
            continue
        row = vocabulary.get(kp_id, {})
        row_course = mine_row.get("sourceCourse") or ""
        if course and row_course != course:
            continue
        result.append({
            "kpId": kp_id,
            "name": mine_row.get("knowledgePointName") or row.get("name") or kp_id,
            "aliases": row.get("aliases") or [],
            "course": row_course,
            "source": mine_row.get("source") or row.get("source") or "declared",
            "inScope": True,
            "masteryScore": mine_row.get("masteryScore"),
            "assessed": bool(mine_row.get("assessed")),
        })
    result.sort(key=lambda item: item["name"])
    return result


def unassigned_points(repository) -> list:
    """还没有归属课程的知识点（题库初始化的那些）。"""
    return [{"kpId": row.get("kpId"), "name": row.get("name") or row.get("kpId")}
            for row in repository.list("knowledge_points")
            if isinstance(row, dict) and not (row.get("course") or "").strip()]


def upsert_points(repository, user_id: str, course: str, names: list) -> dict:
    """批量创建/加入知识点，并同步进"我的学习范围"（未评估）。

    课程必填：知识点必须挂在课程下，否则学情无法按课程聚合。
    """
    course = str(course or "").strip()
    if not course:
        raise ValueError("必须先选择或创建课程，知识点必须属于一门课程")

    from app.services import knowledge_registry as registry

    # 课程不存在时自动创建，避免"有知识点但没有课程"的孤儿数据
    if not isinstance(repository.get("courses", _course_key(user_id, course)), dict):
        save_course(repository, user_id, course)

    profile = repository.get("profiles", user_id)
    profile = dict(profile) if isinstance(profile, dict) else {"userId": user_id}
    mastery = [row for row in (profile.get("mastery") or []) if isinstance(row, dict)]
    index = {str(row.get("knowledgePointId")): row for row in mastery}
    updated_at = _now()

    created, added = [], []
    for raw in names:
        name = str(raw or "").strip()[:60]
        if not name:
            continue
        # Explicit imports must keep distinct topics such as 队列 and 双端队列.
        kp_id = registry.resolve(repository, name, exact_only=True)
        if kp_id is None:
            kp_id = registry.ensure(repository, name, name=name, exact_only=True,
                                    source="declared", course=course)
            created.append(name)
        else:
            # 复用已有条目时，把它的课程补上（题库初始化的是空课程）
            row = registry.get(repository, kp_id) or {}
            if not (row.get("course") or "").strip():
                repository.save("knowledge_points", kp_id,
                                dict(row, course=course, kpId=kp_id))
        if kp_id in index and index[kp_id].get("sourceCourse") not in ("", None, course):
            scoped = hashlib.sha256((course + "\0" + kp_id).encode()).hexdigest()[:20]
            kp_id = "course-point-" + scoped
        if index.get(kp_id, {}).get("sourceCourse") == course:
            continue
        row = {"knowledgePointId": kp_id,
               "knowledgePointName": name,
               "sourceCourse": course, "courseConfirmed": True,
               "masteryScore": 0, "confidence": 0, "lastUpdated": updated_at, "source": "declared",
               "assessed": False, "attempts": 0}
        if kp_id in index:
            index[kp_id].update(knowledgePointName=name, sourceCourse=course, courseConfirmed=True)
        else:
            mastery.append(row)
        index[kp_id] = row
        added.append(row["knowledgePointName"])

    profile["mastery"] = mastery
    profile["userId"] = user_id
    profile["profileVersion"] = int(profile.get("profileVersion") or 0) + 1
    profile["updatedAt"] = updated_at
    repository.save("profiles", user_id, profile)
    return {"created": created, "added": added, "scopeSize": len(mastery),
            "course": course}


def assign_course(repository, user_id: str, kp_id: str, course: str) -> bool:
    """把某个知识点归入课程（用于处理题库初始化出来的"未归类"条目）。"""
    from app.services import knowledge_registry as registry

    course = str(course or "").strip()
    if not course:
        return False
    row = registry.get(repository, kp_id)
    if row is None:
        return False
    if not isinstance(repository.get("courses", _course_key(user_id, course)), dict):
        save_course(repository, user_id, course)
    upsert_points(repository, user_id, course, [row.get("name") or kp_id])
    return True


def rename_point(repository, user_id: str, kp_id: str, new_name: str) -> bool:
    new_name = str(new_name or "").strip()[:60]
    if not new_name:
        return False
    profile = repository.get("profiles", user_id) or {}
    point = next((row for row in profile.get("mastery") or [] if isinstance(row, dict) and
                  row.get("knowledgePointId") == kp_id), None)
    if point is None:
        return False
    point["knowledgePointName"] = new_name
    profile.update(profileVersion=int(profile.get("profileVersion") or 0) + 1, updatedAt=_now())
    repository.save("profiles", user_id, profile)
    return True


def remove_point(repository, user_id: str, kp_id: str) -> bool:
    """从"我的学习范围"移除（注册表保留，历史数据仍可解析）。"""
    profile = repository.get("profiles", user_id)
    if not isinstance(profile, dict):
        return False
    mastery = [row for row in (profile.get("mastery") or [])
               if isinstance(row, dict) and str(row.get("knowledgePointId")) != kp_id]
    if len(mastery) == len(profile.get("mastery") or []):
        return False
    profile = dict(profile, mastery=mastery,
                   profileVersion=int(profile.get("profileVersion") or 0) + 1,
                   updatedAt=_now())
    repository.save("profiles", user_id, profile)
    return True
