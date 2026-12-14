"""Turn history and account-scoped practice cards."""

from datetime import datetime

from app.agentarts import session
from app.services.plan_review import fingerprint


TURNS = "workbench_turns"
MAX_QUESTIONS = 20


def turns_for(repo, owner, session_id):
    rows = repo.query(TURNS, {"owner": owner, "sessionId": session_id})
    return sorted(rows, key=lambda row: (row["createdAt"], row["turnId"]))


def exercise_ids(repo, owner, values):
    if not isinstance(values, list):
        return []
    ids = dict.fromkeys(value for value in values[:MAX_QUESTIONS]
                        if isinstance(value, str) and 0 < len(value) <= 256)
    return [key for key in ids if (repo.get("exercises", key) or {}).get("userId") == owner]


def public_exercise(row):
    keys = ("exerciseId", "stem", "options", "difficulty", "knowledgePointId",
            "knowledgePointName", "source", "createdAt", "sources", "requestedCount")
    return {key: row.get(key) or [] if key in {"options", "sources"} else row.get(key)
            for key in keys}


def exercises_for_run(repo, owner, run_id):
    rows = repo.query("exercises", {"userId": owner, "runId": run_id})
    rows.sort(key=lambda row: (row.get("createdAt", ""), row.get("runOrder", 0), row["exerciseId"]))
    return [public_exercise(row) for row in rows[:MAX_QUESTIONS] if row.get("answerKey")]


def submission_key(owner, submission_id):
    return owner + ":web-grade:" + fingerprint(submission_id)


def _timestamp(value):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError, OverflowError):
        return 0


def _exercise_runs(repo, owner):
    return [run for run in repo.query(session.RUNS, {"userId": owner, "status": "completed"})
            if (any(str(tool).endswith("create_grounded_exercise") for tool in run.get("tools") or [])
                or any(event.get("workflowName") == "wf-exercise" for event in run.get("events") or []))]


def _legacy_exercise_ids(turn, runs, bank):
    # Old clients only stored the text. Match their original cloud run by session,
    # reply and time. Only recover exercises that can belong to that run alone.
    stamp = _timestamp(turn["createdAt"])
    candidates = [(run, _timestamp(run.get("finishedAt"))) for run in runs
                  if run.get("chatSessionId") == turn["sessionId"] and run.get("reply") == turn["reply"]]
    candidates = [(run, end) for run, end in candidates if 0 <= stamp - end <= 30]
    if not candidates:
        return []
    run, end = max(candidates, key=lambda item: item[1])
    if "exerciseIds" in run:
        return run["exerciseIds"]
    start = _timestamp(run.get("startedAt"))
    if not start:
        return []
    other_windows = [(_timestamp(other.get("startedAt")), _timestamp(other.get("finishedAt")))
                     for other in runs if other["runId"] != run["runId"]]
    matches = []
    for row in bank:
        created = _timestamp(row.get("createdAt"))
        if start <= created <= end and not any(a <= created <= b for a, b in other_windows):
            matches.append((created, row["exerciseId"]))
    return [key for _, key in sorted(matches)[:MAX_QUESTIONS]]


def _public_grade(record, ids):
    result = (record or {}).get("workspaceResult") or {}
    questions = {row["exerciseId"]: row for row in result.get("perQuestion", [])}
    if not ids or len(questions) != len(ids) or any(key not in questions for key in ids):
        return None
    fields = ("exerciseId", "answer", "correctAnswer", "correct", "explanation", "knowledgePointName", "supportingQuote")
    return {"score": result.get("score"), "reply": result.get("reply"),
            "evaluation": {"ok": True, "text": result["reply"].split("平台评估：")[-1]} if "平台评估：" in (result.get("reply") or "") else None,
            "perQuestion": [{field: questions[key].get(field) for field in fields} for key in ids]}


def practice_cards(repo, owner, turns):
    legacy = any(turn.get("channel", "agentarts") == "agentarts"
                 and turn["status"] == "completed" and "exerciseIds" not in turn for turn in turns)
    runs = _exercise_runs(repo, owner) if legacy else []
    bank = [row for row in repo.query("exercises", {"userId": owner})
            if not row.get("runId") and row.get("answerKey") and row.get("sources")] if runs else []
    legacy_grades = None
    cards = {}
    for turn in turns:
        ids = turn.get("exerciseIds", [])
        old_turn = "exerciseIds" not in turn and turn.get("channel", "agentarts") == "agentarts" and turn["status"] == "completed"
        if old_turn and not ids:
            ids = _legacy_exercise_ids(turn, runs, bank)
        items = []
        for key in ids:
            row = repo.get("exercises", key)
            if row and row.get("userId") == owner and row.get("answerKey"):
                items.append(public_exercise(row))
        if not items:
            continue
        ids = [row["exerciseId"] for row in items]
        grade = _public_grade(repo.get("submissions", submission_key(owner, "quiz-" + turn["turnId"])), ids)
        if old_turn and not grade:
            if legacy_grades is None:
                legacy_grades = sorted(repo.query("submissions", {"userId": owner}),
                                       key=lambda row: row.get("createdAt", ""))
            grade = next((found for entry in legacy_grades if (found := _public_grade(entry, ids))), None)
        result = {"exercises": items}
        if grade:
            result["quizResult"] = grade
        cards[turn["turnId"]] = result
    return cards
