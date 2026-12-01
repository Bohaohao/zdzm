# -*- coding: utf-8 -*-
"""合成、培养与装备分解的材料结算。"""
from zdzm.core import drop, gear
from zdzm.core.state import recalc
from zdzm.data import artifacts as A


MAT_IRON = "MAT_REFINED_IRON"
MAT_SILK = "MAT_SPIRIT_SILK"
MATERIAL_NAMES = {
    gear.MAT_ADVANCE: "进阶材料", A.TIDE_DUST: "法宝灵尘", A.TIDE_CORE: "海眼定纹",
    MAT_IRON: "精铁", MAT_SILK: "灵绸",
}
SEAL_COST = (1200, {A.TIDE_DUST: 8})
GEAR_COST = (650, {gear.MAT_ADVANCE: 2})
CORE_COST = (160, {A.TIDE_DUST: 5})
_DRAGON_KEYS = {key for key, _, _ in A.DRAGON_PIECES}
_IRON_SLOTS = {"weapon", "helm", "body", "ring"}


def dragon_inputs(p):
    """只取背包里的未投资原件；同款优先消耗排序评分最低的。"""
    pieces = {}
    for it in reversed(gear.sorted_bag(p)):
        key = it.get("item_key")
        if (key in _DRAGON_KEYS and it["quality"] == 3
                and not it.get("locked") and not it.get("plus")):
            pieces.setdefault(key, []).append(it)
    return pieces


def can_pay(p, cost):
    gold, materials = cost
    return p["gold"] >= gold and all(p["materials"].get(k, 0) >= n for k, n in materials.items())


def _pay(p, cost):
    gold, materials = cost
    p["gold"] -= gold
    for key, count in materials.items():
        p["materials"][key] -= count


def craft_seal(p, rng):
    if not can_pay(p, SEAL_COST):
        return None
    pieces = dragon_inputs(p)
    if len(pieces) != len(A.DRAGON_PIECES):
        return None
    growth = {"level": 1, "element": rng.choice(A.ELEMENTS), "growth": rng.randint(10, 18)}
    for stack in pieces.values():
        p["bag"].remove(stack[0])
    _pay(p, SEAL_COST)
    p["artifacts"].append({"key": A.TIDE_SEAL, "growth": growth})
    if p["active_artifact"] is None:
        p["active_artifact"] = len(p["artifacts"]) - 1
        recalc(p)
    return growth


def artifact_upgrade_quote(p, index):
    if not 0 <= index < len(p["artifacts"]) or p["artifacts"][index]["key"] != A.TIDE_SEAL:
        return None
    growth = p["artifacts"][index].get("growth") or {"level": 1, "element": "水", "growth": 10}
    level = growth["level"]
    if level >= A.MAX_LEVEL:
        return None
    cores = max(0, level - 8)
    cost = (180 + 45 * (level - 1) ** 2, {A.TIDE_CORE: cores} if cores else {})
    return dict(growth, level=level + 1), cost


def upgrade_artifact(p, index):
    quote = artifact_upgrade_quote(p, index)
    if not quote or not can_pay(p, quote[1]):
        return None
    growth, cost = quote
    _pay(p, cost)
    p["artifacts"][index]["growth"] = growth
    if p["active_artifact"] == index:
        recalc(p)
    return growth


def craft_dragon_gear(p, key, rng):
    pieces = dragon_inputs(p).get(key, ())
    if len(pieces) < 2 or not can_pay(p, GEAR_COST):
        return None
    first, second = pieces[:2]
    result = drop.make_item(
        "HG_DROP_DRAGON_OLD", max(first["ilvl"], second["ilvl"]) + 4, rng,
        named=(key + "_FORGED", "龙纹·" + first["name"], first["slot"], 4))
    result.update(value=round(max(first["value"], second["value"]) * 1.4, 1),
                  src="太上乾坤炉",
                  source_instance_ids=[first["instance_id"], second["instance_id"]])
    p["bag"].remove(first)
    p["bag"].remove(second)
    _pay(p, GEAR_COST)
    p["bag"].append(result)
    return result


def refine_tide_core(p):
    if not can_pay(p, CORE_COST):
        return False
    _pay(p, CORE_COST)
    p["materials"][A.TIDE_CORE] = p["materials"].get(A.TIDE_CORE, 0) + 1
    return True


def salvage_quote(p, item=None):
    """单件允许已强化；批量扫描整个背包，只跳过锁定和已强化。"""
    bag = p["bag"]
    if item is None:
        items = [it for it in bag if not it.get("locked") and not it.get("plus")]
    else:
        items = [item] if item in bag and not item.get("locked") else []
    gains = {}
    for it in items:
        q = it["quality"]
        mat = MAT_IRON if it["slot"] in _IRON_SLOTS else MAT_SILK
        gains[mat] = gains.get(mat, 0) + 1 + (it["ilvl"] - 1) // 4 + q
        if q >= 3:
            gains[A.TIDE_DUST] = gains.get(A.TIDE_DUST, 0) + q - 2
    return items, gains


def salvage(p, quote):
    """按已确认的预览同时移除装备、入账材料。"""
    items, gains = quote
    for it in items:
        p["bag"].remove(it)
    materials = p["materials"]
    for key, count in gains.items():
        materials[key] = materials.get(key, 0) + count
