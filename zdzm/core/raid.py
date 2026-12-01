# -*- coding: utf-8 -*-
"""牛魔旧战场：仅由本地战斗通关路径调用，奖励规则取自 economy-v2。"""
from itertools import chain

from zdzm.core import gear
from zdzm.data import artifacts as A


PITY_POOL = "PITY_HG_RAID_ARTIFACT"
RARE_CHANCE = 8
GUARANTEE = 6
_GOLD, _MARKS, _ADVANCE = 120, 1, 2
_GOLD_CAP, _MARK_CAP, _ADVANCE_CAP = 9999999, 99999, 9999


def settle(p, inst, run, rng):
    """基础包、首通和稀有分别整笔入账；上限拦截时不消费相应资格。"""
    wallet = p["materials"]
    advance = wallet.get(gear.MAT_ADVANCE, 0)
    gold = marks = mat = 0
    if (p["gold"] + _GOLD <= _GOLD_CAP and p["raid_marks"] + _MARKS <= _MARK_CAP
            and advance + _ADVANCE <= _ADVANCE_CAP):
        gold, marks, mat = _GOLD, _MARKS, _ADVANCE
        p["gold"] += gold
        wallet[gear.MAT_ADVANCE] = advance + mat

    first_clear = None
    if inst["key"] not in p["instance_clears"]:
        set_key = inst["first_clear_reward"]
        if any(it and it.get("set_key") == set_key
               for it in chain(p["bag"], p["equipped"].values())):
            if p["raid_marks"] + marks + 2 <= _MARK_CAP:
                marks += 2
                first_clear = "duplicate"
            else:
                first_clear = "cap"
        else:
            first_clear = "granted"
        if first_clear != "cap":
            p["instance_clears"].append(inst["key"])

    pity = p["pity"]
    before = pity.get(PITY_POOL, 0)
    forced = before == GUARANTEE - 1
    if forced or rng.chance(RARE_CHANCE):
        if A.owns(p, A.FLAME_CORE):
            if p["raid_marks"] + marks + 3 <= _MARK_CAP:
                marks += 3
                rare, after = "duplicate", 0
            else:
                rare, after = "cap", before
        else:
            p["artifacts"].append({"key": A.FLAME_CORE})
            rare, after = "granted", 0
    else:
        rare, after = "miss", before + 1
    p["raid_marks"] += marks
    pity[PITY_POOL] = after
    receipt = {
        "source_profile": inst["pool"], "resource_table_version": "economy-v2", "run": run,
        "gold": gold, "raid_marks": marks, "advance": mat, "first_clear": first_clear,
        "rare": rare, "forced": forced, "pity_before": before, "pity_after": after,
    }
    p["ox_receipts"].append(receipt)
    return receipt
