# -*- coding: utf-8 -*-
"""装备穿戴、战力评分、强化。

槽位 9 个（戒指两个），装备方向见 DESIGN.md §7.1。
战力公式与终端版同构：输出 65% + 有效生命 35%。
"""
import uuid

from zdzm.core.state import recalc
from zdzm.data.artifacts import TIGER_STAFF_KEYS
from zdzm.data import classes as C

# 玩家可用的槽位顺序（展示用）
SLOT_ORDER = ["weapon", "helm", "body", "bracer", "belt", "boots", "amulet", "ring1", "ring2"]

BAG_MAX = 100          # 5 页 × 20 格
BAG_PAGE = 20
SLOT_NAMES = {
    "weapon": "武器", "helm": "头盔", "body": "护甲", "bracer": "护腕",
    "belt": "腰带", "boots": "靴", "amulet": "项链",
    "ring1": "戒指1", "ring2": "戒指2",
}
QUALITY_NAMES = ["普通", "精良", "稀有", "史诗", "传说"]
POWER_EPSILON = 0.01


def power(p):
    """角色综合战力。"""
    dps = p["atk"] * (1 + p["crit"] / 100.0 * 0.75)
    dps *= p["aps"] / C.CLASSES[p["cls"]]["aps"]
    ehp = p["max_hp"] * (1 + p["def"] / 600.0)
    ehp *= (1 + p["lifesteal_pct"] / 100) / (1 - p["dr_pct"] / 100)
    return (max(1.0, dps) ** 0.65) * (max(1.0, ehp) ** 0.35) * 10.0


def required_class(item):
    return "C03" if item.get("item_key") in TIGER_STAFF_KEYS else None


def can_wear(p, item):
    required = required_class(item)
    return required is None or p.get("cls") == required


def targets_for(p, item):
    """这件装备能进哪些槽。"""
    if not can_wear(p, item):
        return []
    slot = item["slot"]
    if slot == "ring":
        return ["ring1", "ring2"]
    return [slot]


def gain_on(p, item, slot):
    """换上后战力变化。"""
    worn = p["equipped"]
    had_slot = slot in worn
    cur = worn.get(slot)
    hp = p["hp"]
    base = power(p)
    worn[slot] = item
    recalc(p)
    new = power(p)
    if had_slot:
        worn[slot] = cur
    else:
        del worn[slot]
    recalc(p)
    p["hp"] = hp
    return new - base


def best_slot(p, item):
    """返回 (槽位, 提升)。"""
    best = (None, -1e9)
    for s in targets_for(p, item):
        g = gain_on(p, item, s)
        if g > best[1]:
            best = (s, g)
    return best


def equip(p, item, slot=None):
    """穿到指定槽（默认选提升最大的）；不合职业不动装备。"""
    if not can_wear(p, item):
        return None
    if slot is None:
        slot, _ = best_slot(p, item)
    if slot is None:
        return None
    old = p["equipped"].get(slot)
    p["equipped"][slot] = item
    recalc(p)
    return old


def try_equip(p, item):
    """只在槽位为空时自动装备。已有装备一律不自动替换。"""
    targets = targets_for(p, item)
    empty = [x for x in targets if not p["equipped"].get(x)]
    if not empty:
        return False, None
    old = equip(p, item, empty[0])
    return True, old


# 静态排序不随玩家当前穿戴和词条上限变化。
SCORE_WEIGHT = {"atk": 3.0, "matk": 3.0, "def": 1.2, "hp": 0.25, "crit": 8.0,
                "aps_pct": 4.0, "lifesteal_pct": 2.0, "dr_pct": 4.0}


def score(item):
    """单件装备静态评分（provisional），用于背包排序，不代表换装收益。"""
    w = SCORE_WEIGHT.get(item.get("main"), 1.0)
    bonus = 0
    if affixes := item.get("affixes"):
        bonus = sum(SCORE_WEIGHT.get(roll["stat"], 0) * roll["value"] for roll in affixes)
    return round(item.get("value", 0) * w + bonus
                 + item.get("quality", 0) * 8
                 + item.get("plus", 0) * 5
                 + item.get("ilvl", 0) * 1.5, 1)


def equip_best(p):
    """按槽换上能提升战力的装备，返回 (槽位, 新装备, 旧装备) 列表。"""
    bag = p["bag"]
    hp = p["hp"]
    moved = []
    for slot in SLOT_ORDER:
        base = slot.rstrip("0123456789")
        cand, best = None, POWER_EPSILON
        for it in bag:
            if it["slot"] == base and can_wear(p, it):
                gain = gain_on(p, it, slot)
                if gain > best:
                    cand, best = it, gain
        if cand is not None:
            bag.remove(cand)
            old = equip(p, cand, slot)
            if old:
                bag.append(old)
            moved.append((slot, cand, old))
    if moved:
        # 只受最终生命上限影响，不受一键换装的中间配装影响。
        p["hp"] = min(hp, p["max_hp"])
    return moved


def sorted_bag(p):
    """背包按评分降序；同分按品质、物品等级降序。"""
    return sorted(p["bag"],
                  key=lambda it: (score(it), it.get("quality", 0), it.get("ilvl", 0)),
                  reverse=True)


def sell_price(item):
    q = item["quality"]
    return int((6 + item["ilvl"] * 2) * (1 + q * 1.2))


def junk_score(item):
    return item["ilvl"] * 2 + item["quality"] * 10 + (item.get("plus", 0)) * 3


def equip_line(item):
    v = item["value"] * (1 + item.get("plus", 0) * 0.04)
    unit = {"atk": "攻", "matk": "法攻", "def": "防", "hp": "血", "crit": "暴击"}[item["main"]]
    plus = "+%d " % item["plus"] if item.get("plus") else ""
    return "%s%s %s %s%d" % (
        plus, item["name"], QUALITY_NAMES[item["quality"]], unit, round(v))


# ---------------------------------------------------------------- 强化
STRENGTHEN_MAX = 15
STRENGTHEN_STEP = 0.04


def strengthen_cost(item):
    return int((30 + item["ilvl"] * 12) * (1 + item.get("plus", 0) * 0.35))


def can_strengthen(p, item):
    if item.get("plus", 0) >= STRENGTHEN_MAX:
        return False
    return p.get("gold", 0) >= strengthen_cost(item)


def strengthen(p, item):
    """安全强化：不碎、不降级（策划案约束）。"""
    if item.get("plus", 0) >= STRENGTHEN_MAX:
        return False
    cost = strengthen_cost(item)
    if p.get("gold", 0) < cost:
        return False
    p["gold"] -= cost
    item["plus"] = item.get("plus", 0) + 1
    return True


# ---------------------------------------------------------------- 进阶
# 策划案约束（item-growth.json）：
#   必须原子保留 source_instance_id、强化状态、新实例 lineage
MAT_ADVANCE = "MAT_ADVANCE_HG"
ADVANCE_MATERIALS = 3


def advance_cost(item):
    return int(200 * (1 + item["ilvl"] * 0.30) * (1 + item["quality"] * 0.50))


def can_advance(p, item):
    if item["quality"] >= 4:
        return False
    if p.get("materials", {}).get(MAT_ADVANCE, 0) < ADVANCE_MATERIALS:
        return False
    return p.get("gold", 0) >= advance_cost(item)


def advance(p, item):
    """安全进阶：不碎、不降级，生成 lineage。返回新实例或 None。"""
    if not can_advance(p, item):
        return None
    cost = advance_cost(item)
    p["materials"][MAT_ADVANCE] -= ADVANCE_MATERIALS
    p["gold"] -= cost

    new = dict(item)
    new["instance_id"] = "itm_" + uuid.uuid4().hex[:8]
    new["ilvl"] = item["ilvl"] + 4
    new["quality"] = min(4, item["quality"] + 1)
    new["quality_name"] = QUALITY_NAMES[new["quality"]]
    new["value"] = round(item["value"] * 1.35, 1)
    # lineage：旧实例、旧强化、材料消耗
    new["source_instance_id"] = item["instance_id"]
    new["previous_strengthen"] = item.get("plus", 0)
    new["generation"] = item.get("generation", 1) + 1
    new["consumed_materials"] = [{"key": MAT_ADVANCE, "count": ADVANCE_MATERIALS}]
    new["superseded_by"] = None
    item["superseded_by"] = new["instance_id"]
    return new
