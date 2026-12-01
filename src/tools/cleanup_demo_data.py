# -*- coding: utf-8 -*-
"""清理演示数据里的脏知识点（如"临时点1"）并补齐中文名。

与之前版本的区别：DIRTY 列表可通过 --names 追加，避免每次改脚本。

用法（服务器上）：
    python3 tools/cleanup_demo_data.py --db /opt/zhixue/data/repository.sqlite --dry-run
    python3 tools/cleanup_demo_data.py --db /opt/zhixue/data/repository.sqlite --names 临时点1,测试点
"""

from __future__ import annotations

import argparse
import json
import sqlite3

DEFAULT_DIRTY = ("测试点", "测试知识点", "临时点", "临时点1", "demo", "未分类")


def cleanup(db_path: str, dirty, dry_run: bool = False) -> None:
    conn = sqlite3.connect(db_path)
    rows = conn.execute("select collection, item_id, value from records").fetchall()

    names = {}
    for collection, item_id, value in rows:
        if collection != "knowledge_points":
            continue
        try:
            kp = json.loads(value)
        except ValueError:
            continue
        names[item_id] = kp.get("name") or item_id

    updates, removed_points, removed_tasks = [], 0, 0

    for collection, item_id, value in rows:
        try:
            record = json.loads(value)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        changed = False

        if collection == "profiles":
            kept = []
            for point in (record.get("mastery") or []):
                if not isinstance(point, dict):
                    continue
                kp_id = str(point.get("knowledgePointId") or "")
                name = str(point.get("knowledgePointName") or "")
                if name in dirty or kp_id in dirty:
                    removed_points += 1
                    changed = True
                    continue
                if (not name or name == kp_id) and names.get(kp_id):
                    point["knowledgePointName"] = names[kp_id]
                    changed = True
                kept.append(point)
            if changed:
                record["mastery"] = kept

        elif collection == "plans":
            tasks = [t for t in (record.get("tasks") or []) if isinstance(t, dict)]
            kept = [t for t in tasks
                    if str(t.get("knowledgePointId") or "") not in dirty
                    and not any(d in str(t.get("title") or "") for d in dirty)]
            if len(kept) != len(tasks):
                removed_tasks += len(tasks) - len(kept)
                record["tasks"] = kept
                changed = True

        elif collection == "knowledge_points":
            kp_name = str(record.get("name") or "")
            if item_id in dirty or kp_name in dirty:
                updates.append((collection, item_id, None))
                continue

        if changed:
            updates.append((collection, item_id, json.dumps(record, ensure_ascii=False)))

    print("将更新 %d 条；删除知识点 %d 个、计划任务 %d 个"
          % (len(updates), removed_points, removed_tasks))

    if dry_run:
        conn.close()
        print("（dry-run，未写入）")
        return

    for collection, item_id, value in updates:
        if value is None:
            conn.execute("delete from records where collection=? and item_id=?",
                         (collection, item_id))
        else:
            conn.execute("update records set value=? where collection=? and item_id=?",
                         (value, collection, item_id))
    conn.commit()

    left = conn.execute(
        "select count(*) from records where collection='knowledge_points'").fetchone()[0]
    print("完成，注册表剩余知识点 %d 个" % left)
    conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="清理演示脏数据")
    parser.add_argument("--db", default="/opt/zhixue/data/repository.sqlite")
    parser.add_argument("--names", default="", help="额外要删的名字，逗号分隔")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    extra = tuple(n.strip() for n in args.names.split(",") if n.strip())
    cleanup(args.db, tuple(dict.fromkeys(DEFAULT_DIRTY + extra)), args.dry_run)


if __name__ == "__main__":
    main()
