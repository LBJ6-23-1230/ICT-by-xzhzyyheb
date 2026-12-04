"""Server-owned rewards and cosmetic inventory for the learning workspace."""
from datetime import datetime, timezone
from hashlib import sha256
from unicodedata import normalize

from app.auth.service import DEMO_USER_ID
from app.services import knowledge_registry, study_import


AWARDS = {
    "course": (2, "新增课程"),
    "task_added": (1, "新增学习任务"),
    "wrong_solved": (3, "订正错题"),
    "task_completed": (4, "完成学习任务"),
}
SLOTS = {
    "paint": ("船身喷漆", 8),
    "lamp": ("船灯", 12),
    "flag": ("旗帜", 12),
    "sails": ("船帆", 20),
    "hull": ("船型", 80),
}
SHOP = {
    "jade-paint": ("paint", "青瓷绿", "#4f8e78", "solid"),
    "blue-paint": ("paint", "澄海蓝", "#437692", "stripe"),
    "copper-paint": ("paint", "赤铜描边", "#a8634e", "trim"),
    "indigo-paint": ("paint", "夜航靛蓝", "#3d4b70", "solid"),
    "foam-paint": ("paint", "浪花白", "#bccfc7", "waterline"),
    "amber-paint": ("paint", "琥珀棕", "#a6793f", "gradient"),
    "forest-paint": ("paint", "海松墨绿", "#305442", "band"),
    "plum-paint": ("paint", "梅子红", "#8f4c61", "waterline"),
    "mist-paint": ("paint", "远山灰", "#6f8992", "gradient"),
    "sand-paint": ("paint", "流沙金", "#b4975f", "stripe"),
    "harbor-lamp": ("lamp", "暖港船灯", "#f2b965", "lantern"),
    "moon-globe": ("lamp", "月白球灯", "#c5dfeb", "globe"),
    "reef-beacon": ("lamp", "珊瑚信标", "#e7806d", "beacon"),
    "mint-cage": ("lamp", "青萤笼灯", "#97e5b8", "cage"),
    "lilac-lantern": ("lamp", "紫雾提灯", "#c6aae4", "lantern"),
    "amber-twin": ("lamp", "琥珀双灯", "#ffb35b", "twin"),
    "ocean-signal": ("lamp", "海蓝信号灯", "#64bcf3", "signal"),
    "rose-globe": ("lamp", "雾玫球灯", "#eaaac0", "globe"),
    "ice-beacon": ("lamp", "冰川信标", "#9be1e3", "beacon"),
    "pearl-cage": ("lamp", "珍珠笼灯", "#f5f2c3", "cage"),
    "study-flag": ("flag", "航标旗", "#c66b48", "pennant"),
    "swallowtail-flag": ("flag", "深蓝燕尾旗", "#475c8b", "swallowtail"),
    "crest-flag": ("flag", "青湾会旗", "#539286", "burgee"),
    "white-ensign": ("flag", "白帆航旗", "#e3ecda", "ensign"),
    "sunset-ribbon": ("flag", "夕照长飘旗", "#d97455", "ribbon"),
    "gold-square": ("flag", "金湾方旗", "#c8a751", "square"),
    "violet-fork": ("flag", "暮紫叉尾旗", "#8c6eb2", "fork"),
    "coral-streamer": ("flag", "珊瑚流苏旗", "#d99789", "pennant-long"),
    "polar-pennant": ("flag", "极光三角旗", "#72b9c4", "pennant"),
    "island-burgee": ("flag", "岛石会旗", "#798650", "burgee"),
    "linen-sails": ("sails", "浅金船帆", "#f1d59d", "classic"),
    "tide-sails": ("sails", "青潮船帆", "#89bdb2", "panel"),
    "porcelain-sails": ("sails", "瓷蓝缝线帆", "#a6c5dc", "seam"),
    "cloud-gaff-sails": ("sails", "暮云斜桁帆", "#d3bcc6", "gaff"),
    "sunrise-reef-sails": ("sails", "日出缩帆", "#ecc097", "reef"),
    "seafoam-jib-sails": ("sails", "海沫前帆", "#b3d6c3", "jib"),
    "olive-triangle-sails": ("sails", "风橄榄三角帆", "#b1bd83", "triangle"),
    "moon-wing-sails": ("sails", "月白翼帆", "#dee8ee", "wing"),
    "coral-twin-sails": ("sails", "珊瑚双帆", "#e6a99b", "twin"),
    "storm-seam-sails": ("sails", "风暴云缝线帆", "#91a0be", "seam"),
    "expedition-hull": ("hull", "远航方舟", "#40655b", "expedition"),
    "cutter-hull": ("hull", "海岬巡航艇", "#66734c", "cutter"),
    "catamaran-hull": ("hull", "双体探测船", "#526b85", "catamaran"),
    "clipper-hull": ("hull", "逐风飞剪船", "#865e52", "clipper"),
    "schooner-hull": ("hull", "星湾双桅船", "#536671", "schooner"),
}
EVENTS = "ark_reward_events"
VESSELS = "ark_vessels"


def stable_label(text):
    return " ".join(normalize("NFKC", str(text or "")).casefold().split())


def award(repo, owner, kind, activity_id, title):
    """Record an award inside the transaction that records its learning action."""
    if not owner or owner == DEMO_USER_ID:
        return None
    key = sha256(f"{owner}\0{kind}\0{activity_id}".encode()).hexdigest()
    if repo.get(EVENTS, key) is not None:
        return None
    coins, label = AWARDS[kind]
    event = dict(userId=owner, kind=kind, label=label, title=str(title or label)[:120], coins=coins,
                 createdAt=datetime.now(timezone.utc).isoformat())
    repo.save(EVENTS, key, event)
    return {field: value for field, value in event.items() if field != "userId"}


def course_reward(repo, owner, name):
    return award(repo, owner, "course", stable_label(name), name)


def _sea_points(repo, owner):
    """Show only the owner's learning scope, putting nearby course work first."""
    profile = repo.get("profiles", owner) or {}
    points = []
    seen = set()
    for row in profile.get("mastery") or []:
        if not isinstance(row, dict) or not isinstance(point_id := row.get("knowledgePointId"), str):
            continue
        name = row.get("knowledgePointName") or (knowledge_registry.get(repo, point_id) or {}).get("name")
        if not isinstance(name, str) or not (key := stable_label(name)) or key in seen:
            continue
        seen.add(key)
        course = row.get("sourceCourse")
        points.append({"name": name.strip(), "course": course.strip() if isinstance(course, str) else ""})
    if not points:
        return []

    nearest = {}
    for entry in study_import.upcoming(repo, owner, limit=None):
        if entry["daysLeft"] >= 0 and (course := stable_label(entry["courseName"])):
            nearest.setdefault(course, entry["daysLeft"])
    return sorted(points, key=lambda point: nearest.get(stable_label(point["course"]), float("inf")))[:6]


def state(repo, owner):
    vessel = repo.get(VESSELS, owner) or {}
    unlocked = vessel.get("unlocked", {})
    events = repo.query(EVENTS, {"userId": owner})
    earned = sum(row["coins"] for row in events)
    spent = sum(unlocked.values())
    events.sort(key=lambda row: row["createdAt"], reverse=True)
    return dict(balance=earned - spent, earned=earned, spent=spent, unlocked=list(unlocked),
                equipped={slot: vessel.get("equipped", {}).get(slot) for slot in SLOTS},
                rules=[dict(kind=kind, label=label, coins=coins) for kind, (coins, label) in AWARDS.items()],
                shop=[dict(itemId=item_id, slot=slot, category=SLOTS[slot][0], name=name, cost=SLOTS[slot][1],
                           color=color, style=style) for item_id, (slot, name, color, style) in SHOP.items()],
                knowledgePoints=_sea_points(repo, owner),
                recent=[{field: value for field, value in row.items() if field != "userId"} for row in events[:12]])


def leaderboard(repo, owner, *, page=1, page_size=20):
    """Rank active accounts by spendable coins from the same wallet records."""
    if type(page) is not int or page < 1 or type(page_size) is not int or not 1 <= page_size <= 100:
        raise ValueError("页码须大于 0，每页须为 1 至 100 条")
    users = {row["userId"]: row for row in repo.query("users", {"status": "active"})
             if row.get("userId") and row["userId"] != DEMO_USER_ID}
    balances = dict.fromkeys(users, 0)
    for reward in repo.list(EVENTS):
        user_id = reward.get("userId")
        if user_id in balances:
            balances[user_id] += reward["coins"]
    for vessel in repo.list(VESSELS):
        user_id = vessel.get("userId")
        if user_id in balances:
            balances[user_id] -= sum(vessel.get("unlocked", {}).values())

    ordered = sorted(users, key=lambda user_id: (-balances[user_id], users[user_id].get("createdAt") or "", user_id))
    ranked = []
    mine = None
    rank = 0
    previous = None
    for position, user_id in enumerate(ordered, 1):
        coins = balances[user_id]
        if coins != previous:
            rank = position
            previous = coins
        row = {"nickname": users[user_id].get("nickname") or "方舟学员", "coins": coins,
               "rank": rank, "isYou": user_id == owner}
        ranked.append(row)
        if row["isYou"]:
            mine = row
    page = min(page, max(1, (len(ranked) + page_size - 1) // page_size))
    start = (page - 1) * page_size
    return dict(balanceBasis="available", total=len(ranked), page=page, pageSize=page_size,
                top=ranked[:3], rows=ranked[start:start + page_size], mine=mine)


def customize(repo, owner, slot, item_id, *, buy=False):
    item = SHOP.get(item_id) if isinstance(item_id, str) else None
    if buy and item is not None:
        slot = item[0]
    if not isinstance(slot, str) or slot not in SLOTS:
        raise ValueError("请选择船舱装饰")
    if (buy or item_id is not None) and (item is None or item[0] != slot):
        raise ValueError("请选择有效的装饰")
    vessel = repo.get(VESSELS, owner) or dict(userId=owner, unlocked={}, equipped={})
    unlocked = vessel["unlocked"]
    if item is not None and item_id not in unlocked:
        if not buy:
            raise PermissionError("请先兑换这件装饰")
        cost = SLOTS[slot][1]
        if state(repo, owner)["balance"] < cost:
            raise PermissionError("方舟币余额不足")
        unlocked[item_id] = cost
    if vessel["equipped"].get(slot) != item_id or repo.get(VESSELS, owner) is None:
        vessel["equipped"][slot] = item_id
        repo.save(VESSELS, owner, vessel)
    return state(repo, owner)
