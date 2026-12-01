# -*- coding: utf-8 -*-
"""存档：本地 JSON，字段为未来云存档预留。

设计约束（2026-11-30 重做）：
  1. PERSIST 是**唯一**的持久化清单，新增系统必须登记，缺一个就是丢档
  2. 运行态（副本进度、区域进度、战斗态）一律不落盘：
     只恢复 push / town；旧单关循环和其他运行态归一化为 town
  3. 读档遇到不认识的字段不报错；遇到坏 JSON 抛 SaveError，由 UI 给提示
  4. name 与 nickname 必须同时恢复，否则战斗日志会退回职业名
"""
import json
import os
import time
import uuid

from zdzm.core import drop, gear

SAVE_DIR = os.path.join(os.path.expanduser("~"), ".zdzm")
SCHEMA = 4

# 与战斗无关、需要跨会话保留的字段
PERSIST = [
    "char_id", "cls", "name", "nickname", "level", "xp", "gold",
    "skills", "passives", "loadout", "loadout_locked", "skill_points",
    "common",                                # 通用被动等级
    "equipped", "bag", "bag_seen", "pity", "materials",
    "active_artifact", "artifacts", "raid_marks", "ox_receipts",
    "chapter_unlocks", "route_completion",
    "cleared", "region_clears", "instance_clears", "instance_counts",
    "kill_region", "boss_kills",
    "collect", "collect_done", "titles",
    "stage", "mode",
]

# 老存档缺字段时，只补空状态和零余额。
DEFAULTS = {
    "skills": {}, "passives": {}, "loadout": [], "loadout_locked": False,
    "common": {}, "equipped": {}, "bag": [], "pity": {}, "materials": {},
    "active_artifact": None, "artifacts": [], "raid_marks": 0, "ox_receipts": [],
    "cleared": [], "region_clears": {},
    "instance_clears": [], "instance_counts": {}, "kill_region": {},
    "boss_kills": {}, "collect": {}, "collect_done": [], "titles": [],
}

# 不恢复副本或刷图的半轮状态。
SAFE_MODES = ("push", "town")


class SaveError(Exception):
    """坏档：给玩家看一句话，不要吐 traceback。"""


def normalize_mode(mode):
    return mode if mode in SAFE_MODES else "town"


def save_path(char_id):
    return os.path.join(SAVE_DIR, "%s.json" % char_id)


def ensure_dir():
    os.makedirs(SAVE_DIR, exist_ok=True)


def load_theme():
    try:
        with open(os.path.join(SAVE_DIR, "theme"), encoding="utf-8") as f:
            return "plain" if f.read().strip() == "plain" else "color"
    except (OSError, ValueError):
        return "color"


def save_theme(theme):
    # 不用 .json 后缀，偏好不是角色存档，清档也不应删除。
    ensure_dir()
    path = os.path.join(SAVE_DIR, "theme")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(theme + "\n")
    os.replace(tmp, path)


def serialize(p, campaign=None):
    d = {"schema_version": SCHEMA, "saved_at": time.time()}
    for k in PERSIST:
        if k in p:
            d[k] = p[k]
    if campaign is not None:
        d["stage"] = campaign.stage
        d["mode"] = campaign.mode
        d["cleared"] = sorted(set((p.get("cleared") or []) + (campaign.cleared or [])))
        d["deaths"] = campaign.deaths
    if "mode" in d:
        d["mode"] = normalize_mode(d["mode"])
    # name 兜底：老档只有 nickname
    if not d.get("name"):
        d["name"] = d.get("nickname") or ""
    return d


def save(p, campaign=None):
    ensure_dir()
    if not p.get("char_id"):
        p["char_id"] = uuid.uuid4().hex[:12]
    d = serialize(p, campaign)
    path = save_path(p["char_id"])
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return path


def load(char_id):
    path = save_path(char_id)
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise SaveError("存档 %s 读不出来（%s）" % (char_id[:6], e))
    if not isinstance(data, dict):
        raise SaveError("存档 %s 格式不对" % char_id[:6])
    try:
        worn = data.get("equipped") or {}
        bag = data.get("bag") or []
        for items in (worn.values(), bag):
            for item in items:
                if not item:
                    continue
                # v2 用词条类型作键，只转结构、不重掷。
                if isinstance(old := item.get("affixes"), dict):
                    item["affixes"] = [dict(roll, stat=stat) for stat, roll in old.items()]
                drop.migrate_tiger_staff(item)
        for slot, item in list(worn.items()):
            if item and not gear.can_wear(data, item):
                # 退回旧装备不算新拾取，满包也不自动出售。
                bag.append(worn.pop(slot))
                data["bag"] = bag
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as e:
        raise SaveError("存档 %s 装备格式不对（%s）" % (char_id[:6], e)) from e
    return data


def list_saves():
    ensure_dir()
    out = []
    for fn in os.listdir(SAVE_DIR):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(SAVE_DIR, fn), encoding="utf-8") as f:
                d = json.load(f)
            if not isinstance(d, dict):
                continue
            out.append({
                "char_id": d.get("char_id", fn[:-5]),
                "nickname": d.get("nickname") or d.get("name") or "",
                "cls": d.get("cls", "C01"),
                "level": d.get("level", 1),
                "stage": d.get("stage", "1-1"),
                "saved_at": d.get("saved_at", 0),
            })
        except Exception:
            continue
    out.sort(key=lambda x: -x["saved_at"])
    return out


def delete(char_id):
    path = save_path(char_id)
    if os.path.exists(path):
        os.remove(path)
        return True
    return False


def delete_all():
    ensure_dir()
    n = 0
    for fn in os.listdir(SAVE_DIR):
        if fn.endswith(".json"):
            os.remove(os.path.join(SAVE_DIR, fn))
            n += 1
    return n


def apply(p, data):
    """把存档写回 player；缺字段用默认值补齐，绝不因老档报错。"""
    for k in PERSIST:
        if k in data:
            p[k] = data[k]
    for k, v in DEFAULTS.items():
        if k not in p:
            if isinstance(v, dict):
                p[k] = dict(v)
            elif isinstance(v, list):
                p[k] = list(v)
            else:
                p[k] = v
    if "artifacts" not in data:
        # 旧档每个类型最多一件，沿用原列表的编号与培养记录，不重抽。
        equipped = data.get("artifact")
        keys = list(dict.fromkeys(data.get("artifacts_owned") or ()))
        if equipped and equipped not in keys:
            keys.append(equipped)
        growth = data.get("artifact_growth") or {}
        p["artifacts"] = [dict(key=key, growth=dict(growth[key])) if growth.get(key)
                          else {"key": key} for key in keys]
        p["active_artifact"] = keys.index(equipped) if equipped in keys else None
    index = p["active_artifact"]
    if index is not None and (not isinstance(index, int) or not 0 <= index < len(p["artifacts"])):
        p["active_artifact"] = None
    # 昵称是唯一可信来源：老档没有 name，不能让它退回职业名
    nick = (data.get("nickname") or data.get("name") or "").strip()
    if nick:
        p["nickname"] = nick
        p["name"] = nick
    if "mode" in data:
        p["mode"] = normalize_mode(data["mode"])
    return data
